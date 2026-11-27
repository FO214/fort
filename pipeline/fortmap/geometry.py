"""Small 2D geometry helpers shared by the map-building stages.

Walls are straight segments `[x1, y1, x2, y2]` in metres. The walls the
pipeline emits always form closed loops (the edge of the walkable area, and
the edges of the holes in it), which is what makes the "even-odd" test
below exact: a point is in walkable space when a ray from it to infinity
crosses the walls an odd number of times.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

Wall = tuple[float, float, float, float]


def distance_to_walls(points: np.ndarray, walls: Sequence[Wall], chunk: int = 4000) -> np.ndarray:
    """Distance from each of `points` (k, 2) to the nearest wall segment."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    out = np.full(len(points), np.inf)
    if len(walls) == 0:
        return out
    w = np.asarray(walls, dtype=np.float64)
    a = w[:, :2]
    ab = w[:, 2:] - a
    len2 = np.maximum((ab ** 2).sum(axis=1), 1e-12)
    for start in range(0, len(points), chunk):
        p = points[start:start + chunk]
        ap = p[:, None, :] - a[None, :, :]
        t = np.clip((ap * ab[None, :, :]).sum(axis=2) / len2[None, :], 0.0, 1.0)
        nearest = a[None, :, :] + t[:, :, None] * ab[None, :, :]
        out[start:start + chunk] = np.sqrt(((p[:, None, :] - nearest) ** 2).sum(axis=2)).min(axis=1)
    return out


def inside_walls(points: np.ndarray, walls: Sequence[Wall], chunk: int = 4000) -> np.ndarray:
    """Even-odd test: True for points enclosed by an odd number of wall loops."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    out = np.zeros(len(points), bool)
    if len(walls) == 0:
        return out
    w = np.asarray(walls, dtype=np.float64)
    x1, y1, x2, y2 = w[:, 0], w[:, 1], w[:, 2], w[:, 3]
    dy = np.where(y2 == y1, 1.0, y2 - y1)
    for start in range(0, len(points), chunk):
        px = points[start:start + chunk, 0][:, None]
        py = points[start:start + chunk, 1][:, None]
        straddles = (y1[None, :] > py) != (y2[None, :] > py)
        x_at = x1[None, :] + (py - y1[None, :]) * (x2 - x1)[None, :] / dy[None, :]
        out[start:start + chunk] = (np.count_nonzero(straddles & (px < x_at), axis=1) % 2) == 1
    return out


def ray_hit_distance(origin: np.ndarray, direction: np.ndarray, walls: Sequence[Wall]) -> float:
    """How far a ray travels before it meets a wall; infinity if it never does."""
    w = np.asarray(walls, dtype=np.float64)
    a = w[:, :2] - origin
    e = w[:, 2:] - w[:, :2]
    denom = direction[0] * e[:, 1] - direction[1] * e[:, 0]
    ok = np.abs(denom) > 1e-12
    safe = np.where(ok, denom, 1.0)
    t = (a[:, 0] * e[:, 1] - a[:, 1] * e[:, 0]) / safe            # along the ray
    u = (a[:, 0] * direction[1] - a[:, 1] * direction[0]) / safe  # along the wall
    hit = ok & (t > 1e-9) & (u >= 0.0) & (u <= 1.0)
    return float(t[hit].min()) if hit.any() else float("inf")


def polygon_area(poly: np.ndarray) -> float:
    """Signed area: positive when the vertices run counter-clockwise."""
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def polyline_length(points: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())
