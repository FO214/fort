"""Stage 8: assemble `map.json`.

The file is the game server's map format with a few keys added, exactly as
laid out in docs/protocols.md section 3. A scanned map has no place on the
globe (`origin` is null): positions on it come from the camera.
"""
from __future__ import annotations

from typing import Any

from .floorplan import FloorPlan
from .level import Levelled
from .navgraph import HELICOPTER_RADIUS_M, NavLayout

MAP_VERSION = 2
LOC_DB_NAME = "loc.npz"


def _r(v: float) -> float:
    return round(float(v), 3)


def build_map(map_id: str, name: str, plan: FloorPlan, layout: NavLayout, lev: Levelled,
              phone_height_m: float, frames: int, points: int) -> dict[str, Any]:
    return {
        "id": map_id,
        "name": name,
        "kind": "scan",
        "version": MAP_VERSION,
        "origin": None,
        "rotation_deg": 0,
        "start": [_r(layout.start[0]), _r(layout.start[1])],
        "helicopter": {"x": _r(layout.helicopter[0]), "y": _r(layout.helicopter[1]),
                       "radius_m": HELICOPTER_RADIUS_M, "qr": "LOONIE:HELI"},
        "outline": [[_r(x), _r(y)] for x, y in plan.outline],
        "walls": [[_r(v) for v in w] for w in plan.walls],
        "doors": [[_r(v) for v in d] for d in plan.doors],
        "labels": [],
        "graph": {
            "nodes": {k: [_r(p[0]), _r(p[1])] for k, p in layout.nodes.items()},
            "edges": [[a, b] for a, b in layout.edges],
        },
        "spawn": {"mode": "points", "min_m": 6, "max_m": 14, "hidden": True},
        "spawn_points": [[_r(p[0]), _r(p[1])] for p in layout.spawn_points],
        "loc": {"db": LOC_DB_NAME, "scale": 1.0, "cam_height_m": _r(phone_height_m)},
        "stats": {
            "area_m2": round(plan.area_m2, 1),
            "path_m": round(lev.path_m, 1),
            "frames": int(frames),
            "points": int(points),
            "scale_source": lev.scale_source,
            "scale_confidence": round(lev.scale_confidence, 2),
        },
    }
