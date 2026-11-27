"""Starting the mapping pipeline for an uploaded scan, and trusting what it
reports back.

The pipeline is a separate program (the `pipeline/` folder). In production it
runs on Modal; in development it can run as a process on this machine against
the same local storage folder. Either way this server only says "go" with a
reference to the scan, and later receives signed progress reports on
`POST /hooks/pipeline`.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import shlex
import subprocess
from typing import Any, Optional, Protocol

log = logging.getLogger("loonie.pipeline")

SIGNATURE_HEADER = "X-Fort-Signature"


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def signed_by(secret: str, body: bytes, signature: Optional[str]) -> bool:
    return bool(signature) and hmac.compare_digest(sign(secret, body), str(signature).strip().lower())


class Pipeline(Protocol):
    async def start(self, ref: dict[str, str]) -> None: ...


class NoPipeline:
    """Nothing is configured: a scan stays queued. Useful only for tests."""

    async def start(self, ref: dict[str, str]) -> None:
        log.warning("no pipeline configured; scan %s stays queued", ref.get("scan_id"))


class LocalPipeline:
    """Runs a command on this machine with the scan reference as JSON on its
    last argument. The command is the pipeline's own local worker
    (`pipeline/worker.py`), which is told where the storage folder and this
    server are through its environment."""

    def __init__(self, command: str, env: Optional[dict[str, str]] = None) -> None:
        self.command = shlex.split(command)
        self.env = dict(env or {})
        self.running: list[subprocess.Popen[bytes]] = []

    async def start(self, ref: dict[str, str]) -> None:
        self.running = [p for p in self.running if p.poll() is None]
        self.running.append(subprocess.Popen([*self.command, json.dumps(ref)], env={**os.environ, **self.env}))


class ModalPipeline:
    """Calls the deployed Modal function. Needs the `modal` package and a
    Modal token in this server's environment (MODAL_TOKEN_ID, MODAL_TOKEN_SECRET).
    Not exercised by the tests: it needs a Modal account."""

    def __init__(self, app_name: str = "fortirl-maps", function: str = "process_scan") -> None:
        self.app_name, self.function = app_name, function

    async def start(self, ref: dict[str, str]) -> None:
        import modal                                      # only needed in production
        fn = modal.Function.from_name(self.app_name, self.function)
        await asyncio.to_thread(fn.spawn, ref)


def make_pipeline(kind: str, local_cmd: Optional[str], local_env: Optional[dict[str, str]] = None) -> Pipeline:
    if kind == "modal":
        return ModalPipeline()
    if kind == "local":
        if not local_cmd:
            raise ValueError("PIPELINE=local needs LOCAL_PIPELINE_CMD")
        return LocalPipeline(local_cmd, local_env)
    return NoPipeline()


def parse_report(body: bytes) -> dict[str, Any]:
    """A progress report from the pipeline, checked for shape."""
    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get("scan_id"), str):
        raise ValueError("no scan_id")
    if data.get("status") not in ("processing", "playable", "complete", "failed"):
        raise ValueError("bad status")
    return data
