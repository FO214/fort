"""Stage 5: find the floor, which way is up, and the real-world scale.

The reconstruction from the previous stage floats in space at an arbitrary
size and tilt. This stage moves it into the map frame: metres, z up, the
floor at z = 0, and the building's main wall direction along the x axis, so
that looking down the z axis gives the game's top view (x right, y up).

How each unknown is settled:

* Up. A phone held to film a room has its picture's "down" pointing roughly
  at the floor, so the cameras themselves give a first answer (and where the
  motion log carries gravity, that is used instead: it is the same idea
  measured properly, and it also settles the sign for a phone held upside
  down). Someone walking on one floor keeps the phone at a near-constant
  height, so the camera positions lie in a plane parallel to the floor, and
  that plane's normal is a sharper estimate. It is used when the path is
  spread out enough for the plane to be well defined.
* Floor. Sort the 3D points by height: the floor shows up as the lowest
  dense layer. If no such layer exists (a featureless floor), fall back to
  the step count, then to the lowest points seen.
* Scale. The app records how high the phone was held. Real height divided
  by the camera's height above the floor in model units is the scale. The
  step count (about 0.7 m a step) gives an independent check.

Every transform here is a rotation, a uniform scale and a shift: the model
is never mirrored.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from .scan import Scan
from .sfm import SfmResult

STEP_LENGTH_M = 0.7
BAND_M = (0.3, 1.9)            # heights that count as "wall" when looking for directions


class LevelError(Exception):
    """The model could not be levelled or scaled."""


@dataclass
class Levelled:
    """The reconstruction in the map frame (metres, z up, floor at z = 0)."""
    registered: np.ndarray        # (n,) bool
    R_wc: np.ndarray              # (n, 3, 3) camera-to-map rotations
    centres: np.ndarray           # (n, 3) camera positions
    points: np.ndarray            # (m, 3)
    scale: float                  # metres per model unit
    transform: np.ndarray         # (4, 4): map = transform @ [model, 1]
    scale_source: str             # "phone_height", "steps" or "lowest_points"
    scale_confidence: float       # 0 (a guess) to 1
    up_source: str
    floor_strength: float         # how far the floor layer stands out; 0 if none
    step_ratio: Optional[float]   # path length in the map / path length from steps
    path_m: float                 # length of the camera path

    def save(self, path: Path) -> None:
        data = {k: getattr(self, k) for k in self.__dataclass_fields__}
        data["step_ratio"] = np.nan if self.step_ratio is None else self.step_ratio
        np.savez(path, **data)

    @classmethod
    def load(cls, path: Path) -> "Levelled":
        with np.load(path) as z:
            data = {k: z[k] for k in cls.__dataclass_fields__}
        for k in ("scale", "scale_confidence", "floor_strength", "path_m"):
            data[k] = float(data[k])
        for k in ("scale_source", "up_source"):
            data[k] = str(data[k])
        ratio = float(data["step_ratio"])
        data["step_ratio"] = None if np.isnan(ratio) else ratio
        return cls(**data)


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def estimate_up(sfm: SfmResult, gravity: Optional[np.ndarray]) -> tuple[np.ndarray, str]:
    """Unit "up" vector in model coordinates, and a note of how it was found."""
    reg = sfm.registered
    if gravity is not None:
        down = _unit(np.einsum("nij,nj->ni", sfm.R_wc[reg], gravity[reg]).mean(axis=0))
        source = "gravity"
    else:
        down = _unit(sfm.R_wc[reg][:, :, 1].mean(axis=0))
        source = "camera_axes"
    up = -down
    centred = sfm.centres[reg] - sfm.centres[reg].mean(axis=0)
    _, s, vt = np.linalg.svd(centred, full_matrices=False)
    normal = vt[2]
    spread_in_two_directions = s[1] > 0.2 * s[0]
    flat = s[2] < 0.25 * s[1]
    agrees = abs(float(normal @ up)) > math.cos(math.radians(12.0))
    if spread_in_two_directions and flat and agrees:
        up = normal * np.sign(normal @ up)
        source += "+camera_plane"
    return up, source


def find_floor(depth_below: np.ndarray) -> tuple[Optional[float], float]:
    """Given how far each point lies below the cameras (model units), return
    the depth of the floor and how strongly it stands out (points in the
    floor layer over the typical count at other heights).

    Walls put points at every height down to the floor and nothing below
    it, so sorted by depth the points simply stop there. Coming up from
    the deepest, the floor is at the first depth where points are as dense
    as they typically are. If the floor itself has texture it adds a spike
    at that depth, which pins it down better and gives a high strength; a
    bare floor still leaves the foot of the walls, with a strength near 1.
    None if there are too few points to say."""
    below = depth_below[depth_below > 0]
    if len(below) < 200:
        return None, 0.0
    top = float(np.percentile(below, 99.5)) * 1.1
    counts, edges = np.histogram(below, bins=120, range=(0.0, top))
    smooth = np.convolve(counts, [0.25, 0.5, 0.25], mode="same")
    typical = float(np.median(smooth[smooth > 0]))
    dense = np.flatnonzero(smooth >= 0.5 * typical)
    if len(dense) == 0:
        return None, 0.0
    edge = int(dense.max())
    lo, hi = max(0, edge - 3), min(len(smooth), edge + 2)
    peak = lo + int(np.argmax(smooth[lo:hi]))
    strength = float(smooth[peak] / typical)
    if strength >= 2.0:                                   # a floor layer: take its middle
        width = edges[1] - edges[0]
        centre = 0.5 * (edges[peak] + edges[peak + 1])
        return float(np.median(below[np.abs(below - centre) <= 1.5 * width])), strength
    # No layer, only the foot of the walls: take where the points stop.
    return float(np.percentile(below[below <= edges[min(edge + 2, len(edges) - 1)]], 99.5)), strength


def dominant_angle(xy: np.ndarray, bin_m: float = 0.05) -> float:
    """The angle (radians, in [0, pi/2)) to rotate the points back by so that
    most walls run along the axes. Walls seen from above are thin lines of
    points; turned the right way they pile into few histogram bins, so the
    sum of squared bin counts peaks."""
    if len(xy) > 40000:
        xy = xy[np.random.default_rng(0).choice(len(xy), 40000, replace=False)]

    def score(angle: float) -> float:
        c, s = math.cos(angle), math.sin(angle)
        x = xy[:, 0] * c + xy[:, 1] * s
        y = -xy[:, 0] * s + xy[:, 1] * c
        total = 0.0
        for v in (x, y):
            n_bins = max(1, int((v.max() - v.min()) / bin_m))
            total += float((np.histogram(v, bins=n_bins)[0].astype(np.float64) ** 2).sum())
        return total

    coarse = np.radians(np.arange(0.0, 90.0, 0.5))
    best = coarse[int(np.argmax([score(a) for a in coarse]))]
    fine = best + np.radians(np.arange(-0.5, 0.5001, 0.05))
    return float(fine[int(np.argmax([score(a) for a in fine]))]) % (math.pi / 2)


def level(sfm: SfmResult, scan: Scan) -> Levelled:
    """Move the reconstruction into the map frame."""
    reg = sfm.registered
    up, up_source = estimate_up(sfm, scan.gravity())
    cam_h = sfm.centres[reg] @ up
    cam_level = float(np.median(cam_h))
    tracks = sfm.track_lengths()
    solid = (tracks >= 3) & (sfm.point_error <= 2.0)
    if solid.sum() < 500:
        solid = tracks >= 2
    depth = cam_level - sfm.points[solid] @ up

    # Path length in model units, and what the step counter says it was.
    order = np.flatnonzero(reg)
    hops = np.linalg.norm(np.diff(sfm.centres[order], axis=0), axis=1)
    path_model = float(hops.sum())
    steps = [scan.frames[i].steps for i in order]
    walked_steps = (steps[-1] - steps[0]) if steps[0] is not None and steps[-1] is not None else 0
    steps_m = walked_steps * STEP_LENGTH_M if walked_steps >= 10 else None

    floor_depth, strength = find_floor(depth)
    steps_scale = steps_m / path_model if steps_m is not None and path_model > 0 else None
    if floor_depth is not None:
        scale = scan.phone_height_m / floor_depth
        source = "phone_height"
        confidence = 0.45 + 0.35 * min(1.0, strength / 4.0)
    elif steps_scale is not None:
        scale = steps_scale
        source = "steps"
        confidence = 0.35
    else:
        below = depth[depth > 0]
        if len(below) < 20:
            raise LevelError("no points below the cameras: cannot find the floor or the scale")
        floor_depth = float(np.percentile(below, 98.0))
        scale = scan.phone_height_m / floor_depth
        source = "lowest_points"
        confidence = 0.2
    if source != "steps" and steps_scale is not None:
        off = abs(math.log(scale / steps_scale))
        if off < math.log(1.15):
            confidence += 0.15
        elif off < math.log(1.3):
            confidence += 0.05
        elif off > math.log(1.4) and strength < 2.0:
            # No clear floor layer and the step count says the size is far
            # off: trust the steps.
            scale, source, confidence = steps_scale, "steps", 0.35
        elif off > math.log(1.4):
            confidence -= 0.3
    if source == "steps":
        floor_depth = scan.phone_height_m / scale
    step_ratio = scale / steps_scale if steps_scale is not None else None
    if not scan.phone_height_given and source != "steps":
        confidence *= 0.7
    confidence = float(min(0.95, max(0.05, confidence)))

    # Rotation taking `up` to +z; any horizontal axes will do for now.
    e1 = _unit(np.cross(up, [1.0, 0.0, 0.0]) if abs(up[0]) < 0.9 else np.cross(up, [0.0, 1.0, 0.0]))
    e2 = np.cross(up, e1)
    R = np.stack([e1, e2, up])
    floor_level = cam_level - floor_depth

    def to_metres(p: np.ndarray) -> np.ndarray:
        q = p @ R.T
        q[:, 2] -= floor_level
        return q * scale

    points = to_metres(sfm.points)
    centres = to_metres(sfm.centres)

    # Turn about z so the walls run along the axes, the long side along x and
    # the start of the walk in the left half; then shift the corner to (0, 0).
    wallish = solid & (points[:, 2] > BAND_M[0]) & (points[:, 2] < BAND_M[1])
    ref = points[wallish][:, :2] if wallish.sum() >= 200 else centres[reg][:, :2]
    angle = dominant_angle(ref)

    def turned(a: float, p: np.ndarray) -> np.ndarray:
        c, s = math.cos(a), math.sin(a)
        return np.stack([p[:, 0] * c + p[:, 1] * s, -p[:, 0] * s + p[:, 1] * c], axis=1)

    span = np.ptp(np.percentile(turned(angle, ref), [1, 99], axis=0), axis=0)
    if span[1] > span[0]:
        angle += math.pi / 2
    cams = turned(angle, centres[reg][:, :2])
    if cams[0, 0] > np.median(cams[:, 0]):
        angle += math.pi
    c, s = math.cos(angle), math.sin(angle)
    Rz = np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])
    points = points @ Rz.T
    centres = centres @ Rz.T
    extent = np.concatenate([points[wallish][:, :2], centres[reg][:, :2]])
    origin = np.percentile(extent, 0.5, axis=0)
    points[:, :2] -= origin
    centres[:, :2] -= origin

    R_total = Rz @ R
    transform = np.eye(4)
    transform[:3, :3] = scale * R_total
    transform[:3, 3] = [-origin[0], -origin[1], -floor_level * scale]
    return Levelled(
        registered=reg.copy(), R_wc=np.einsum("ij,njk->nik", R_total, sfm.R_wc), centres=centres, points=points,
        scale=float(scale), transform=transform, scale_source=source, scale_confidence=confidence,
        up_source=up_source, floor_strength=float(strength), step_ratio=step_ratio,
        path_m=float(scale * path_model),
    )
