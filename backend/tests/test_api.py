"""Signing in, uploading a scan, the pipeline reporting back, and what a
player can then do with the map. Real HTTP against the app, local storage on
a temporary folder, and a stand-in for the pipeline that records what it was
asked to do."""
import json
from dataclasses import replace
from urllib.parse import urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main
from app.api import Context, build_router
from app.config import Config
from app.pipeline import SIGNATURE_HEADER, sign

from .scanmap import scan_map

SECRET = "hook-secret-for-tests"


class RecordingPipeline:
    def __init__(self):
        self.started = []
        self.fail = False

    async def start(self, ref):
        if self.fail:
            raise RuntimeError("no workers")
        self.started.append(ref)


@pytest.fixture
def api(tmp_path, monkeypatch):
    cfg = replace(Config.from_env(), auth_mode="dev", storage="local", storage_root=str(tmp_path / "storage"),
                  public_url="http://testserver", pipeline="none", pipeline_hook_secret=SECRET, database_url=None)
    ctx = Context.from_config(cfg)
    ctx.pipeline = RecordingPipeline()
    monkeypatch.setattr(main, "ctx", ctx)
    with TestClient(main.app) as client:
        client.ctx = ctx
        yield client


def sign_in(api, name="Ada"):
    r = api.post("/auth/dev", json={"name": name})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]["id"]


def path_of(url):
    return urlparse(url).path


def report(api, **body):
    raw = json.dumps(body).encode()
    return api.post("/hooks/pipeline", content=raw, headers={SIGNATURE_HEADER: sign(SECRET, raw), "content-type": "application/json"})


def upload_all(api, uploads):
    for u in uploads:
        body = b"\x00\x00\x00\x18ftypmp42" + b"v" * 2000 if u["file"].endswith(".mp4") else json.dumps({"fov_h_deg": 68, "samples": []}).encode()
        assert u["via"] == "put"
        assert api.put(path_of(u["url"]), content=body, headers=u["headers"]).status_code == 200


def new_scan(api, who, clips=2, name="Flat"):
    r = api.post("/scans", headers=who, json={"name": name, "phone_height_m": 1.4, "device": {"model": "iPhone 15", "lidar": False},
                                              "clips": [{"duration_s": 40.0}] * clips})
    assert r.status_code == 200, r.text
    return r.json()


def test_signing_in_and_the_profile(api):
    assert api.get("/auth/config").json() == {"mode": "dev", "supabase_url": None, "supabase_anon_key": None, "storage": "local"}
    who, uid = sign_in(api, "Ada")
    assert api.get("/me", headers=who).json() == {"id": uid, "name": "Ada", "email": None}
    assert api.patch("/me", headers=who, json={"name": "Ada L"}).json()["name"] == "Ada L"
    assert api.get("/me", headers=who).json()["name"] == "Ada L"
    # No token, or a broken one: told to sign in, in words.
    assert api.get("/me").status_code == 401 and api.get("/me").json()["detail"] == "Sign in first"
    assert api.get("/maps/mine", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert api.get("/maps/mine", headers=who).json() == {"maps": [], "scans": []}


def test_a_scan_is_uploaded_in_clips_then_handed_to_the_pipeline(api):
    who, uid = sign_in(api)
    made = new_scan(api, who, clips=2)
    scan = made["scan"]
    assert scan["status"] == "uploading" and scan["id"].startswith("s_") and scan["map_id"].startswith("m_")
    assert [u["file"] for u in made["uploads"]] == ["clip-000.mp4", "clip-000.json", "clip-001.mp4", "clip-001.json"]

    # Saying "done" before the files are up is refused, and says what is missing.
    early = api.post(f"/scans/{scan['id']}/done", headers=who)
    assert early.status_code == 409 and "4 file(s)" in early.json()["detail"]
    assert api.ctx.pipeline.started == []

    # A link cannot be forged or reused for another path.
    link = path_of(made["uploads"][0]["url"])
    assert api.put(link[:-6] + "abcdef", content=b"x").status_code == 403
    assert api.get(link).status_code == 403                                # an upload link does not download

    upload_all(api, made["uploads"])
    done = api.post(f"/scans/{scan['id']}/done", headers=who).json()["scan"]
    assert done["status"] == "queued"
    assert api.ctx.pipeline.started == [{"user_id": uid, "scan_id": scan["id"], "map_id": scan["map_id"], "bucket": "local"}]

    # The clips, their logs and a scan.json are where the pipeline will look.
    folder = api.ctx.storage.root / "scans" / uid / scan["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["clip-000.json", "clip-000.mp4", "clip-001.json", "clip-001.mp4", "scan.json"]
    meta = json.loads((folder / "scan.json").read_text())
    assert meta["phone_height_m"] == 1.4 and meta["name"] == "Flat" and len(meta["clips"]) == 2 and meta["clips"][1]["log"] == "clip-001.json"
    # Saying "done" twice does not start it twice.
    assert api.post(f"/scans/{scan['id']}/done", headers=who).json()["scan"]["status"] == "queued"
    assert len(api.ctx.pipeline.started) == 1
    assert api.get("/maps/mine", headers=who).json()["scans"][0]["status"] == "queued"


def test_a_local_pipeline_is_started_with_the_scan_and_told_where_everything_is(tmp_path):
    """PIPELINE=local: the server runs a command on this machine. The command
    gets the scan as its last argument and, in its environment, the storage
    folder, the secret to sign reports with, and where to send them."""
    import sys
    import time as clock

    seen = tmp_path / "seen.json"
    script = tmp_path / "pretend_worker.py"
    script.write_text(
        "import json, os, sys\n"
        f"json.dump({{'ref': json.loads(sys.argv[-1]), 'env': {{k: os.environ.get(k) for k in "
        f"('STORAGE_ROOT', 'PIPELINE_HOOK_SECRET', 'PIPELINE_SERVER_URL')}}}}, open({str(seen)!r}, 'w'))\n")
    cfg = replace(Config.from_env(), auth_mode="dev", storage="local", storage_root=str(tmp_path / "files"), database_url=None,
                  pipeline="local", local_pipeline_cmd=f"{sys.executable} {script}", pipeline_hook_secret="a-shared-secret",
                  pipeline_server_url="http://127.0.0.1:8123")
    ctx = Context.from_config(cfg)
    app = FastAPI()
    app.include_router(build_router(lambda: ctx))
    with TestClient(app) as client:
        who, uid = sign_in(client)
        made = new_scan(client, who, clips=1)
        upload_all(client, made["uploads"])
        assert client.post(f"/scans/{made['scan']['id']}/done", headers=who).json()["scan"]["status"] == "queued"
        for _ in range(100):
            if seen.exists() and seen.stat().st_size:
                break
            clock.sleep(0.05)
        got = json.loads(seen.read_text())
    assert got["ref"] == {"user_id": uid, "scan_id": made["scan"]["id"], "map_id": made["scan"]["map_id"], "bucket": "local"}
    assert got["env"] == {"STORAGE_ROOT": str(tmp_path / "files"), "PIPELINE_HOOK_SECRET": "a-shared-secret",
                          "PIPELINE_SERVER_URL": "http://127.0.0.1:8123"}


def test_a_capture_from_a_scanning_app_is_imported_as_one_archive(api, monkeypatch):
    """The other way to make a map: a LiDAR capture exported from a scanning
    app, uploaded as one zip instead of filmed clips."""
    who, uid = sign_in(api)
    r = api.post("/scans", headers=who, json={"name": "Garage", "device": {"model": "iPhone 15 Pro", "lidar": True}, "capture": {"bytes": 5_000_000}})
    assert r.status_code == 200, r.text
    made = r.json()
    scan = made["scan"]
    assert scan["kind"] == "import" and scan["status"] == "uploading"
    [link] = made["uploads"]
    assert link["file"] == "capture.zip" and link["headers"] == {"content-type": "application/zip"}

    # Not yet uploaded: "done" is refused and names the file.
    early = api.post(f"/scans/{scan['id']}/done", headers=who)
    assert early.status_code == 409 and "capture.zip" in early.json()["detail"]

    # An archive may be far bigger than a clip is allowed to be.
    from app import api as api_module
    monkeypatch.setattr(api_module, "MAX_UPLOAD_BYTES", 1000)
    body = b"PK\x03\x04" + b"z" * 5000
    assert api.put(path_of(link["url"]), content=body, headers=link["headers"]).status_code == 200

    done = api.post(f"/scans/{scan['id']}/done", headers=who).json()["scan"]
    assert done["status"] == "queued" and done["kind"] == "import"
    assert api.ctx.pipeline.started == [{"user_id": uid, "scan_id": scan["id"], "map_id": scan["map_id"], "bucket": "local"}]
    folder = api.ctx.storage.root / "scans" / uid / scan["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["capture.zip", "scan.json"]
    assert (folder / "capture.zip").read_bytes() == body
    meta = json.loads((folder / "scan.json").read_text())
    assert meta["kind"] == "import" and meta["capture"] == {"file": "capture.zip", "bytes": 5_000_000} and meta["clips"] == []
    assert meta["name"] == "Garage" and meta["device"]["lidar"] is True
    # It is listed with the player's other scans while it is processed.
    assert api.get("/maps/mine", headers=who).json()["scans"][0]["kind"] == "import"


def test_a_scan_is_clips_or_a_capture_never_both_or_neither(api, monkeypatch):
    who, _ = sign_in(api)
    for body in ({"name": "x"}, {"name": "x", "clips": []}, {"name": "x", "clips": [{"duration_s": 3}], "capture": {"bytes": 10}},
                 {"name": "x", "capture": {"bytes": 0}}, {"name": "x", "capture": {"bytes": 3 * 1024 ** 3}}):
        assert api.post("/scans", headers=who, json=body).status_code == 422, body
    # A filmed scan says what kind it is, too.
    assert new_scan(api, who, clips=1)["scan"]["kind"] == "video"
    # And an archive over the limit is cut off mid-upload, leaving nothing behind.
    from app import api as api_module
    monkeypatch.setattr(api_module, "MAX_CAPTURE_BYTES", 2000)
    made = api.post("/scans", headers=who, json={"name": "Big", "capture": {"bytes": 1500}}).json()
    link = made["uploads"][0]
    assert api.put(path_of(link["url"]), content=b"z" * 5000, headers=link["headers"]).status_code == 413
    assert api.post(f"/scans/{made['scan']['id']}/done", headers=who).status_code == 409


def test_a_scan_is_kept_when_the_pipeline_cannot_be_started(api):
    who, _ = sign_in(api)
    made = new_scan(api, who, clips=1)
    upload_all(api, made["uploads"])
    api.ctx.pipeline.fail = True
    s = api.post(f"/scans/{made['scan']['id']}/done", headers=who).json()["scan"]
    assert s["status"] == "failed" and "no workers" in s["error"]


def test_an_upload_that_is_too_big_is_refused(api, monkeypatch):
    from app import api as api_module
    monkeypatch.setattr(api_module, "MAX_UPLOAD_BYTES", 1000)
    who, _ = sign_in(api)
    made = new_scan(api, who, clips=1)
    assert api.put(path_of(made["uploads"][0]["url"]), content=b"v" * 5000).status_code == 413
    assert api.post(f"/scans/{made['scan']['id']}/done", headers=who).status_code == 409      # nothing was kept


def test_the_pipeline_reports_progress_then_a_map_then_the_splat(api):
    who, uid = sign_in(api)
    made = new_scan(api, who, clips=1, name="Home")
    upload_all(api, made["uploads"])
    sid, mid = made["scan"]["id"], made["scan"]["map_id"]
    api.post(f"/scans/{sid}/done", headers=who)

    # Only the pipeline may report: the body must be signed with the shared secret.
    raw = json.dumps({"scan_id": sid, "status": "processing"}).encode()
    assert api.post("/hooks/pipeline", content=raw).status_code == 401
    assert api.post("/hooks/pipeline", content=raw, headers={SIGNATURE_HEADER: sign("wrong", raw)}).status_code == 401
    assert report(api, scan_id="s_missing", status="processing").status_code == 404
    assert report(api, scan_id=sid, status="dancing").status_code == 422

    assert report(api, scan_id=sid, status="processing", stage="camera path", fraction=0.35).json()["status"] == "processing"
    s = api.get(f"/scans/{sid}", headers=who).json()["scan"]
    assert (s["status"], s["stage"], s["fraction"]) == ("processing", "camera path", 0.35)

    # The floor plan is ready: the game can be played on it now.
    files = {"map": f"maps/{uid}/{mid}/map.json", "loc": f"maps/{uid}/{mid}/loc.npz", "preview": f"maps/{uid}/{mid}/preview.png", "splat": None}
    (api.ctx.storage.root / "maps" / uid / mid).mkdir(parents=True)
    (api.ctx.storage.root / "maps" / uid / mid / "preview.png").write_bytes(b"\x89PNG picture")
    assert report(api, scan_id=sid, status="playable", stage="floor plan", fraction=0.8,
                  map=scan_map(id="whatever-the-pipeline-called-it", name="x"), files=files).json()["status"] == "playable"
    mine = api.get("/maps/mine", headers=who).json()
    assert mine["scans"] == []                                             # it is a map now, not a pending scan
    [m] = mine["maps"]
    assert (m["id"], m["name"], m["status"], m["has_splat"]) == (mid, "Home", "playable", False)
    assert m["stats"]["area_m2"] == 200.0
    assert api.get(path_of(m["preview_url"])).content == b"\x89PNG picture"
    full = api.get(f"/maps/{mid}", headers=who).json()
    assert full["map"]["id"] == mid and full["map"]["name"] == "Home" and full["map"]["kind"] == "scan" and full["map"]["origin"] is None
    assert full["links"]["splat"] is None and len(full["map"]["walls"]) == 6

    # Later the splat arrives: the same map, now complete.
    assert report(api, scan_id=sid, status="complete", stage="splat", fraction=1,
                  files={**files, "splat": f"maps/{uid}/{mid}/splat.ply"}).json()["status"] == "complete"
    full = api.get(f"/maps/{mid}", headers=who).json()
    assert full["status"] == "complete" and full["has_splat"] and "/files/" in full["links"]["splat"]


def test_a_report_cannot_point_a_map_at_files_outside_its_own_folder(api):
    who, uid = sign_in(api)
    sid, mid = playable(api, who, uid)
    # Somebody else's splat, a path that climbs out, and a file of the right name in the wrong map: none is taken.
    for bad in (f"maps/someone-else/{mid}/splat.ply", f"maps/{uid}/{mid}/../../x/splat.ply", f"maps/{uid}/m_other/splat.ply"):
        assert report(api, scan_id=sid, status="complete", files={"splat": bad}).json()["status"] == "complete"
        full = api.get(f"/maps/{mid}", headers=who).json()
        assert not full["has_splat"] and not full["links"].get("splat")


def test_a_map_the_game_could_not_be_played_on_is_refused_and_the_player_is_told_why(api):
    who, _ = sign_in(api)
    made = new_scan(api, who, clips=1)
    upload_all(api, made["uploads"])
    sid = made["scan"]["id"]
    api.post(f"/scans/{sid}/done", headers=who)
    broken = scan_map()
    broken["graph"]["edges"].append(["sw", "east"])                        # straight through the dividing wall
    assert report(api, scan_id=sid, status="playable", map=broken, files={}).json()["status"] == "failed"
    s = api.get(f"/scans/{sid}", headers=who).json()["scan"]
    assert s["status"] == "failed" and "runs through a wall" in s["error"]
    assert api.get("/maps/mine", headers=who).json()["maps"] == []

    # And a pipeline that failed outright passes its own reason on.
    made = new_scan(api, who, clips=1, name="Dark room")
    upload_all(api, made["uploads"])
    api.post(f"/scans/{made['scan']['id']}/done", headers=who)
    report(api, scan_id=made["scan"]["id"], status="failed", stage="camera path", error="Too few frames could be matched. Scan more slowly, with the lights on.")
    assert "Scan more slowly" in api.get(f"/scans/{made['scan']['id']}", headers=who).json()["scan"]["error"]


def playable(api, who, uid, name="Home"):
    made = new_scan(api, who, clips=1, name=name)
    upload_all(api, made["uploads"])
    sid, mid = made["scan"]["id"], made["scan"]["map_id"]
    api.post(f"/scans/{sid}/done", headers=who)
    report(api, scan_id=sid, status="playable", map=scan_map(), files={"map": f"maps/{uid}/{mid}/map.json", "loc": None, "preview": None})
    return sid, mid


def test_renaming_rescaling_and_moving_the_start_and_extraction_points(api):
    who, uid = sign_in(api)
    _, mid = playable(api, who, uid)
    assert api.patch(f"/maps/{mid}", headers=who, json={"name": "Home, ground floor"}).json()["name"] == "Home, ground floor"

    # "This doorway is 1.8 m on the map but 2.0 m really": everything grows by 2.0 / 1.8.
    k = 2.0 / 1.8
    m = api.patch(f"/maps/{mid}", headers=who, json={"scale": k}).json()["map"]
    assert m["walls"][1] == pytest.approx([20 * k, 0, 20 * k, 10 * k], abs=0.01)
    assert m["doors"][0] == pytest.approx([10 * k, 4 * k, 10 * k, 6 * k], abs=0.01)
    assert m["graph"]["nodes"]["ne"] == pytest.approx([18 * k, 9 * k], abs=0.01)
    assert m["loc"]["scale"] == pytest.approx(k, rel=1e-5) and m["stats"]["area_m2"] == pytest.approx(200 * k * k, abs=0.2)
    assert m["stats"]["scale_source"] == "measured by the player"
    assert m["name"] == "Home, ground floor"                                # the earlier rename is kept

    # Moving the start and the extraction point, as long as zombies can still get there.
    m = api.patch(f"/maps/{mid}", headers=who, json={"start": [4.4, 2.2], "helicopter": [18.0, 9.0]}).json()["map"]
    assert m["start"] == [4.4, 2.2] and (m["helicopter"]["x"], m["helicopter"]["y"], m["helicopter"]["radius_m"]) == (18.0, 9.0, 2.5)
    bad = api.patch(f"/maps/{mid}", headers=who, json={"start": [60, 60]})   # outside the building
    assert bad.status_code == 422 and "start cannot reach" in bad.json()["detail"]
    assert api.get(f"/maps/{mid}", headers=who).json()["map"]["start"] == [4.4, 2.2]      # the bad edit changed nothing
    assert api.patch(f"/maps/{mid}", headers=who, json={"scale": 9}).status_code == 422


def test_a_map_belongs_to_its_owner_and_deleting_it_removes_its_files(api):
    ada, ada_id = sign_in(api, "Ada")
    bo, _ = sign_in(api, "Bo")
    sid, mid = playable(api, ada, ada_id)
    for call in (lambda: api.get(f"/maps/{mid}", headers=bo), lambda: api.patch(f"/maps/{mid}", headers=bo, json={"name": "Mine now"}),
                 lambda: api.delete(f"/maps/{mid}", headers=bo), lambda: api.get(f"/scans/{sid}", headers=bo),
                 lambda: api.post(f"/scans/{sid}/done", headers=bo)):
        assert call().status_code == 404
    assert api.get("/maps/mine", headers=bo).json()["maps"] == []

    scan_folder = api.ctx.storage.root / "scans" / ada_id / sid
    assert scan_folder.is_dir()
    assert api.delete(f"/maps/{mid}", headers=ada).json() == {"deleted": mid}
    assert not scan_folder.exists()
    assert api.get(f"/maps/{mid}", headers=ada).status_code == 404
    assert api.get("/maps/mine", headers=ada).json() == {"maps": [], "scans": []}
