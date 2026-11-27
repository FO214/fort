"""The storage seam. `LocalStorage` is tested for real. `SupabaseStorage` is
tested only against a stand-in for the Supabase client (it records calls and
serves a tiny in-memory bucket): that checks our side of the conversation,
not Supabase's."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from fortmap.storage import LocalStorage, SupabaseStorage


def test_local_storage_round_trip(tmp_path: Path) -> None:
    s = LocalStorage(tmp_path / "bucket")
    src = tmp_path / "a.bin"
    src.write_bytes(b"\x00\x01fort")
    s.upload(src, "scans/u/s/clip-000.mp4")
    s.upload(src, "scans/u/s/frames/000000.jpg")
    s.upload(src, "maps/u/m/map.json")
    assert s.list("scans/u/s") == ["scans/u/s/clip-000.mp4", "scans/u/s/frames/000000.jpg"]
    assert s.list("scans/u/s/") == s.list("scans/u/s")
    assert s.list("nothing/here") == []
    assert s.list_dirs("scans/u") == ["s"] and s.list_dirs("") == ["maps", "scans"]
    assert s.exists("maps/u/m/map.json") and not s.exists("maps/u/m") and not s.exists("maps/u/m/loc.npz")
    s.download("maps/u/m/map.json", tmp_path / "out" / "deep" / "map.json")
    assert (tmp_path / "out" / "deep" / "map.json").read_bytes() == b"\x00\x01fort"
    with pytest.raises(FileNotFoundError):
        s.download("maps/u/m/loc.npz", tmp_path / "x")


def test_local_storage_cannot_leave_its_root(tmp_path: Path) -> None:
    s = LocalStorage(tmp_path / "bucket")
    (tmp_path / "secret.txt").write_text("keep out")
    with pytest.raises(ValueError):
        s.download("../secret.txt", tmp_path / "stolen.txt")
    with pytest.raises(ValueError):
        s.upload(tmp_path / "secret.txt", "maps/../../escaped.txt")
    with pytest.raises(ValueError):
        s.list("scans/../..")


class FakeBucket:
    """Mimics the parts of supabase's bucket object we call. Like the real
    one, `list` shows one folder level, and folders have no id."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.uploads: list[tuple[str, dict[str, str]]] = []

    def list(self, path: str, options: dict[str, Any]) -> list[dict[str, Any]]:
        prefix = path + "/" if path else ""
        names: dict[str, bool] = {}
        for key in self.files:
            if key.startswith(prefix):
                head, _, rest = key[len(prefix):].partition("/")
                names[head] = names.get(head, False) or bool(rest)
        entries = [{"name": n, "id": None if is_dir else f"id-{n}"} for n, is_dir in sorted(names.items())]
        return entries[options["offset"]:options["offset"] + options["limit"]]

    def exists(self, path: str) -> bool:
        return path in self.files

    def download(self, path: str) -> bytes:
        return self.files[path]

    def upload(self, path: str, file: bytes, file_options: dict[str, str]) -> None:
        self.files[path] = file
        self.uploads.append((path, file_options))


class FakeClient:
    def __init__(self) -> None:
        self.bucket = FakeBucket()
        self.asked_for: list[str] = []
        self.storage = self

    def from_(self, name: str) -> FakeBucket:
        self.asked_for.append(name)
        return self.bucket


def test_supabase_storage_against_a_stand_in(tmp_path: Path) -> None:
    client = FakeClient()
    s = SupabaseStorage("https://example.supabase.co", "service-key", "fortirl", client=client)
    assert client.asked_for == ["fortirl"]
    src = tmp_path / "map.json"
    src.write_text("{}")
    s.upload(src, "maps/u/m/map.json")
    s.upload(src, "maps/u/m/loc.npz", "application/octet-stream")
    s.upload(src, "scans/u/s/frames/000000.jpg")
    assert client.bucket.uploads[0] == ("maps/u/m/map.json", {"content-type": "application/json", "upsert": "true"})
    assert client.bucket.uploads[1][1]["content-type"] == "application/octet-stream"
    assert client.bucket.uploads[2][1]["content-type"] == "image/jpeg"
    assert s.list("maps") == ["maps/u/m/loc.npz", "maps/u/m/map.json"]          # walks down through folders
    assert s.list("scans/u/s") == ["scans/u/s/frames/000000.jpg"]
    assert s.list_dirs("maps") == ["u"] and s.list_dirs("maps/u/m") == []
    assert s.exists("maps/u/m/map.json") and not s.exists("maps/u/m/preview.png")
    s.download("maps/u/m/map.json", tmp_path / "got" / "map.json")
    assert (tmp_path / "got" / "map.json").read_text() == "{}"


def test_supabase_listing_pages_through_large_folders(tmp_path: Path) -> None:
    client = FakeClient()
    s = SupabaseStorage("u", "k", "b", client=client)
    s.PAGE = 10
    for i in range(25):
        client.bucket.files[f"scans/u/s/frames/{i:06d}.jpg"] = b"x"
    assert len(s.list("scans/u/s")) == 25
