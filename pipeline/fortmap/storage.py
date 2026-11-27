"""Where scans come from and maps go to.

Two implementations of one small interface:

* `LocalStorage(root)`: files under a folder. Used for development and in
  the tests.
* `SupabaseStorage(url, key, bucket)`: a Supabase Storage bucket, through
  the official `supabase` package. This one has only been exercised against
  a stand-in client in the tests, never against a real project.

Paths are always forward-slash strings relative to the bucket, for example
`scans/{user_id}/{scan_id}/clip-000.mp4`.
"""
from __future__ import annotations

import mimetypes
import shutil
from pathlib import Path
from typing import Any, Optional, Protocol


class Storage(Protocol):
    def list(self, prefix: str) -> list[str]:
        """Every file under `prefix`, however deep, as full paths."""
        ...

    def list_dirs(self, prefix: str) -> list[str]:
        """Names of the folders directly under `prefix`."""
        ...

    def exists(self, path: str) -> bool: ...

    def download(self, path: str, dest: Path) -> None: ...

    def upload(self, src: Path, path: str, content_type: Optional[str] = None) -> None: ...


def _clean(path: str) -> str:
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError(f"storage path may not climb out of the bucket: {path!r}")
    return "/".join(parts)


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, path: str) -> Path:
        return self.root / _clean(path)

    def list(self, prefix: str) -> list[str]:
        base = self._path(prefix)
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())

    def list_dirs(self, prefix: str) -> list[str]:
        base = self._path(prefix)
        return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []

    def exists(self, path: str) -> bool:
        return self._path(path).is_file()

    def download(self, path: str, dest: Path) -> None:
        src = self._path(path)
        if not src.is_file():
            raise FileNotFoundError(path)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)

    def upload(self, src: Path, path: str, content_type: Optional[str] = None) -> None:
        dest = self._path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)


class SupabaseStorage:
    PAGE = 1000

    def __init__(self, url: str, key: str, bucket: str, client: Optional[Any] = None) -> None:
        if client is None:
            from supabase import create_client      # imported here so local runs need no network client
            client = create_client(url, key)
        self.bucket = client.storage.from_(bucket)

    def _entries(self, prefix: str) -> list[dict[str, Any]]:
        folder = _clean(prefix)
        out: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self.bucket.list(folder, {"limit": self.PAGE, "offset": offset})
            out.extend(page)
            if len(page) < self.PAGE:
                return out
            offset += self.PAGE

    def list(self, prefix: str) -> list[str]:
        folder = _clean(prefix)
        files: list[str] = []
        for entry in self._entries(folder):
            path = f"{folder}/{entry['name']}" if folder else entry["name"]
            if entry.get("id") is None:               # a folder: Supabase lists one level at a time
                files.extend(self.list(path))
            else:
                files.append(path)
        return sorted(files)

    def list_dirs(self, prefix: str) -> list[str]:
        return sorted(e["name"] for e in self._entries(prefix) if e.get("id") is None)

    def exists(self, path: str) -> bool:
        return bool(self.bucket.exists(_clean(path)))

    def download(self, path: str, dest: Path) -> None:
        data = self.bucket.download(_clean(path))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(data)

    def upload(self, src: Path, path: str, content_type: Optional[str] = None) -> None:
        kind = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.bucket.upload(_clean(path), Path(src).read_bytes(), {"content-type": kind, "upsert": "true"})
