"""Stage 10: the positioning database, `loc.npz`.

To find where a new photo was taken we need landmarks: things with a known
position on the map that can be recognised in the photo. The 3D points from
the reconstruction are exactly that. For each one we keep its position in
the map frame (metres) and one descriptor, the average RootSIFT descriptor
of all the keypoints that saw it, stored as bytes.

Only well-observed points are kept (seen in at least three frames, with a
small reprojection error), best-observed first, up to a cap that keeps the
file well under 50 MB.

Also stored: the scan camera's focal length as a fraction of image width
(used when a query does not say its field of view), its radial distortion,
the floor height (always 0 in the map frame), and the scan's camera poses
together with which of them saw each point, so that a query with a rough
idea of where it is can be matched against nearby landmarks only.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .features import DESCRIPTOR_SCALE, FeatureSet, to_unit_float
from .level import Levelled
from .sfm import SfmResult

MAX_POINTS = 120_000
MIN_TRACK = 3
MAX_ERROR_PX = 2.5
DB_VERSION = 1


@dataclass
class LocDb:
    xyz: np.ndarray               # (n, 3) float32, map frame, metres
    desc: np.ndarray              # (n, 128) uint8 RootSIFT
    n_obs: np.ndarray             # (n,) uint16: frames that saw the point
    kf_xyz: np.ndarray            # (k, 3) float32 scan camera positions
    kf_R: np.ndarray              # (k, 3, 3) float32 camera-to-map rotations
    pt_kf_ptr: np.ndarray         # (n + 1,) int32: point i was seen by pt_kf_idx[ptr[i]:ptr[i+1]]
    pt_kf_idx: np.ndarray         # int32 indices into the keyframe arrays
    focal_ratio: float            # focal length / image width of the scan camera
    radial_k: float
    floor_z: float
    backend: str

    def save(self, path: Path) -> None:
        np.savez(path, version=DB_VERSION, **{k: getattr(self, k) for k in self.__dataclass_fields__})

    @classmethod
    def load(cls, path: Path) -> "LocDb":
        with np.load(path) as z:
            data = {k: z[k] for k in cls.__dataclass_fields__}
        for k in ("focal_ratio", "radial_k", "floor_z"):
            data[k] = float(data[k])
        data["backend"] = str(data["backend"])
        return cls(**data)


def build_locdb(lev: Levelled, sfm: SfmResult, features: FeatureSet, max_points: int = MAX_POINTS) -> LocDb:
    tracks = sfm.track_lengths()
    keep = (tracks >= MIN_TRACK) & (sfm.point_error <= MAX_ERROR_PX)
    keep &= (lev.points[:, 2] > -0.5) & (lev.points[:, 2] < 4.0)
    chosen = np.flatnonzero(keep)
    chosen = chosen[np.argsort(-tracks[chosen], kind="stable")][:max_points]
    new_index = np.full(len(sfm.points), -1, np.int64)
    new_index[chosen] = np.arange(len(chosen))

    # Average descriptor per point, over every keypoint that observed it.
    total = np.zeros((len(chosen), features.descriptors[0].shape[1]), np.float32)
    obs_new = new_index[sfm.obs_point]
    used = obs_new >= 0
    for frame in np.unique(sfm.obs_frame[used]):
        sel = used & (sfm.obs_frame == frame)
        np.add.at(total, obs_new[sel], to_unit_float(features.descriptors[frame][sfm.obs_keypoint[sel]]))
    total /= np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-9)
    desc = np.clip(np.round(total * DESCRIPTOR_SCALE), 0, 255).astype(np.uint8)

    # Keyframes, and which of them saw each point.
    frames = np.flatnonzero(lev.registered)
    kf_of_frame = np.full(len(lev.registered), -1, np.int64)
    kf_of_frame[frames] = np.arange(len(frames))
    order = np.argsort(obs_new[used], kind="stable")
    pt_sorted = obs_new[used][order]
    ptr = np.searchsorted(pt_sorted, np.arange(len(chosen) + 1)).astype(np.int32)
    return LocDb(
        xyz=lev.points[chosen].astype(np.float32),
        desc=desc,
        n_obs=np.minimum(tracks[chosen], 65535).astype(np.uint16),
        kf_xyz=lev.centres[frames].astype(np.float32),
        kf_R=lev.R_wc[frames].astype(np.float32),
        pt_kf_ptr=ptr,
        pt_kf_idx=kf_of_frame[sfm.obs_frame[used][order]].astype(np.int32),
        focal_ratio=float(sfm.focal / sfm.width),
        radial_k=float(sfm.radial_k),
        floor_z=0.0,
        backend=features.backend,
    )
