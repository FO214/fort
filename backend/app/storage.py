"""Where files live: the clips of a scan on their way in, and the pipeline's
output (map, positioning database, preview, splat) on its way out.

Phones never send big files through the game server's own code paths in
production. They ask for a short-lived upload link and send the file straight
to storage. Two backends:

* local: a folder on this machine, with links back to this server's /files
  routes. For development and tests, where the pipeline runs on the same disk.
* supabase: a private bucket in the Supabase project. Links are Supabase's own
  signed URLs.

Paths are the same in both: `scans/{user}/{scan}/...` and `maps/{user}/{map}/...`.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import shutil
import time
from pathlib import Path
from typing import Any, Optional, Protocol

UPLOAD_LINK_S = 2 * 3600
DOWNLOAD_LINK_S = 6 * 3600
MAX_UPLOAD_BYTES = 80 * 1024 * 1024         # one clip; 45 s of phone video is well under this
# A capture imported from a scanning app is one archive holding every picture: far bigger than a clip.
MAX_CAPTURE_BYTES = 2 * 1024 * 1024 * 1024


class StorageError(Exception):
    pass


class Storage(Protocol):
    kind: str

    async def upload_link(self, path: str, content_type: str) -> dict[str, Any]: ...
    async def download_link(self, path: str) -> str: ...
    async def exists(self, path: str) -> bool: ...
    async def write(self, path: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...
    async def read(self, path: str) -> bytes: ...
    async def remove_tree(self, prefix: str) -> None: ...


def _safe(path: str) -> str:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise StorageError("bad path")
    return "/".join(parts)


class LocalStorage:
    kind = "local"

    def __init__(self, root: str, public_url: str, secret: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.public_url = public_url.rstrip("/")
        self._secret = secret.encode()

    # ---- links: a signed note saying "this path, this operation, until then"
    def _token(self, op: str, path: str, ttl_s: int) -> str:
        body = base64.urlsafe_b64encode(json.dumps({"op": op, "p": _safe(path), "x": int(time.time()) + ttl_s}).encode()).decode().rstrip("=")
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:40]
        return f"{body}.{sig}"

    def open_token(self, token: str, op: str) -> str:
        """The path a link was issued for, or StorageError if it is forged, expired or for something else."""
        body, _, sig = token.partition(".")
        good = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:40]
        if not sig or not hmac.compare_digest(sig, good):
            raise StorageError("bad link")
        try:
            note = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except Exception as e:
            raise StorageError("bad link") from e
        if note.get("op") != op or int(note.get("x", 0)) < time.time():
            raise StorageError("link expired")
        return _safe(str(note.get("p", "")))

    async def upload_link(self, path: str, content_type: str) -> dict[str, Any]:
        return {"via": "put", "url": f"{self.public_url}/files/{self._token('put', path, UPLOAD_LINK_S)}",
                "headers": {"content-type": content_type}}

    async def download_link(self, path: str) -> str:
        return f"{self.public_url}/files/{self._token('get', path, DOWNLOAD_LINK_S)}"

    def file(self, path: str) -> Path:
        return self.root / _safe(path)

    async def exists(self, path: str) -> bool:
        return self.file(path).is_file()

    async def write(self, path: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        f = self.file(path)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(f)

    async def read(self, path: str) -> bytes:
        f = self.file(path)
        if not f.is_file():
            raise StorageError("no such file")
        return f.read_bytes()

    async def remove_tree(self, prefix: str) -> None:
        shutil.rmtree(self.root / _safe(prefix), ignore_errors=True)


class SupabaseStorage:
    """A private bucket in the Supabase project, through Supabase's own client.

    Not exercised by the tests: it needs a real project. It is kept thin for
    that reason: every method is one call to the official library.
    """
    kind = "supabase"

    def __init__(self, url: str, service_key: str, bucket: str) -> None:
        from supabase import create_client                # only needed in production
        self.bucket_name = bucket
        self._bucket = create_client(url, service_key).storage.from_(bucket)

    async def upload_link(self, path: str, content_type: str) -> dict[str, Any]:
        signed = await asyncio.to_thread(self._bucket.create_signed_upload_url, _safe(path))
        # The app hands these to supabase-js: storage.from(bucket).uploadToSignedUrl(path, token, file).
        return {"via": "supabase", "bucket": self.bucket_name, "path": signed["path"], "token": signed["token"],
                "url": signed["signed_url"], "headers": {"content-type": content_type}}

    async def download_link(self, path: str) -> str:
        signed = await asyncio.to_thread(self._bucket.create_signed_url, _safe(path), DOWNLOAD_LINK_S)
        return str(signed.get("signedURL") or signed.get("signedUrl"))

    async def exists(self, path: str) -> bool:
        return bool(await asyncio.to_thread(self._bucket.exists, _safe(path)))

    async def write(self, path: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        await asyncio.to_thread(self._bucket.upload, _safe(path), data, {"content-type": content_type, "upsert": "true"})

    async def read(self, path: str) -> bytes:
        return await asyncio.to_thread(self._bucket.download, _safe(path))

    async def remove_tree(self, prefix: str) -> None:
        folder = _safe(prefix)
        listed: Optional[list[dict[str, Any]]] = await asyncio.to_thread(self._bucket.list, folder)
        names = [f"{folder}/{f['name']}" for f in (listed or []) if f.get("name")]
        if names:
            await asyncio.to_thread(self._bucket.remove, names)
