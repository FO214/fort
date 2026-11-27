"""One scan through storage and back, reporting to a pretend game server.

Storage is a folder (`LocalStorage`). The game server is a real HTTP server
on a local port that records every report and checks its signature, so the
signing and the wire format are exercised as well as the control flow.

The pipeline run inside the job is the real one. To keep the test quick it
is pointed at the work folder the session's house build already filled, so
the slow reconstruction is reused (the job's downloaded frames are the same
bytes, which is what the cache checks).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

import pytest

from fortmap import job
from fortmap.run import run_pipeline
from fortmap.server_rules import MapData
from fortmap.splat import SplatUnavailable
from fortmap.storage import LocalStorage
from tools import evaluate as ev

from .conftest import Built

SECRET = "test-hook-secret"
REF = {"user_id": "u_1", "scan_id": "s_42", "map_id": "m_abc123", "bucket": "fortirl"}


class FakeGameServer:
    """Records hook calls. `fail_first` makes it answer 500 that many times."""

    def __init__(self, fail_first: int = 0) -> None:
        self.reports: list[dict[str, Any]] = []
        self.bad_signatures = 0
        self.failures_left = fail_first
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if outer.failures_left > 0:
                    outer.failures_left -= 1
                    self.send_response(500)
                    self.end_headers()
                    return
                expected = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
                if self.path != "/hooks/pipeline" or self.headers.get("X-Fort-Signature") != expected:
                    outer.bad_signatures += 1
                    self.send_response(401)
                else:
                    outer.reports.append(json.loads(body))
                    self.send_response(200)
                self.end_headers()

            def log_message(self, *args: Any) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def server() -> Iterator[FakeGameServer]:
    s = FakeGameServer()
    yield s
    s.close()


def upload_scan(storage: LocalStorage, scan_dir: Path) -> None:
    for path in scan_dir.rglob("*"):
        if path.is_file():
            storage.upload(path, f"scans/{REF['user_id']}/{REF['scan_id']}/{path.relative_to(scan_dir).as_posix()}")


def test_scan_to_playable_map(tmp_path: Path, server: FakeGameServer, house: Built) -> None:
    storage = LocalStorage(tmp_path / "bucket")
    upload_scan(storage, ev.DATA / "house" / "scan")

    def runner(scan_dir: Path, out_dir: Path, map_id: str, work_dir: Path, progress: Any) -> Any:
        return run_pipeline(scan_dir, out_dir, map_id=map_id, work_dir=house.result.work_dir, progress=progress, reuse=True)

    final = job.process_scan(REF, storage, job.make_hook_sender(server.url, SECRET), tmp_path / "work", runner=runner)

    assert final["status"] == "playable" and final["error"] is None
    base = "maps/u_1/m_abc123"
    assert final["files"] == {"map": f"{base}/map.json", "loc": f"{base}/loc.npz", "preview": f"{base}/preview.png", "splat": None}
    assert sorted(storage.list(base)) == [f"{base}/loc.npz", f"{base}/map.json", f"{base}/preview.png"]

    # What reached the game server: signed, in order, and ending in the map.
    assert server.bad_signatures == 0
    statuses = [r["status"] for r in server.reports]
    assert statuses[0] == "processing" and statuses[-1] == "playable" and set(statuses[:-1]) == {"processing"}
    stages = [r["stage"] for r in server.reports]
    assert stages[0] == "download" and "sfm" in stages and "validate" in stages and stages[-2] == "upload"
    fractions = [r["fraction"] for r in server.reports]
    assert fractions == sorted(fractions) and fractions[0] == 0.0 and fractions[-1] == 1.0
    for r in server.reports:
        assert set(r) == {"scan_id", "status", "stage", "fraction", "map", "files", "error"}
        assert r["scan_id"] == "s_42"
    assert all(r["map"] is None and r["files"] is None for r in server.reports[:-1])
    last = server.reports[-1]
    assert last["map"]["id"] == "m_abc123" and last["files"] == final["files"]

    # The uploaded map is the one reported, and the server's loader takes it.
    storage.download(f"{base}/map.json", tmp_path / "check.json")
    uploaded = json.loads((tmp_path / "check.json").read_text())
    assert uploaded == last["map"]
    assert MapData.from_dict(uploaded).nav is not None


def test_bad_scan_is_reported_as_failed(tmp_path: Path, server: FakeGameServer) -> None:
    storage = LocalStorage(tmp_path / "bucket")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "scan.json").write_text(json.dumps({"version": 1, "name": "Empty", "phone_height_m": 1.35, "clips": []}))
    upload_scan(storage, broken)
    final = job.process_scan(REF, storage, job.make_hook_sender(server.url, SECRET), tmp_path / "work")
    assert final["status"] == "failed" and final["map"] is None and final["files"] is None
    assert "ScanError" in final["error"] and "frames.json" in final["error"]
    assert server.reports[-1] == final and server.bad_signatures == 0
    assert storage.list("maps") == []


def test_missing_scan_is_reported_as_failed(tmp_path: Path, server: FakeGameServer) -> None:
    final = job.process_scan(REF, LocalStorage(tmp_path / "bucket"), job.make_hook_sender(server.url, SECRET), tmp_path / "work")
    assert final["status"] == "failed" and "nothing in storage" in final["error"]
    assert [r["status"] for r in server.reports] == ["processing", "failed"]


def test_failure_inside_the_pipeline_is_reported(tmp_path: Path, server: FakeGameServer) -> None:
    storage = LocalStorage(tmp_path / "bucket")
    scan = tmp_path / "scan"
    scan.mkdir()
    (scan / "scan.json").write_text("{}")
    upload_scan(storage, scan)

    def runner(*args: Any, **kwargs: Any) -> Any:
        kwargs["progress"]("sfm", 0.3)
        raise RuntimeError("the reconstruction came apart")

    final = job.process_scan(REF, storage, job.make_hook_sender(server.url, SECRET), tmp_path / "work", runner=runner)
    assert final["status"] == "failed" and final["error"] == "RuntimeError: the reconstruction came apart"
    assert [(r["status"], r["stage"]) for r in server.reports] == [("processing", "download"), ("processing", "sfm"), ("failed", "failed")]


def test_wrong_secret_is_rejected_by_the_server(tmp_path: Path, server: FakeGameServer) -> None:
    send = job.make_hook_sender(server.url, "not-the-secret", attempts=1)
    with pytest.raises(job.HookError):
        send({"scan_id": "s", "status": "processing"})
    assert server.bad_signatures == 1 and server.reports == []


def test_hook_is_retried() -> None:
    flaky = FakeGameServer(fail_first=2)
    try:
        job.make_hook_sender(flaky.url, SECRET)({"scan_id": "s", "status": "processing"})
        assert len(flaky.reports) == 1
    finally:
        flaky.close()


def test_lost_progress_reports_do_not_stop_the_job(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []

    def send(payload: dict[str, Any]) -> None:
        if payload["status"] == "processing":
            raise job.HookError("server is down")
        sent.append(payload)

    final = job.process_scan(REF, LocalStorage(tmp_path / "bucket"), send, tmp_path / "work")
    assert final["status"] == "failed" and sent == [final]


def test_splat_stage_completes_with_or_without_a_gpu(tmp_path: Path, server: FakeGameServer, house: Built) -> None:
    storage = LocalStorage(tmp_path / "bucket")
    work = tmp_path / "work" / REF["scan_id"] / "work"
    work.mkdir(parents=True)
    for name in ("levelled.npz", "sfm.npz"):
        shutil.copyfile(house.result.work_dir / name, work / name)
    (work / "images").symlink_to(house.result.work_dir / "images", target_is_directory=True)
    send = job.make_hook_sender(server.url, SECRET)

    # No GPU here: the real trainer refuses, and the scan still completes.
    final = job.process_splat(REF, storage, send, tmp_path / "work")
    assert final["status"] == "complete" and final["files"]["splat"] is None
    assert SplatUnavailable.__name__ in final["error"]

    # With a trainer that works (a stand-in), the splat is uploaded.
    def trainer(inputs: Any, out_path: Path) -> Path:
        assert len(inputs.image_paths) == house.path["registered"]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"ply\n")
        return out_path

    final = job.process_splat(REF, storage, send, tmp_path / "work", trainer=trainer)
    assert final["status"] == "complete" and final["error"] is None
    assert final["files"]["splat"] == "maps/u_1/m_abc123/splat.ply" and storage.exists(final["files"]["splat"])
    assert [r["status"] for r in server.reports] == ["complete", "complete"] and server.bad_signatures == 0


def test_map_fetcher_finds_a_map_by_id(tmp_path: Path, house: Built) -> None:
    storage = LocalStorage(tmp_path / "bucket")
    for name in ("map.json", "loc.npz"):
        storage.upload(house.out_dir / name, f"maps/u_7/m_xyz/{name}")
    storage.upload(house.out_dir / "map.json", "maps/u_8/m_other/map.json")      # incomplete: no loc.npz
    fetch = job.make_map_fetcher(storage)
    assert fetch("m_xyz", tmp_path / "cache" / "m_xyz") is True
    assert (tmp_path / "cache" / "m_xyz" / "loc.npz").stat().st_size == (house.out_dir / "loc.npz").stat().st_size
    assert fetch("m_other", tmp_path / "cache" / "m_other") is False
    assert fetch("m_nope", tmp_path / "cache" / "m_nope") is False
