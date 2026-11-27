"""Hand-built scenes for testing single stages without running COLMAP.

`two_rooms()` is the building from the game server's own nav tests, scaled
down: two rooms side by side with one door between them.

    y=3 +-----------+-----------+
        |           |           |
        |   west   door  east   |      door gap: x = 4, y from 1 to 2
        |           |           |
    y=0 +-----------+-----------+
       x=0         x=4         x=8

Points are scattered over the walls at wall height, and each camera
"observes" the points it has a clear line to, which is all the floor-plan
stage needs.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from fortmap.level import Levelled
from fortmap.scan import Frame, Scan
from fortmap.sfm import SfmResult

WALLS = [
    (0.0, 0.0, 8.0, 0.0), (8.0, 0.0, 8.0, 3.0), (8.0, 3.0, 0.0, 3.0), (0.0, 3.0, 0.0, 0.0),
    (4.0, 0.0, 4.0, 1.0), (4.0, 2.0, 4.0, 3.0),
]
DOOR = (4.0, 1.0, 4.0, 2.0)
CAMERA_HEIGHT = 1.35


def _blocked(cams: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """(cameras, points) bool: does a wall cut the line of sight? The line
    stops just short of the point, which itself sits on a wall."""
    c = cams[:, None, :]
    p = c + (pts[None, :, :] - c) * 0.995
    blocked = np.zeros((len(cams), len(pts)), bool)

    def orient(a: np.ndarray, b: np.ndarray, q: np.ndarray) -> np.ndarray:
        return (b[..., 0] - a[..., 0]) * (q[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (q[..., 0] - a[..., 0])

    for x1, y1, x2, y2 in WALLS:
        a, b = np.array([x1, y1]), np.array([x2, y2])
        d1, d2 = orient(a, b, c), orient(a, b, p)
        d3, d4 = orient(c, p, a), orient(c, p, b)
        blocked |= ((d1 > 0) != (d2 > 0)) & ((d3 > 0) != (d4 > 0))
    return blocked


@dataclass
class Scene:
    sfm: SfmResult
    lev: Levelled


def two_rooms(seed: int = 0) -> Scene:
    rng = np.random.default_rng(seed)
    # A walk round the west room, through the door, round the east room.
    corners = np.array([[1.0, 1.5], [1.0, 0.8], [3.0, 0.8], [3.0, 2.2], [1.2, 2.2], [1.2, 1.5], [3.2, 1.5], [4.8, 1.5],
                        [5.0, 0.8], [7.0, 0.8], [7.0, 2.2], [5.0, 2.2], [5.0, 1.5]])
    path = np.concatenate([np.linspace(a, b, 6, endpoint=False) for a, b in zip(corners[:-1], corners[1:])])
    centres = np.column_stack([path, np.full(len(path), CAMERA_HEIGHT)])

    pts = []
    for x1, y1, x2, y2 in WALLS:
        n = int(np.hypot(x2 - x1, y2 - y1) / 0.015)
        t = rng.random(n)
        pts.append(np.column_stack([x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, rng.uniform(0.35, 1.85, n)]))
    points = np.concatenate(pts)
    points[:, :2] += rng.normal(0.0, 0.01, (len(points), 2))            # a centimetre of noise

    sees = ~_blocked(path, points[:, :2])
    sees &= np.linalg.norm(points[None, :, :2] - path[:, None, :], axis=2) < 7.0
    frame, point = np.nonzero(sees)
    n = len(path)
    sfm = SfmResult(
        registered=np.ones(n, bool), R_wc=np.tile(np.eye(3), (n, 1, 1)), centres=centres,
        width=960, height=540, focal=711.7, cx=480.0, cy=270.0, radial_k=0.0,
        points=points, point_error=np.full(len(points), 0.5), point_rgb=np.zeros((len(points), 3), np.uint8),
        obs_point=point.astype(np.int64), obs_frame=frame.astype(np.int64), obs_keypoint=np.zeros(len(point), np.int64),
    )
    lev = Levelled(
        registered=np.ones(n, bool), R_wc=sfm.R_wc, centres=centres, points=points, scale=1.0, transform=np.eye(4),
        scale_source="phone_height", scale_confidence=0.9, up_source="gravity", floor_strength=5.0, step_ratio=1.0,
        path_m=float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum()),
    )
    return Scene(sfm, lev)


def camera_rotation(heading_deg: float, pitch_deg: float = 0.0, roll_deg: float = 0.0) -> np.ndarray:
    """Camera-to-world rotation (columns: right, down, forward) for a camera
    at a compass heading, in a z-up world. Same convention as the synthetic
    renderer."""
    h, p, r = np.radians([heading_deg, pitch_deg, roll_deg])
    fwd = np.array([np.sin(h) * np.cos(p), np.cos(h) * np.cos(p), np.sin(p)])
    right0 = np.array([np.cos(h), -np.sin(h), 0.0])
    down0 = np.cross(fwd, right0)
    right = np.cos(r) * right0 + np.sin(r) * down0
    down = -np.sin(r) * right0 + np.cos(r) * down0
    return np.column_stack([right, down, fwd])


ROOM_CAMERA_HEIGHT = 1.4


def room_camera_centres() -> np.ndarray:
    """True camera positions of `room_model`, in metres, z up: an L-shaped
    walk, there and back, so that the positions span a plane."""
    out = np.concatenate([np.linspace([1.0, 1.0], [5.0, 1.0], 20), np.linspace([5.0, 1.2], [5.0, 3.0], 12)])
    xy = np.concatenate([out, out[::-1] + 0.15])
    return np.column_stack([xy, ROOM_CAMERA_HEIGHT + 0.02 * np.sin(np.arange(len(xy)))])


def room_model(seed: int = 0, scale: float = 0.37, tilt_deg: float = 25.0, floor_points: bool = True,
               upside_down: bool = False, with_gravity: bool = True, turn_deg: float = 17.0,
               step_m: float = 0.7, wall_from_m: float = 0.0) -> tuple[SfmResult, Scan, float]:
    """A 6 x 4 m room reconstructed "by COLMAP": the true scene shrunk by
    `scale`, tilted, turned and moved, as an arbitrary SfM frame would be.
    Returns the model, the matching scan record and the true camera height."""
    rng = np.random.default_rng(seed)
    height = ROOM_CAMERA_HEIGHT
    centres = room_camera_centres()
    xy = centres[:, :2]
    n = len(xy)
    headings = np.concatenate([np.full(20, 90.0), np.full(12, 0.0), np.full(12, 180.0), np.full(20, 270.0)]) + rng.uniform(-25, 25, n)
    R = np.stack([camera_rotation(h, rng.uniform(-8, 2), (180.0 if upside_down else 0.0) + rng.uniform(-3, 3)) for h in headings])
    gravity = np.einsum("nji,j->ni", R, np.array([0.0, 0.0, -1.0]))

    walls = []
    for a, b in (((0, 0), (6, 0)), ((6, 0), (6, 4)), ((6, 4), (0, 4)), ((0, 4), (0, 0))):
        t = rng.random(1500)
        walls.append(np.column_stack([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, rng.uniform(wall_from_m, 2.5, 1500)]))
    parts = walls + [np.column_stack([rng.uniform(0, 6, 800), rng.uniform(0, 4, 800), np.full(800, 2.5)])]
    if floor_points:
        parts.append(np.column_stack([rng.uniform(0, 6, 1500), rng.uniform(0, 4, 1500), rng.normal(0.0, 0.005, 1500)]))
    points = np.concatenate(parts)

    # The arbitrary frame: rotate about a tilted axis, shrink, shift.
    tilt, turn = np.radians(tilt_deg), np.radians(turn_deg)
    Rx = np.array([[1, 0, 0], [0, np.cos(tilt), -np.sin(tilt)], [0, np.sin(tilt), np.cos(tilt)]])
    Rz = np.array([[np.cos(turn), -np.sin(turn), 0], [np.sin(turn), np.cos(turn), 0], [0, 0, 1]])
    Q = Rx @ Rz
    shift = np.array([3.0, -2.0, 7.0])
    m = len(points)
    sfm = SfmResult(
        registered=np.ones(n, bool), R_wc=np.einsum("ij,njk->nik", Q, R), centres=scale * centres @ Q.T + shift,
        width=960, height=540, focal=711.7, cx=480.0, cy=270.0, radial_k=0.0,
        points=scale * points @ Q.T + shift, point_error=np.full(m, 0.5), point_rgb=np.zeros((m, 3), np.uint8),
        obs_point=np.repeat(np.arange(m), 3), obs_frame=np.tile(np.arange(3), m), obs_keypoint=np.zeros(3 * m, np.int64),
    )
    walked = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))])
    frames = [Frame(path=None, t=i / 3.0, g=tuple(gravity[i]) if with_gravity else None, steps=int(walked[i] / step_m))  # type: ignore[arg-type]
              for i in range(n)]
    scan = Scan(name="room", phone_height_m=height, phone_height_given=True, fov_h_deg=68.0, width=960, height=540, frames=frames)
    return sfm, scan, height


def thick_wall_map() -> dict:
    """A hand-written, valid map: two 4 x 3 m rooms joined by a doorway
    through a wall 0.4 m thick. The walls are one closed loop round the
    walkable area. Route nodes: one in each room and one a good step to
    either side of the doorway (none in it)."""
    loop = [(0, 0), (4, 0), (4, 1.05), (4.4, 1.05), (4.4, 0), (8.4, 0), (8.4, 3), (4.4, 3), (4.4, 1.95), (4, 1.95), (4, 3), (0, 3)]
    walls = [[*a, *b] for a, b in zip(loop, loop[1:] + loop[:1])]
    return {
        "id": "m_thick", "name": "Thick wall", "kind": "scan", "version": 2, "origin": None, "rotation_deg": 0,
        "start": [1.0, 1.5],
        "helicopter": {"x": 7.0, "y": 1.5, "radius_m": 2.5, "qr": "LOONIE:HELI"},
        "outline": [list(p) for p in loop], "walls": walls, "doors": [[4.2, 1.05, 4.2, 1.95]], "labels": [],
        "graph": {"nodes": {"w": [2.0, 1.5], "wd": [3.3, 1.5], "ed": [5.1, 1.5], "e": [6.4, 1.5]},
                  "edges": [["w", "wd"], ["wd", "ed"], ["ed", "e"]]},
        "spawn": {"mode": "points", "min_m": 6, "max_m": 14, "hidden": True},
        "spawn_points": [[6.5, 1.5], [2.0, 1.5], [7.4, 2.2], [1.0, 0.8]],
        "loc": {"db": "loc.npz", "scale": 1.0, "cam_height_m": 1.35},
        "stats": {"area_m2": 24.4, "path_m": 20.0, "frames": 60, "points": 5000, "scale_source": "phone_height", "scale_confidence": 0.8},
    }
