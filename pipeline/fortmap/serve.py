"""The localisation service: one camera frame in, one pose out.

    python -m fortmap.serve --maps DIR --port 8100

This is docs/protocols.md section 4:

    POST /localize   { map_id, image_b64, fov_h_deg?, g?, prior?, t_capture_ms? }
    GET  /health
    POST /warm       { map_id }

Maps are read from `DIR/{map_id}/map.json` and `DIR/{map_id}/loc.npz` and
kept in memory once loaded. `create_app` can also be given a `fetch`
function that brings a missing map's files into place (the Modal deployment
uses that to pull them from storage on first use).

CORS is open so a phone or a browser on the local network can call it.
Locally no token is needed; pass `token` (or set FORT_LOC_TOKEN) to require
`Authorization: Bearer <token>`, as the production deployment does.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Optional

import cv2
import numpy as np
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import __version__
from .localize import Localizer

MAP_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_LOADED_MAPS = 8
MAX_IMAGE_BYTES = 4_000_000

Fetch = Callable[[str, Path], bool]


class Prior(BaseModel):
    x: float
    y: float
    radius_m: float = 8.0


class LocalizeRequest(BaseModel):
    map_id: str
    image_b64: str
    fov_h_deg: Optional[float] = None
    g: Optional[list[float]] = Field(default=None, min_length=3, max_length=3)
    prior: Optional[Prior] = None
    t_capture_ms: Optional[int] = None


class WarmRequest(BaseModel):
    map_id: str


class MapStore:
    """Loaded maps, most recently used last. Loading is serialised so two
    requests for the same new map do not both build its index."""

    def __init__(self, maps_dir: Path, fetch: Optional[Fetch] = None, capacity: int = MAX_LOADED_MAPS) -> None:
        self.maps_dir = Path(maps_dir)
        self.fetch = fetch
        self.capacity = capacity
        self._loaded: OrderedDict[str, Localizer] = OrderedDict()
        self._lock = threading.Lock()

    def loaded(self) -> list[str]:
        return list(self._loaded)

    def get(self, map_id: str) -> Optional[Localizer]:
        if not MAP_ID.match(map_id):
            return None
        with self._lock:
            if map_id in self._loaded:
                self._loaded.move_to_end(map_id)
                return self._loaded[map_id]
            folder = self.maps_dir / map_id
            if not (folder / "map.json").is_file() and self.fetch is not None:
                self.fetch(map_id, folder)
            if not (folder / "map.json").is_file():
                return None
            try:
                localizer = Localizer.from_dir(folder)
            except (OSError, ValueError, KeyError):
                return None
            self._loaded[map_id] = localizer
            while len(self._loaded) > self.capacity:
                self._loaded.popitem(last=False)
            return localizer


def decode_image(image_b64: str) -> Optional[np.ndarray]:
    """A base64 JPEG (with or without a data-URL prefix) as a BGR image."""
    if image_b64.startswith("data:"):
        image_b64 = image_b64.partition(",")[2]
    if len(image_b64) > MAX_IMAGE_BYTES * 4 // 3:
        return None
    try:
        raw = base64.b64decode(image_b64, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw:
        return None
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def create_app(maps_dir: Path, fetch: Optional[Fetch] = None, token: Optional[str] = None) -> FastAPI:
    app = FastAPI(title="FortIRL localisation", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    store = MapStore(maps_dir, fetch)
    app.state.store = store

    def authorised(authorization: Optional[str] = Header(default=None)) -> None:
        if token and authorization != f"Bearer {token}":
            raise HTTPException(status_code=401, detail="missing or wrong bearer token")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "maps_loaded": store.loaded()}

    @app.post("/warm", dependencies=[Depends(authorised)])
    def warm(req: WarmRequest) -> dict[str, Any]:
        if store.get(req.map_id) is None:
            return {"ok": False, "reason": "no_map"}
        return {"ok": True}

    @app.post("/localize", dependencies=[Depends(authorised)])
    def localize(req: LocalizeRequest) -> dict[str, Any]:
        started = time.perf_counter()
        localizer = store.get(req.map_id)
        if localizer is None:
            return {"ok": False, "reason": "no_map"}
        image = decode_image(req.image_b64)
        if image is None:
            return {"ok": False, "reason": "bad_image"}
        result = localizer.localize(image, req.fov_h_deg, req.g, req.prior.model_dump() if req.prior else None)
        if not result.ok:
            return {"ok": False, "reason": result.reason}
        return {
            "ok": True,
            "x": round(result.x, 3), "y": round(result.y, 3), "z": round(result.z, 3),
            "heading_deg": round(result.heading_deg, 2), "pitch_deg": round(result.pitch_deg, 2),
            "inliers": result.inliers, "sigma_m": round(result.sigma_m, 3),
            "t_capture_ms": req.t_capture_ms,
            "took_ms": int(round((time.perf_counter() - started) * 1000)),
        }

    return app


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="FortIRL localisation service")
    parser.add_argument("--maps", required=True, type=Path, help="folder holding {map_id}/map.json and loc.npz")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args(argv)
    uvicorn.run(create_app(args.maps, token=os.environ.get("FORT_LOC_TOKEN") or None), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
