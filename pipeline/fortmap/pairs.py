"""Stage 3: decide which frames to compare, and match their keypoints.

Comparing every frame with every other is far too slow, and pointless: most
pairs show different rooms. Two kinds of pair are worth trying:

* Neighbours in time. Frames a second or two apart overlap almost always.
* Loop closures. When the walker comes back to a place seen earlier, the two
  visits must be tied together or the map drifts apart. To find these each
  frame gets a short "what does this place look like" summary (a VLAD
  vector: how its descriptors differ from a small set of typical ones,
  learnt from this very scan) and the most similar non-neighbours are tried.

Matching a pair keeps a keypoint only if its best partner in the other frame
is clearly better than the runner-up (Lowe's ratio test) and the choice is
mutual. Wrong pairs that survive are thrown out later, when COLMAP checks
that the matches agree with one rigid camera motion.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Sequence

import cv2
import numpy as np

from .features import FeatureSet, to_unit_float

Pair = tuple[int, int]


def sequential_pairs(n: int, overlap: int) -> list[Pair]:
    """Every frame with the `overlap` frames that follow it."""
    return [(i, j) for i in range(n) for j in range(i + 1, min(n, i + overlap + 1))]


def place_vectors(descriptors: Sequence[np.ndarray], words: int = 64, seed: int = 0) -> np.ndarray:
    """One unit-length VLAD vector per frame."""
    rng = np.random.default_rng(seed)
    sample = np.concatenate([d[rng.choice(len(d), min(len(d), 200), replace=False)] for d in descriptors if len(d)])
    sample = to_unit_float(sample)
    words = min(words, max(2, len(sample) // 20))
    cv2.setRNGSeed(seed)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1e-3)
    _, _, centres = cv2.kmeans(sample, words, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
    out = np.zeros((len(descriptors), words * centres.shape[1]), np.float32)
    for i, d in enumerate(descriptors):
        if len(d) == 0:
            continue
        f = to_unit_float(d)
        nearest = (f @ centres.T).argmax(axis=1)
        v = np.zeros_like(centres)
        np.add.at(v, nearest, f - centres[nearest])
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)      # each word counts equally
        v = np.sign(v) * np.sqrt(np.abs(v))
        out[i] = (v / max(float(np.linalg.norm(v)), 1e-9)).ravel()
    return out


def loop_pairs(descriptors: Sequence[np.ndarray], gap: int, top_k: int = 6) -> list[Pair]:
    """For each frame, the `top_k` most similar frames at least `gap` apart in time."""
    n = len(descriptors)
    if n <= gap + 1:
        return []
    v = place_vectors(descriptors)
    sim = v @ v.T
    idx = np.arange(n)
    sim[np.abs(idx[:, None] - idx[None, :]) <= gap] = -np.inf
    pairs: set[Pair] = set()
    for i in range(n):
        for j in np.argsort(-sim[i])[:top_k]:
            if np.isfinite(sim[i, j]):
                pairs.add((min(i, int(j)), max(i, int(j))))
    return sorted(pairs)


def match_descriptors(a: np.ndarray, b: np.ndarray, ratio: float = 0.8) -> np.ndarray:
    """Mutual nearest neighbours that pass the ratio test, as (m, 2) indices
    into `a` and `b`. Both inputs are unit-length float rows."""
    if len(a) < 2 or len(b) < 2:
        return np.zeros((0, 2), np.uint32)
    sim = a @ b.T
    rows = np.arange(len(a))
    best_b = sim.argmax(axis=1)
    best_a = sim.argmax(axis=0)
    best = sim[rows, best_b]
    sim[rows, best_b] = -1.0
    second = sim.max(axis=1)
    # Descriptors are unit length, so distance follows from the dot product.
    d1 = np.sqrt(np.maximum(2.0 - 2.0 * best, 0.0))
    d2 = np.sqrt(np.maximum(2.0 - 2.0 * second, 0.0))
    keep = (d1 < ratio * d2) & (best_a[best_b] == rows)
    return np.stack([rows[keep], best_b[keep]], axis=1).astype(np.uint32)


def match_pairs(features: FeatureSet, pairs: Sequence[Pair], ratio: float = 0.8, min_matches: int = 15,
                workers: int = 4) -> dict[Pair, np.ndarray]:
    """Match every listed pair; pairs with too few matches are dropped."""
    unit = [to_unit_float(d) for d in features.descriptors]

    def one(pair: Pair) -> tuple[Pair, np.ndarray]:
        return pair, match_descriptors(unit[pair[0]], unit[pair[1]], ratio)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, pairs))
    return {pair: m for pair, m in results if len(m) >= min_matches}
