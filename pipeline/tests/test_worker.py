"""The local worker: what the game server runs to build a map on its own
machine. The whole journey through it (a real scan, a real server) is the
system test in the app's end-to-end suite; here are its edges."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from fortmap import worker
from fortmap.storage import LocalStorage

from .test_job import REF, SECRET, FakeGameServer, upload_scan

PIPELINE = Path(__file__).resolve().parents[1]


@pytest.fixture()
def server():
    s = FakeGameServer()
    yield s
    s.close()


def env_for(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, server: FakeGameServer) -> None:
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "bucket"))
    monkeypatch.setenv("PIPELINE_HOOK_SECRET", SECRET)
    monkeypatch.setenv("PIPELINE_SERVER_URL", server.url)
    monkeypatch.setenv("PIPELINE_WORK_DIR", str(tmp_path / "work"))


def test_a_scan_that_cannot_be_built_is_reported_and_the_worker_says_so(tmp_path: Path, server: FakeGameServer, monkeypatch) -> None:
    env_for(monkeypatch, tmp_path, server)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "scan.json").write_text(json.dumps({"version": 1, "name": "Empty", "phone_height_m": 1.35, "clips": []}))
    upload_scan(LocalStorage(tmp_path / "bucket"), broken)
    assert worker.main([json.dumps(REF)]) == 1
    statuses = [r["status"] for r in server.reports]
    assert statuses[-1] == "failed" and set(statuses[:-1]) == {"processing"} and server.bad_signatures == 0
    assert server.reports[-1]["scan_id"] == REF["scan_id"] and "ScanError" in server.reports[-1]["error"]


def test_it_refuses_to_start_without_a_scan_or_its_settings(tmp_path: Path, server: FakeGameServer, monkeypatch, capsys) -> None:
    env_for(monkeypatch, tmp_path, server)
    assert worker.main([]) == 2
    assert worker.main(["not json"]) == 2
    assert worker.main([json.dumps({"scan_id": "s_1"})]) == 2                 # no user or map
    monkeypatch.delenv("PIPELINE_HOOK_SECRET")
    assert worker.main([json.dumps(REF)]) == 2
    assert "PIPELINE_HOOK_SECRET" in capsys.readouterr().err
    assert server.reports == []


def test_the_launcher_runs_from_any_folder(tmp_path: Path, server: FakeGameServer) -> None:
    """`pipeline/worker.py` is what LOCAL_PIPELINE_CMD points at; the game
    server runs it from its own folder, not from here."""
    env = {"PATH": "/usr/bin:/bin", "STORAGE_ROOT": str(tmp_path / "bucket"), "PIPELINE_HOOK_SECRET": SECRET,
           "PIPELINE_SERVER_URL": server.url, "PIPELINE_WORK_DIR": str(tmp_path / "work")}
    done = subprocess.run([sys.executable, str(PIPELINE / "worker.py"), json.dumps(REF)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 1, done.stderr                                  # nothing was uploaded for this scan
    assert [r["status"] for r in server.reports] == ["processing", "failed"]
    assert "nothing in storage" in server.reports[-1]["error"]
