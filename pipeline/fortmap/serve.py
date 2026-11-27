"""The localisation service: one camera frame in, one pose out.

    python -m fortmap.serve --maps DIR --port 8100
    python -m fortmap.serve --maps DIR --storage-root ../backend/var/storage --port 8100

This is docs/protocols.md section 4:

    POST /localize   { map_id, image_b64, fov_h_deg?, g?, prior?, t_capture_ms? }
    GET  /health
    POST /warm       { map_id }

Maps are read from `DIR/{map_id}/map.json` and `DIR/{map_id}/loc.npz` and
kept in memory once loaded. A map that is not there yet is fetched: with
`--storage-root`, from the game server's local storage folder (where a
locally run pipeline puts what it builds); on Modal, from Supabase.

CORS is open so a phone or a browser on the local network can call it.

Who may ask. The game server gives each phone in a mission a short-lived
pass for that mission's map: a JWT signed with a secret the two share
(HS256, claims `map` and `exp`). Set LOC_TOKEN_SECRET (or `--token-secret`)
and every question must carry `Authorization: Bearer <pass>` for the map it
asks about. Without the secret, as on a development machine, anyone who can
reach the service may ask.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import json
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


def _b64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def pass_allows(token: str, secret: str, map_id: str, now: Optional[float] = None) -> bool:
    """Whether `token` is the game server's unexpired pass for `map_id`.
    A compact HS256 JWT, checked by hand so the service needs no JWT library."""
    try:
        head, body, sig = token.split(".")
        if json.loads(_b64url(head)).get("alg") != "HS256":
            return False
        want = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(want, _b64url(sig)):
            return False
        claims = json.loads(_b64url(body))
        return claims.get("map") == map_id and float(claims.get("exp", 0)) > (time.time() if now is None else now)
    except (ValueError, TypeError, AttributeError, binascii.Error):
        return False


def create_app(maps_dir: Path, fetch: Optional[Fetch] = None, token_secret: Optional[str] = None) -> FastAPI:
    app = FastAPI(title="FortIRL localisation", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    store = MapStore(maps_dir, fetch)
    app.state.store = store

    def bearer(authorization: Optional[str] = Header(default=None)) -> str:
        return authorization[7:].strip() if authorization and authorization[:7].lower() == "bearer " else ""

    def allowed(token: str, map_id: str) -> None:
        if token_secret and not pass_allows(token, token_secret, map_id):
            raise HTTPException(status_code=401, detail="missing, wrong or expired pass for this map")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "maps_loaded": store.loaded()}

    @app.post("/warm")
    def warm(req: WarmRequest, token: str = Depends(bearer)) -> dict[str, Any]:
        allowed(token, req.map_id)
        if store.get(req.map_id) is None:
            return {"ok": False, "reason": "no_map"}
        return {"ok": True}

    @app.post("/localize")
    def localize(req: LocalizeRequest, token: str = Depends(bearer)) -> dict[str, Any]:
        allowed(token, req.map_id)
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
            # The field of view the answer was worked out with, and whether this picture could tell (always true when
            # the phone said). A phone that did not send one collects the sure figures and sends their middle value back.
            "fov_h_deg": round(result.fov_h_deg, 1), "fov_sure": result.fov_sure,
            "t_capture_ms": req.t_capture_ms,
            "took_ms": int(round((time.perf_counter() - started) * 1000)),
        }

    return app


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="FortIRL localisation service")
    parser.add_argument("--maps", required=True, type=Path, help="folder holding {map_id}/map.json and loc.npz (also where fetched maps are kept)")
    parser.add_argument("--storage-root", type=Path, default=None,
                        help="the game server's local storage folder: maps not yet in --maps are fetched from its maps/{user}/{map}/")
    parser.add_argument("--token-secret", default=os.environ.get("LOC_TOKEN_SECRET") or None,
                        help="require the game server's pass, signed with this secret (default: $LOC_TOKEN_SECRET; unset: open)")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args(argv)
    fetch: Optional[Fetch] = None
    if args.storage_root is not None:
        from .job import make_map_fetcher
        from .storage import LocalStorage
        fetch = make_map_fetcher(LocalStorage(args.storage_root))
    uvicorn.run(create_app(args.maps, fetch=fetch, token_secret=args.token_secret), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
