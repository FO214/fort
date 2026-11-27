"""Stage 4: recover the camera path and a cloud of 3D points.

This is structure from motion, done by COLMAP's incremental mapper (through
pycolmap). We hand it our own keypoints and matches; it checks each matched
pair against a rigid camera motion, then builds the model one frame at a
time: place a camera, triangulate the points it shares with cameras already
placed, and every so often polish everything together (bundle adjustment).

What comes out has no real-world scale, no idea which way is up, and an
arbitrary origin. The next stage fixes all three.

Two failures are dealt with here because nothing later can repair them.
Both come from frames tied to the rest by only a few matches (the camera
swung past a blank wall at arm's length, say).

* A single frame, or two or three, can be placed somewhere wild: metres
  away from the frames before and after it. Such frames are dropped
  (`drop_wild_frames`): the walk does not need them.
* A whole stretch of the walk can be placed at the wrong size, and the
  camera then appears to leap about over many frames. That cannot be
  patched up, and the reconstruction is refused (`require_sound`).

The result is copied into plain numpy arrays (`SfmResult`) so later stages,
and their tests, do not depend on COLMAP at all.
"""
from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

import numpy as np
import pycolmap

from .features import FeatureSet
from .pairs import Pair


class SfmError(Exception):
    """No usable reconstruction came out."""


@dataclass
class SfmResult:
    """A reconstruction in plain arrays. Index i along the first axis of the
    per-frame arrays is frame i of the scan.

    A camera's pose is `R_wc[i]` (camera-to-world rotation, camera axes x
    right, y down, z forward) and `centres[i]`. A point seen at camera
    coordinates c sits at world `R_wc[i] @ c + centres[i]`.
    """
    registered: np.ndarray        # (n,) bool: was this frame placed
    R_wc: np.ndarray              # (n, 3, 3)
    centres: np.ndarray           # (n, 3)
    width: int
    height: int
    focal: float                  # pixels, at the working resolution
    cx: float
    cy: float
    radial_k: float               # one-parameter radial distortion
    points: np.ndarray            # (m, 3)
    point_error: np.ndarray       # (m,) mean reprojection error, pixels
    point_rgb: np.ndarray         # (m, 3) uint8
    obs_point: np.ndarray         # (k,) index into points
    obs_frame: np.ndarray         # (k,) index into frames
    obs_keypoint: np.ndarray      # (k,) index into that frame's keypoints

    def save(self, path: Path) -> None:
        np.savez(path, **{k: getattr(self, k) for k in self.__dataclass_fields__})

    @classmethod
    def load(cls, path: Path) -> "SfmResult":
        with np.load(path) as z:
            data = {k: z[k] for k in cls.__dataclass_fields__}
        for k in ("width", "height"):
            data[k] = int(data[k])
        for k in ("focal", "cx", "cy", "radial_k"):
            data[k] = float(data[k])
        return cls(**data)

    def track_lengths(self) -> np.ndarray:
        """How many frames see each point."""
        return np.bincount(self.obs_point, minlength=len(self.points))


def path_breaks(result: SfmResult, factor: float = 6.0) -> list[int]:
    """Frames after which the camera appears to jump: a step more than
    `factor` times the upper-quartile step. A person filming a room does not
    move like that; a reconstruction that has come apart does."""
    order = np.flatnonzero(result.registered)
    if len(order) < 8:
        return []
    gap = np.diff(order)
    step = np.linalg.norm(np.diff(result.centres[order], axis=0), axis=1) / gap
    usual = float(np.percentile(step[gap <= 2], 75)) if (gap <= 2).any() else float(np.percentile(step, 75))
    return [int(i) for i in order[:-1][(gap <= 2) & (step > factor * max(usual, 1e-12))]]


MIN_FRAME_OBSERVATIONS = 30    # a frame holding on to the model by fewer points than this is not trusted
CUT_SHARED = 20                # two frames in a row sharing fewer points than this are not tied to each other
CUT_TRIM_FRAMES = 7            # frames left out either side of such a place: a little over two seconds of the walk
LURCH_FACTOR = 3.0             # one step this many times the usual step is no step a walker took: also a cut


def _without(result: SfmResult, stray: np.ndarray) -> SfmResult:
    keep = ~stray[result.obs_frame]
    return SfmResult(**{**{k: getattr(result, k) for k in result.__dataclass_fields__}, "registered": result.registered & ~stray,
                        "obs_point": result.obs_point[keep], "obs_frame": result.obs_frame[keep],
                        "obs_keypoint": result.obs_keypoint[keep]})


def drop_wild_frames(result: SfmResult, window: int = 4, factor: float = 10.0) -> SfmResult:
    """Un-place frames that sit far from where their neighbours in time say
    they should be: further from the middle of the frames around them than
    `factor` ordinary steps. What those frames saw is forgotten too."""
    order = np.flatnonzero(result.registered)
    if len(order) < 2 * window + 2:
        return result
    centres = result.centres[order]
    usual = float(np.percentile(np.linalg.norm(np.diff(centres, axis=0), axis=1), 75))
    wild = np.zeros(len(order), bool)
    for k in range(len(order)):
        near = np.r_[max(0, k - window):k, k + 1:min(len(order), k + window + 1)]
        wild[k] = np.linalg.norm(centres[k] - np.median(centres[near], axis=0)) > factor * max(usual, 1e-12)
    if not wild.any():
        return result
    registered = result.registered.copy()
    registered[order[wild]] = False
    keep = registered[result.obs_frame]
    return SfmResult(**{**{k: getattr(result, k) for k in result.__dataclass_fields__}, "registered": registered,
                        "obs_point": result.obs_point[keep], "obs_frame": result.obs_frame[keep],
                        "obs_keypoint": result.obs_keypoint[keep]})


def shared_with_next(result: SfmResult) -> tuple[np.ndarray, np.ndarray]:
    """The registered frames in order, and for each but the last how many
    points it shares with the one after it."""
    n = len(result.registered)
    order = np.flatnonzero(result.registered)
    pos_of = np.full(n, -1)
    pos_of[order] = np.arange(len(order))
    pos = pos_of[result.obs_frame]
    seen = pos >= 0
    pos, point = pos[seen], result.obs_point[seen]
    by = np.lexsort((pos, point))
    p_sorted, f_sorted = point[by], pos[by]
    together = (p_sorted[1:] == p_sorted[:-1]) & (f_sorted[1:] == f_sorted[:-1] + 1)
    return order, np.bincount(f_sorted[:-1][together], minlength=len(order))[:max(len(order) - 1, 0)]


def _beside_cuts(result: SfmResult) -> np.ndarray:
    """Frames next to a place where the film was "cut".

    A walk is one continuous film, so two frames in a row always show much
    of the same things. Where two registered frames in a row share (almost)
    no points, the model is not tied together across that place, and the
    frames beside it hang from the rest by one end, like a branch. Measured
    on a generated office: the seven frames after such a cut were placed up
    to 1.3 m and 25 degrees out, the error shrinking with distance from the
    cut, while every other frame of the scan was within centimetres; and a
    phone later standing there was told, with confidence, that it was a
    metre from where it stood.

    A cut also shows as a lurch: one step several times longer than a
    walker's, between frames a third of a second apart. Measured on another
    generated office: walking straight at the far wall of a long room, four
    frames in a row were placed up to 1.2 m too far along (the first of
    them 3.8 usual steps from the frame before, the only step over twice
    the usual in three scans), sliding back into place over the next
    second; the two frames either side of the lurch shared plenty of
    points, so only the step gives it away.

    Nothing inside the model says which side of a cut hangs, or how far in
    the damage goes. So a little over two seconds of frames either side is
    left out. That costs some coverage near the cut (walls there may be
    less complete) and buys not being confidently wrong there."""
    stray = np.zeros(len(result.registered), bool)
    order, shared = shared_with_next(result)
    cuts = set(np.flatnonzero(shared < CUT_SHARED).tolist())
    if len(order) >= 8:
        gap = np.diff(order)
        step = np.linalg.norm(np.diff(result.centres[order], axis=0), axis=1) / gap
        if (gap <= 2).any():
            usual = float(np.percentile(step[gap <= 2], 75))
            cuts |= set(np.flatnonzero((gap <= 2) & (step > LURCH_FACTOR * max(usual, 1e-12))).tolist())
    for k in sorted(cuts):
        stray[order[max(0, k + 1 - CUT_TRIM_FRAMES):k + 1 + CUT_TRIM_FRAMES]] = True
    return stray


def drop_strays(result: SfmResult, factor: float = 6.0) -> tuple[SfmResult, list[int]]:
    """Take out frames that were placed badly, and say which.

    Structure from motion sometimes places a frame, or a few in a row, on
    too little evidence. Left in, those cameras skew the floor plan (their
    sight lines are cast from the wrong place), the scale, and the
    positioning database, which then gives confident wrong answers in that
    part of the building. Three kinds are taken out:

    * a frame that sees too few of the model's points to be believed;
    * a frame that jumps away from the one before it and back to the one
      after it, while those two sit a normal step apart;
    * the frames either side of a place where two frames in a row share
      nothing (see `_beside_cuts`).

    The points only those frames saw go with them. A reconstruction that
    has really come apart (the path jumps and stays jumped) is not mended
    here: that is `require_sound`'s to refuse."""
    n = len(result.registered)
    seen = np.bincount(result.obs_frame, minlength=n)
    stray = result.registered & (seen < MIN_FRAME_OBSERVATIONS)

    order = np.flatnonzero(result.registered)
    if len(order) >= 8:
        gap = np.diff(order)
        step = np.linalg.norm(np.diff(result.centres[order], axis=0), axis=1) / gap
        usual = float(np.percentile(step[gap <= 2], 75)) if (gap <= 2).any() else float(np.percentile(step, 75))
        limit = factor * max(usual, 1e-12)
        for k in range(1, len(order) - 1):
            before, here, after = order[k - 1], order[k], order[k + 1]
            if after - before > 4:
                continue
            across = float(np.linalg.norm(result.centres[after] - result.centres[before])) / (after - before)
            if step[k - 1] > limit and step[k] > limit and across <= limit:
                stray[here] = True

    cleaned = _without(result, stray) if stray.any() else result
    hanging = _beside_cuts(cleaned)
    if hanging.any():
        stray |= hanging
        cleaned = _without(result, stray)
    return cleaned, [int(i) for i in np.flatnonzero(stray)]


def _options(threads: int) -> pycolmap.IncrementalPipelineOptions:
    opts = pycolmap.IncrementalPipelineOptions()
    opts.num_threads = threads
    opts.random_seed = 0
    opts.multiple_models = True
    opts.max_num_models = 3
    opts.min_model_size = 10
    # Stricter than COLMAP's defaults (15 and 30). A frame tied to the model
    # by a handful of matches is better left out than placed badly: the
    # frames built on top of it inherit its error, and a room placed a metre
    # out is worse for a game than a room missing. Measured on the synthetic
    # office: the whole camera path came out several times more accurate.
    opts.min_num_matches = 30
    opts.mapper.abs_pose_min_num_inliers = 50
    # Full bundle adjustment is the slow part on a CPU: run it less often and
    # cap its effort. The last pass at the end still runs to convergence.
    opts.ba_global_frames_ratio = 1.4
    opts.ba_global_points_ratio = 1.4
    opts.ba_global_max_num_iterations = 30
    opts.ba_global_max_refinements = 2
    opts.ba_local_max_num_iterations = 20
    opts.ba_local_max_refinements = 2
    opts.mapper.random_seed = 0
    opts.triangulation.random_seed = 0
    return opts


def run_sfm(image_dir: Path, image_names: list[str], width: int, height: int, fov_h_deg: Optional[float],
            features: FeatureSet, matches: Mapping[Pair, np.ndarray], work_dir: Path, threads: int = 4) -> SfmResult:
    """Run COLMAP on our keypoints and matches and return the largest model."""
    work_dir = Path(work_dir)
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True)
    db_path = work_dir / "database.db"

    # One shared camera. With the field of view known, start from it;
    # otherwise COLMAP guesses a focal length and refines it.
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    if fov_h_deg:
        focal = (width / 2.0) / math.tan(math.radians(fov_h_deg) / 2.0)
        reader.camera_params = f"{focal},{width / 2.0},{height / 2.0},0"
    pycolmap.Database.open(db_path).close()            # import_images wants the file to exist
    pycolmap.import_images(db_path, image_dir, pycolmap.CameraMode.SINGLE, image_names, reader)

    db = pycolmap.Database.open(db_path)
    ids = {img.name: img.image_id for img in db.read_all_images()}
    for name, kp in zip(image_names, features.keypoints):
        db.write_keypoints(ids[name], np.ascontiguousarray(kp, dtype=np.float32))
    with open(work_dir / "pairs.txt", "w") as f:
        for (i, j), m in matches.items():
            db.write_matches(ids[image_names[i]], ids[image_names[j]], np.ascontiguousarray(m, dtype=np.uint32))
            f.write(f"{image_names[i]} {image_names[j]}\n")
    db.close()

    verify = pycolmap.TwoViewGeometryOptions()
    verify.ransac.random_seed = 0
    pycolmap.verify_matches(db_path, work_dir / "pairs.txt", verify)

    models_dir = work_dir / "models"
    models_dir.mkdir()
    models = pycolmap.incremental_mapping(db_path, image_dir, models_dir, _options(threads))
    if not models:
        raise SfmError("COLMAP could not start a reconstruction from these frames")
    best = max(models.values(), key=lambda r: r.num_reg_images())
    return _to_arrays(best, image_names, features)


def require_sound(result: SfmResult) -> None:
    """Raise `SfmError` if the camera path shows the model came apart."""
    breaks = path_breaks(result)
    if len(breaks) > max(2, 0.01 * len(result.registered)):
        raise SfmError(f"the reconstruction came apart: the camera path jumps at {len(breaks)} places, the first after "
                       f"frame {breaks[0]}. Part of the walk is too weakly tied to the rest; scan again, moving more "
                       f"slowly and keeping textured surfaces in view")


def _to_arrays(rec: pycolmap.Reconstruction, image_names: list[str], features: FeatureSet) -> SfmResult:
    n = len(image_names)
    index = {name: i for i, name in enumerate(image_names)}
    registered = np.zeros(n, bool)
    R_wc = np.tile(np.eye(3), (n, 1, 1))
    centres = np.zeros((n, 3))
    frame_of_image: dict[int, int] = {}
    camera = None
    for image_id, image in rec.images.items():
        if not image.has_pose or image.name not in index:
            continue
        i = index[image.name]
        pose = image.cam_from_world()
        R_cw = pose.rotation.matrix()
        registered[i] = True
        R_wc[i] = R_cw.T
        centres[i] = -R_cw.T @ pose.translation
        frame_of_image[image_id] = i
        camera = rec.cameras[image.camera_id]
    if camera is None or registered.sum() < 10:
        raise SfmError(f"only {int(registered.sum())} of {n} frames could be placed")

    m = len(rec.points3D)
    points = np.zeros((m, 3))
    error = np.zeros(m)
    rgb = np.zeros((m, 3), np.uint8)
    obs_point: list[int] = []
    obs_frame: list[int] = []
    obs_keypoint: list[int] = []
    for p, point in enumerate(rec.points3D.values()):
        points[p] = point.xyz
        error[p] = point.error
        rgb[p] = point.color
        for el in point.track.elements:
            frame = frame_of_image.get(el.image_id)
            if frame is not None and el.point2D_idx < len(features.keypoints[frame]):
                obs_point.append(p)
                obs_frame.append(frame)
                obs_keypoint.append(el.point2D_idx)
    params = camera.params
    return SfmResult(
        registered=registered, R_wc=R_wc, centres=centres,
        width=int(camera.width), height=int(camera.height),
        focal=float(params[0]), cx=float(params[1]), cy=float(params[2]), radial_k=float(params[3]),
        points=points, point_error=error, point_rgb=rgb,
        obs_point=np.array(obs_point, np.int64), obs_frame=np.array(obs_frame, np.int64),
        obs_keypoint=np.array(obs_keypoint, np.int64),
    )
