"""One scan, start to finish, against storage: download, build, upload,
and tell the game server how it is going.

This is the logic the Modal functions call. It is kept free of Modal so it
can be tested with `LocalStorage` and a pretend game server.

Storage layout:

    scans/{user_id}/{scan_id}/...                 what the app uploaded
    maps/{user_id}/{map_id}/map.json              what we produce
    maps/{user_id}/{map_id}/loc.npz
    maps/{user_id}/{map_id}/preview.png
    maps/{user_id}/{map_id}/splat.ply             later, optional

Progress and results go to the game server as `POST {SERVER_URL}/hooks/pipeline`
with a JSON body

    { "scan_id", "status": "processing" | "playable" | "complete" | "failed",
      "stage", "fraction", "map", "files", "error" }

and a header `X-Fort-Signature`: the hex HMAC-SHA256 of the raw body under
the shared secret. `map` is the whole map.json when status is "playable",
otherwise null. `files` holds the storage paths of what has been uploaded.

A scan is "playable" as soon as the map and the positioning database are
up. The splat is trained afterwards and only decorates the map preview, so
a failed splat still ends in "complete", with `files.splat` null and the
reason in `error`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from .level import Levelled
from .mapfile import LOC_DB_NAME
from .run import PipelineResult, run_pipeline
from .sfm import SfmResult
from .splat import prepare_splat_inputs, train_splat
from .storage import Storage

HookSender = Callable[[dict[str, Any]], None]
Runner = Callable[..., PipelineResult]

SIGNATURE_HEADER = "X-Fort-Signature"


class HookError(Exception):
    """The game server could not be told about a result."""


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def make_hook_sender(server_url: str, secret: str, timeout_s: float = 10.0, attempts: int = 3) -> HookSender:
    """A function that posts one signed report to the game server."""
    url = server_url.rstrip("/") + "/hooks/pipeline"

    def send(payload: dict[str, Any]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", SIGNATURE_HEADER: sign(body, secret)})
        last: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:
                    if 200 <= response.status < 300:
                        return
                    last = HookError(f"game server answered {response.status}")
            except (urllib.error.URLError, OSError) as exc:
                last = exc
            time.sleep(0.5 * (attempt + 1))
        raise HookError(f"could not reach {url}: {last}")

    return send


def _report(scan_id: str, status: str, stage: str, fraction: float, map_json: Optional[dict[str, Any]] = None,
            files: Optional[dict[str, Optional[str]]] = None, error: Optional[str] = None) -> dict[str, Any]:
    return {"scan_id": scan_id, "status": status, "stage": stage, "fraction": round(float(fraction), 3),
            "map": map_json, "files": files, "error": error}


def _quietly(send_hook: HookSender, payload: dict[str, Any]) -> None:
    """Progress reports are a courtesy: losing one must not stop the work."""
    try:
        send_hook(payload)
    except HookError as exc:
        print(f"progress report not delivered: {exc}")


def scan_prefix(ref: dict[str, str]) -> str:
    return f"scans/{ref['user_id']}/{ref['scan_id']}"


def map_prefix(ref: dict[str, str]) -> str:
    return f"maps/{ref['user_id']}/{ref['map_id']}"


def process_scan(scan_ref: dict[str, str], storage: Storage, send_hook: HookSender, work_root: Path,
                 runner: Runner = run_pipeline) -> dict[str, Any]:
    """Download a scan, build its map, upload the results and report.
    Returns the last report sent. Never raises for a scan that cannot be
    processed: that is reported as status "failed"."""
    scan_id = scan_ref["scan_id"]
    job_dir = Path(work_root) / scan_id
    try:
        _quietly(send_hook, _report(scan_id, "processing", "download", 0.0))
        scan_dir = job_dir / "scan"
        shutil.rmtree(scan_dir, ignore_errors=True)
        prefix = scan_prefix(scan_ref)
        paths = storage.list(prefix)
        if not paths:
            raise FileNotFoundError(f"nothing in storage under {prefix}/")
        for path in paths:
            storage.download(path, scan_dir / path[len(prefix) + 1:])

        def progress(stage: str, fraction: float) -> None:
            if stage != "done":
                _quietly(send_hook, _report(scan_id, "processing", stage, 0.05 + 0.85 * fraction))

        out_dir = job_dir / "out"
        result = runner(scan_dir, out_dir, map_id=scan_ref["map_id"], work_dir=job_dir / "work", progress=progress)

        _quietly(send_hook, _report(scan_id, "processing", "upload", 0.92))
        base = map_prefix(scan_ref)
        files: dict[str, Optional[str]] = {"map": f"{base}/map.json", "loc": f"{base}/{LOC_DB_NAME}",
                                           "preview": f"{base}/preview.png", "splat": None}
        storage.upload(out_dir / LOC_DB_NAME, files["loc"], "application/octet-stream")
        storage.upload(out_dir / "preview.png", files["preview"], "image/png")
        storage.upload(out_dir / "map.json", files["map"], "application/json")
        final = _report(scan_id, "playable", "playable", 1.0, map_json=result.map, files=files)
    except Exception as exc:                                  # whatever went wrong, the server must hear of it
        traceback.print_exc()
        final = _report(scan_id, "failed", "failed", 0.0, error=f"{type(exc).__name__}: {exc}")
    send_hook(final)
    return final


def process_splat(scan_ref: dict[str, str], storage: Storage, send_hook: HookSender, work_root: Path,
                  trainer: Callable[..., Path] = train_splat) -> dict[str, Any]:
    """Train the splat for a scan whose map is already playable, upload it
    and report "complete". Uses the work files `process_scan` left behind."""
    scan_id = scan_ref["scan_id"]
    job_dir = Path(work_root) / scan_id
    base = map_prefix(scan_ref)
    files: dict[str, Optional[str]] = {"map": f"{base}/map.json", "loc": f"{base}/{LOC_DB_NAME}",
                                       "preview": f"{base}/preview.png", "splat": None}
    error: Optional[str] = None
    try:
        work = job_dir / "work"
        lev = Levelled.load(work / "levelled.npz")
        sfm = SfmResult.load(work / "sfm.npz")
        inputs = prepare_splat_inputs(lev, sfm, sorted((work / "images").glob("*.jpg")))
        ply = trainer(inputs, job_dir / "out" / "splat.ply")
        storage.upload(ply, f"{base}/splat.ply", "application/octet-stream")
        files["splat"] = f"{base}/splat.ply"
    except Exception as exc:                                  # the map stays playable without its splat
        traceback.print_exc()
        error = f"splat not made: {type(exc).__name__}: {exc}"
    final = _report(scan_id, "complete", "complete", 1.0, files=files, error=error)
    send_hook(final)
    return final


def make_map_fetcher(storage: Storage) -> Callable[[str, Path], bool]:
    """For the localisation service: bring a map's files from storage into
    a local folder the first time the map is asked for. A request names
    only the map, so the owner's folder is found by looking in each."""

    def fetch(map_id: str, dest: Path) -> bool:
        for user in storage.list_dirs("maps"):
            base = f"maps/{user}/{map_id}"
            if storage.exists(f"{base}/map.json") and storage.exists(f"{base}/{LOC_DB_NAME}"):
                storage.download(f"{base}/{LOC_DB_NAME}", dest / LOC_DB_NAME)
                storage.download(f"{base}/map.json", dest / "map.json")
                return True
        return False

    return fetch
