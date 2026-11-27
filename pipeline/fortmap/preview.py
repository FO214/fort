"""Stage 11: draw the floor plan as a picture, `preview.png`.

A clean top view for the app's map list: walkable floor in a light tone,
walls as dark lines, doors as gaps picked out in colour, the start and the
helicopter marked. North on the picture is the map's +y, as in the game.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .geometry import inside_walls

PIXELS_PER_M = 40
MARGIN_M = 0.6
BACKGROUND = (250, 248, 245)
FLOOR = (226, 232, 238)
WALL = (40, 36, 32)
DOOR = (60, 170, 240)          # BGR: amber
START = (90, 160, 60)
HELICOPTER = (60, 60, 200)


def draw_preview(m: dict[str, Any], path: Path, pixels_per_m: int = PIXELS_PER_M) -> None:
    walls = np.asarray(m["walls"], dtype=np.float64)
    lo = np.minimum(walls[:, :2].min(axis=0), walls[:, 2:].min(axis=0)) - MARGIN_M
    hi = np.maximum(walls[:, :2].max(axis=0), walls[:, 2:].max(axis=0)) + MARGIN_M
    scale = min(float(pixels_per_m), 2400.0 / float((hi - lo).max()))
    width, height = (np.ceil((hi - lo) * scale).astype(int)).tolist()

    def px(x: float, y: float) -> tuple[int, int]:
        return int(round((x - lo[0]) * scale)), int(round((hi[1] - y) * scale))

    # Floor: test a coarse grid of points and blow it up.
    step = 4
    xs = lo[0] + (np.arange(0, width, step) + step / 2) / scale
    ys = hi[1] - (np.arange(0, height, step) + step / 2) / scale
    grid = np.stack(np.meshgrid(xs, ys), axis=2).reshape(-1, 2)
    floor = inside_walls(grid, m["walls"]).reshape(len(ys), len(xs)).astype(np.uint8)
    floor = cv2.resize(floor, (width, height), interpolation=cv2.INTER_NEAREST).astype(bool)
    img = np.full((height, width, 3), BACKGROUND, np.uint8)
    img[floor] = FLOOR

    thickness = max(2, int(round(0.08 * scale)))
    for x1, y1, x2, y2 in m["walls"]:
        cv2.line(img, px(x1, y1), px(x2, y2), WALL, thickness, cv2.LINE_AA)
    for x1, y1, x2, y2 in m.get("doors", []):
        cv2.line(img, px(x1, y1), px(x2, y2), DOOR, max(2, thickness // 2), cv2.LINE_AA)
    h = m["helicopter"]
    cv2.circle(img, px(h["x"], h["y"]), int(round(float(h["radius_m"]) * scale)), HELICOPTER, 2, cv2.LINE_AA)
    cv2.putText(img, "H", (px(h["x"], h["y"])[0] - 8, px(h["x"], h["y"])[1] + 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, HELICOPTER, 2, cv2.LINE_AA)
    cv2.circle(img, px(*m["start"]), max(4, int(round(0.18 * scale))), START, -1, cv2.LINE_AA)
    cv2.imwrite(str(path), img)
