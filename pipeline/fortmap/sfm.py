"""Stage 4: recover the camera path and a cloud of 3D points.

This is structure from motion, done by COLMAP's incremental mapper (through
pycolmap). We hand it our own keypoints and matches; it checks each matched
pair against a rigid camera motion, then builds the model one frame at a
time: place a camera, triangulate the points it shares with cameras already
placed, and every so often polish everything together (bundle adjustment).

What comes out has no real-world scale, no idea which way is up, and an
arbitrary origin. The next stage fixes all three.

One failure is checked for here because nothing later can repair it. If a
stretch of the walk is tied to the rest by only a few matches (the camera
swung past a blank wall at arm's length, say), that stretch can be placed
at the wrong size, and the camera then appears to leap about. A path whose
steps suddenly become many times longer than usual is refused.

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


def _options(threads: int) -> pycolmap.IncrementalPipelineOptions:
    opts = pycolmap.IncrementalPipelineOptions()
    opts.num_threads = threads
    opts.random_seed = 0
    opts.multiple_models = True
    opts.max_num_models = 3
    opts.min_model_size = 10
    # Stricter than COLMAP's defaults (15 and 30). A frame tied to the model
    # by a handful of matches is better left out than placed badly: frames
    # built on top of it inherit its error.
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
