"""Stage 2: find keypoints in every frame.

A keypoint is a small patch of the picture that can be recognised again from
a different position: a corner of a poster, a knot in the floor. Each comes
with a descriptor, 128 numbers summarising what the patch looks like. Two
keypoints in different frames are "the same thing" when their descriptors
are close.

We use SIFT (through OpenCV). It runs on a CPU and its patent has expired.
Descriptors are stored as RootSIFT (L1-normalise, square root), which matches
better than plain SIFT for free, squeezed into one byte per number.

The same extractor is used when a map is built and when a phone asks where
it is, so the two sets of descriptors are directly comparable.

`FeatureBackend` is the seam for a different extractor later (a learned one,
say): anything with an `extract` method of this shape will do.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence

import cv2
import numpy as np

DESCRIPTOR_SCALE = 512.0       # unit-length float descriptors times this, clipped to a byte


class FeatureBackend(Protocol):
    name: str

    def extract(self, gray: np.ndarray, max_features: int) -> tuple[np.ndarray, np.ndarray]:
        """Keypoints as (n, 2) float32 pixel positions and descriptors as
        (n, d) uint8. Positions use COLMAP's convention: the centre of the
        top-left pixel is (0.5, 0.5)."""
        ...


class SiftBackend:
    name = "sift"
    # A little below OpenCV's default of 0.04, so that a frame filled by one
    # blurry close-up wall still yields enough keypoints to stay tied to its
    # neighbours. Frames with plenty of texture are unaffected: they are
    # capped at `max_features` strongest either way.
    CONTRAST_THRESHOLD = 0.03

    def extract(self, gray: np.ndarray, max_features: int) -> tuple[np.ndarray, np.ndarray]:
        sift = cv2.SIFT_create(nfeatures=max_features, contrastThreshold=self.CONTRAST_THRESHOLD)
        keypoints, desc = sift.detectAndCompute(gray, None)
        if desc is None or len(keypoints) == 0:
            return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.uint8)
        xy = np.array([kp.pt for kp in keypoints], dtype=np.float32) + 0.5
        desc = desc[:len(keypoints)].astype(np.float32)
        desc /= np.maximum(desc.sum(axis=1, keepdims=True), 1e-9)
        np.sqrt(desc, out=desc)
        return xy, np.clip(np.round(desc * DESCRIPTOR_SCALE), 0, 255).astype(np.uint8)


def get_backend(name: str = "sift") -> FeatureBackend:
    if name == "sift":
        return SiftBackend()
    raise ValueError(f"unknown feature backend {name!r}; only 'sift' is built in")


def to_unit_float(desc: np.ndarray) -> np.ndarray:
    """Byte descriptors back to unit-length float32 rows, ready for dot products."""
    out = desc.astype(np.float32)
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    return out


@dataclass
class FeatureSet:
    """Keypoints and descriptors of every frame, in frame order."""
    backend: str
    keypoints: list[np.ndarray]
    descriptors: list[np.ndarray]

    def save(self, path: Path) -> None:
        counts = np.array([len(k) for k in self.keypoints], dtype=np.int64)
        np.savez(path, backend=self.backend, counts=counts,
                 keypoints=np.concatenate(self.keypoints), descriptors=np.concatenate(self.descriptors))

    @classmethod
    def load(cls, path: Path) -> "FeatureSet":
        with np.load(path) as z:
            ends = np.cumsum(z["counts"])
            starts = ends - z["counts"]
            kp, desc = z["keypoints"], z["descriptors"]
            return cls(str(z["backend"]), [kp[a:b] for a, b in zip(starts, ends)], [desc[a:b] for a, b in zip(starts, ends)])


def extract_all(image_paths: Sequence[Path], backend: FeatureBackend, max_features: int = 3000, workers: int = 4) -> FeatureSet:
    """Extract features from every image. OpenCV releases the interpreter
    lock while it works, so plain threads use all the cores."""
    def one(path: Path) -> tuple[np.ndarray, np.ndarray]:
        gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise FileNotFoundError(path)
        return backend.extract(gray, max_features)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, image_paths))
    return FeatureSet(backend.name, [r[0] for r in results], [r[1] for r in results])
