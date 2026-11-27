"""The game server's own map loader and route finder, imported as they are.

A map is only useful if the server accepts it, so the pipeline checks its
output with the server's code instead of a copy that could drift. The
server lives in `backend/` next to `pipeline/`; set `FORT_BACKEND_DIR` if it
is somewhere else (the Modal image does).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def backend_dir() -> Path:
    override = os.environ.get("FORT_BACKEND_DIR")
    path = Path(override) if override else Path(__file__).resolve().parents[2] / "backend"
    if not (path / "app" / "nav.py").is_file():
        raise ImportError(f"game server code not found at {path}; set FORT_BACKEND_DIR to the backend folder")
    return path


_path = str(backend_dir())
if _path not in sys.path:
    sys.path.insert(0, _path)

from app.mapdata import MapData  # noqa: E402
from app.nav import AT_NODE_M, Nav, segments_cross  # noqa: E402
from app.world import REPLAN_S, WALKER  # noqa: E402

__all__ = ["MapData", "Nav", "segments_cross", "AT_NODE_M", "REPLAN_S", "WALKER", "backend_dir"]
