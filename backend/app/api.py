"""The HTTP side: signing in, scans on their way to becoming maps, and saved
maps. The game itself stays on the WebSocket in main.py.

See docs/protocols.md, section 6, for the calls as a table.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Optional

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator

from . import store as st
from .auth import Auth, AuthError, User, bearer
from .config import Config
from .mapdata import register_map, rescale_map, scan_map_problems
from .pipeline import SIGNATURE_HEADER, Pipeline, make_pipeline, parse_report, signed_by
from .storage import MAX_CAPTURE_BYTES, MAX_UPLOAD_BYTES, LocalStorage, Storage, StorageError, SupabaseStorage

log = logging.getLogger("loonie.api")

MAX_CLIPS = 20
MAX_MAPS_PER_USER = 30
LOC_TOKEN_S = 4 * 3600


@dataclass
class Context:
    """Everything the HTTP calls and the game socket share."""
    cfg: Config
    auth: Auth
    store: st.Store
    storage: Storage
    pipeline: Pipeline

    @classmethod
    def from_config(cls, cfg: Config) -> "Context":
        storage: Storage
        if cfg.storage == "supabase":
            if not (cfg.supabase_url and cfg.supabase_service_key):
                raise ValueError("STORAGE=supabase needs SUPABASE_URL and SUPABASE_SERVICE_KEY")
            storage = SupabaseStorage(cfg.supabase_url, cfg.supabase_service_key, cfg.supabase_bucket)
        else:
            storage = LocalStorage(cfg.storage_root, cfg.public_url, cfg.pipeline_hook_secret)
        # A pipeline run on this machine works on the same storage folder and reports back over HTTP.
        local_env = {"STORAGE_ROOT": os.path.abspath(cfg.storage_root), "PIPELINE_HOOK_SECRET": cfg.pipeline_hook_secret,
                     "PIPELINE_SERVER_URL": cfg.pipeline_server_url}
        return cls(cfg=cfg, auth=Auth(cfg), store=st.MemoryStore(), storage=storage,
                   pipeline=make_pipeline(cfg.pipeline, cfg.local_pipeline_cmd, local_env))

    # ---- shared with the game socket ---------------------------------------
    async def playable_maps(self, user_id: str) -> list[dict[str, str]]:
        """A player's own maps, for the lobby's picker."""
        return [{"id": m.id, "name": m.name, "kind": "scan"} for m in await self.store.list_maps(user_id)]

    async def load_saved_map(self, map_id: str, user_id: Optional[str]) -> None:
        """Make one of this player's saved maps loadable by id. Raises LookupError."""
        m = await self.store.get_map(map_id) if user_id else None
        if m is None or m.owner != user_id:
            raise LookupError(map_id)
        register_map({**m.data, "id": m.id, "name": m.name})

    def loc_grant(self, map_id: str, scale: float = 1.0) -> Optional[dict[str, Any]]:
        """Where a phone sends camera frames during a match on this map, and its pass for doing so.

        `scale` is how much the owner has resized the map since it was built.
        The positioning database is never rebuilt for that: it answers in the
        scan's own metres, and the phone multiplies by `scale`."""
        if not self.cfg.loc_url:
            return None
        token = ""
        if self.cfg.loc_token_secret:
            token = jwt.encode({"map": map_id, "exp": int(time.time()) + LOC_TOKEN_S}, self.cfg.loc_token_secret, algorithm="HS256")
        return {"url": self.cfg.loc_url, "token": token, "scale": round(float(scale), 6)}


class DevSignIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class ProfileEdit(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class Capture(BaseModel):
    """A capture exported from a scanning app, as one zip (docs/protocols.md, section 2)."""
    bytes: int = Field(ge=1, le=MAX_CAPTURE_BYTES)


class NewScan(BaseModel):
    """Either a scan filmed in the app (`clips`) or one imported from a scanning app (`capture`)."""
    name: str = Field(min_length=1, max_length=60)
    phone_height_m: float = Field(1.35, ge=0.6, le=2.0)
    device: dict[str, Any] = Field(default_factory=dict)
    clips: list[dict[str, float]] = Field(default_factory=list, max_length=MAX_CLIPS)
    capture: Optional[Capture] = None

    @model_validator(mode="after")
    def one_or_the_other(self) -> "NewScan":
        if bool(self.clips) == (self.capture is not None):
            raise ValueError("send either the clips of a filmed scan or one imported capture")
        return self


class MapEdit(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=60)
    # Multiply every distance by this: "the map says this doorway is 1.0 m, it is really 0.9" is 0.9.
    scale: Optional[float] = Field(None, ge=0.5, le=2.0)
    start: Optional[tuple[float, float]] = None
    helicopter: Optional[tuple[float, float]] = None


def build_router(ctx_of: Any) -> APIRouter:
    """`ctx_of()` returns the live Context, so tests can swap it."""
    r = APIRouter()

    async def user(authorization: Optional[str] = Header(None)) -> User:
        try:
            u = ctx_of().auth.verify(bearer(authorization))
        except AuthError as e:
            raise HTTPException(401, str(e)) from None
        # First sight of this account: remember it. Later the profile, not the token, holds the name.
        if await ctx_of().store.get_profile(u.id) is None:
            await ctx_of().store.upsert_profile(u.id, u.name)
        return u

    async def own_scan(scan_id: str, u: User) -> st.Scan:
        scan = await ctx_of().store.get_scan(scan_id)
        if scan is None or scan.owner != u.id:
            raise HTTPException(404, "No such scan")
        return scan

    async def own_map(map_id: str, u: User) -> st.SavedMap:
        m = await ctx_of().store.get_map(map_id)
        if m is None or m.owner != u.id:
            raise HTTPException(404, "No such map")
        return m

    # ---- signing in ----------------------------------------------------------
    @r.get("/auth/config")
    async def auth_config() -> dict[str, Any]:
        """What the app needs to know before anyone has signed in."""
        cfg = ctx_of().cfg
        supa = cfg.auth_mode == "supabase"
        return {"mode": cfg.auth_mode, "supabase_url": cfg.supabase_url if supa else None,
                "supabase_anon_key": cfg.supabase_anon_key if supa else None, "storage": ctx_of().storage.kind}

    @r.post("/auth/dev")
    async def auth_dev(body: DevSignIn) -> dict[str, Any]:
        try:
            token, u = ctx_of().auth.issue_dev(body.name)
        except AuthError as e:
            raise HTTPException(404, str(e)) from None
        await ctx_of().store.upsert_profile(u.id, u.name)
        return {"token": token, "user": {"id": u.id, "name": u.name}}

    @r.get("/me")
    async def me(u: User = Depends(user)) -> dict[str, Any]:
        p = await ctx_of().store.get_profile(u.id)
        return {"id": u.id, "name": (p or {}).get("name") or u.name, "email": u.email}

    @r.patch("/me")
    async def edit_me(body: ProfileEdit, u: User = Depends(user)) -> dict[str, Any]:
        p = await ctx_of().store.upsert_profile(u.id, body.name.strip())
        return {"id": u.id, "name": p["name"], "email": u.email}

    # ---- scans -----------------------------------------------------------------
    @r.post("/scans")
    async def new_scan(body: NewScan, u: User = Depends(user)) -> dict[str, Any]:
        c = ctx_of()
        if len(await c.store.list_maps(u.id)) >= MAX_MAPS_PER_USER:
            raise HTTPException(409, f"You already have {MAX_MAPS_PER_USER} maps. Delete one first.")
        scan = st.Scan(id=f"s_{secrets.token_hex(5)}", owner=u.id, name=body.name.strip(), map_id=f"m_{secrets.token_hex(5)}",
                       phone_height_m=body.phone_height_m, device=body.device,
                       clips=[{"duration_s": float(cl.get("duration_s", 0.0))} for cl in body.clips],
                       kind=st.IMPORT if body.capture else st.VIDEO, capture_bytes=body.capture.bytes if body.capture else 0)
        await c.store.put_scan(scan)
        folder = f"scans/{u.id}/{scan.id}"
        kinds = {".mp4": "video/mp4", ".json": "application/json", ".zip": "application/zip"}
        uploads = [{"file": f, **await c.storage.upload_link(f"{folder}/{f}", kinds[f[f.rindex("."):]])} for f in scan.files()]
        return {"scan": scan.public(), "uploads": uploads}

    @r.post("/scans/{scan_id}/done")
    async def scan_done(scan_id: str, u: User = Depends(user)) -> dict[str, Any]:
        c = ctx_of()
        scan = await own_scan(scan_id, u)
        if scan.status != st.UPLOADING:
            return {"scan": scan.public()}
        folder = f"scans/{u.id}/{scan.id}"
        missing = [f for f in scan.files() if not await c.storage.exists(f"{folder}/{f}")]
        if missing:
            raise HTTPException(409, f"Still waiting for {len(missing)} file(s): {', '.join(missing[:3])}")
        await c.storage.write(f"{folder}/scan.json", json.dumps(st.scan_json(scan), indent=1).encode(), "application/json")
        scan.status, scan.stage, scan.fraction = st.QUEUED, "queued", 0.0
        await c.store.put_scan(scan)
        try:
            await c.pipeline.start({"user_id": u.id, "scan_id": scan.id, "map_id": scan.map_id,
                                    "bucket": getattr(c.storage, "bucket_name", "local")})
        except Exception as e:                       # the scan is safe in storage; it can be started again
            log.exception("could not start the pipeline for %s", scan.id)
            scan.status, scan.error = st.FAILED, f"Could not start processing: {e}"
            await c.store.put_scan(scan)
        return {"scan": scan.public()}

    @r.get("/scans/{scan_id}")
    async def scan_status(scan_id: str, u: User = Depends(user)) -> dict[str, Any]:
        return {"scan": (await own_scan(scan_id, u)).public()}

    # ---- saved maps ------------------------------------------------------------
    @r.get("/maps/mine")
    async def my_maps(u: User = Depends(user)) -> dict[str, Any]:
        c = ctx_of()
        maps = await c.store.list_maps(u.id)
        have = {m.scan_id for m in maps}
        out = []
        for m in maps:
            preview = m.files.get("preview")
            out.append({**m.summary(), "preview_url": await c.storage.download_link(preview) if preview else None})
        # Scans that have not become a map yet (still uploading or processing, or failed).
        pending = [s.public() for s in await c.store.list_scans(u.id) if s.id not in have]
        return {"maps": out, "scans": pending}

    @r.get("/maps/{map_id}")
    async def one_map(map_id: str, u: User = Depends(user)) -> dict[str, Any]:
        c = ctx_of()
        m = await own_map(map_id, u)
        links = {k: (await c.storage.download_link(p) if p else None) for k, p in m.files.items() if k in ("preview", "splat")}
        return {**m.summary(), "map": {**m.data, "id": m.id, "name": m.name}, "links": links}

    @r.patch("/maps/{map_id}")
    async def edit_map(map_id: str, body: MapEdit, u: User = Depends(user)) -> dict[str, Any]:
        m = await own_map(map_id, u)
        data = dict(m.data)
        if body.scale is not None and abs(body.scale - 1.0) > 1e-6:
            data = rescale_map(data, body.scale)
        if body.start is not None:
            data["start"] = [round(body.start[0], 3), round(body.start[1], 3)]
        if body.helicopter is not None:
            data["helicopter"] = {**data["helicopter"], "x": round(body.helicopter[0], 3), "y": round(body.helicopter[1], 3)}
        problems = scan_map_problems({**data, "id": m.id})
        if problems:
            raise HTTPException(422, "That would break the map: " + "; ".join(problems))
        if body.name is not None:
            m.name = body.name.strip()
            data["name"] = m.name
        m.data = data
        await ctx_of().store.put_map(m)
        return {**m.summary(), "map": {**m.data, "id": m.id, "name": m.name}}

    @r.delete("/maps/{map_id}")
    async def delete_map(map_id: str, u: User = Depends(user)) -> dict[str, Any]:
        c = ctx_of()
        m = await own_map(map_id, u)
        await c.storage.remove_tree(f"maps/{u.id}/{m.id}")
        if m.scan_id:
            await c.storage.remove_tree(f"scans/{u.id}/{m.scan_id}")
        await c.store.delete_map(m.id)
        return {"deleted": m.id}

    # ---- the pipeline reporting back ---------------------------------------------
    @r.post("/hooks/pipeline")
    async def pipeline_hook(request: Request) -> dict[str, Any]:
        c = ctx_of()
        body = await request.body()
        if not signed_by(c.cfg.pipeline_hook_secret, body, request.headers.get(SIGNATURE_HEADER)):
            raise HTTPException(401, "bad signature")
        try:
            rep = parse_report(body)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        scan = await c.store.get_scan(rep["scan_id"])
        if scan is None:
            raise HTTPException(404, "No such scan")
        status = rep["status"]
        scan.stage = str(rep.get("stage") or scan.stage)[:60]
        scan.fraction = max(0.0, min(1.0, float(rep.get("fraction") or 0.0)))

        if status == "failed":
            scan.status, scan.error = st.FAILED, str(rep.get("error") or "Processing failed")[:400]
        elif status == "processing":
            if scan.status in (st.QUEUED, st.PROCESSING):
                scan.status = st.PROCESSING
        else:
            # Only this map's own folder: a report cannot point a map at somebody else's files.
            home = f"maps/{scan.owner}/{scan.map_id}/"
            files = {k: v for k, v in (rep.get("files") or {}).items()
                     if k in ("map", "loc", "preview", "splat") and (v is None or (isinstance(v, str) and v.startswith(home) and ".." not in v))}
            existing = await c.store.get_map(scan.map_id)
            if status == "playable":
                data = rep.get("map")
                problems = scan_map_problems({**data, "id": scan.map_id}) if isinstance(data, dict) else ["the report carried no map"]
                if problems:
                    scan.status, scan.error = st.FAILED, ("The scan could not be turned into a playable map: " + "; ".join(problems))[:400]
                else:
                    assert isinstance(data, dict)
                    data = {**data, "id": scan.map_id, "name": scan.name, "kind": "scan", "origin": None}
                    await c.store.put_map(st.SavedMap(id=scan.map_id, owner=scan.owner, name=scan.name, status=st.PLAYABLE,
                                                      data=data, files={**(existing.files if existing else {}), **files}, scan_id=scan.id,
                                                      created_at=existing.created_at if existing else 0.0))
                    scan.status, scan.error = st.PLAYABLE, None
            elif existing is not None:                 # complete: the splat has arrived
                existing.status = st.COMPLETE
                existing.files = {**existing.files, **files}
                await c.store.put_map(existing)
                scan.status, scan.fraction = st.COMPLETE, 1.0
        await c.store.put_scan(scan)
        return {"ok": True, "status": scan.status}

    # ---- local storage's own links -------------------------------------------------
    @r.put("/files/{token}")
    async def put_file(token: str, request: Request) -> dict[str, Any]:
        s = ctx_of().storage
        if not isinstance(s, LocalStorage):
            raise HTTPException(404)
        try:
            path = s.open_token(token, "put")
        except StorageError as e:
            raise HTTPException(403, str(e)) from None
        size = 0
        limit = MAX_CAPTURE_BYTES if path.endswith("/" + st.CAPTURE_FILE) else MAX_UPLOAD_BYTES
        target = s.file(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        with part.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    f.close()
                    part.unlink(missing_ok=True)
                    raise HTTPException(413, "That file is too big")
                f.write(chunk)
        part.replace(target)
        return {"ok": True, "bytes": size}

    @r.get("/files/{token}")
    async def get_file(token: str) -> Response:
        s = ctx_of().storage
        if not isinstance(s, LocalStorage):
            raise HTTPException(404)
        try:
            path = s.open_token(token, "get")
            data = await s.read(path)
        except StorageError as e:
            raise HTTPException(403 if "link" in str(e) else 404, str(e)) from None
        kind = ("image/png" if path.endswith(".png") else "application/json" if path.endswith(".json") else "application/octet-stream")
        return Response(content=data, media_type=kind)

    return r
