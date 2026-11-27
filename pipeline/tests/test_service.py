"""The localisation service's HTTP endpoints, as docs/protocols.md section 4
describes them, through FastAPI's test client."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fortmap.serve import create_app
from tools import evaluate as ev

from .conftest import Built


@pytest.fixture(scope="module")
def client(maps_dir: Path) -> TestClient:
    return TestClient(create_app(maps_dir))


def query(building: str, index: int = 0) -> tuple[dict, str]:
    qdir = ev.DATA / building / "queries"
    q = json.loads((qdir / "queries.json").read_text())["queries"][index]
    return q, base64.b64encode((qdir / q["file"]).read_bytes()).decode()


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_warm_loads_a_map(client: TestClient) -> None:
    assert client.post("/warm", json={"map_id": "office"}).json() == {"ok": True}
    assert "office" in client.get("/health").json()["maps_loaded"]
    assert client.post("/warm", json={"map_id": "nowhere"}).json() == {"ok": False, "reason": "no_map"}
    assert client.post("/warm", json={"map_id": "../house"}).json() == {"ok": False, "reason": "no_map"}


def test_localize_answers_as_the_contract_says(client: TestClient, house: Built) -> None:
    q, image = query("house", 3)
    body = {"map_id": "house", "image_b64": image, "fov_h_deg": 68.0, "g": q["g"],
            "prior": {"x": 3.0, "y": 2.0, "radius_m": 8.0}, "t_capture_ms": 1732701234567}
    r = client.post("/localize", json=body)
    assert r.status_code == 200
    a = r.json()
    assert set(a) == {"ok", "x", "y", "z", "heading_deg", "pitch_deg", "inliers", "sigma_m", "t_capture_ms", "took_ms"}
    assert a["ok"] is True and a["t_capture_ms"] == 1732701234567
    assert isinstance(a["inliers"], int) and isinstance(a["took_ms"], int) and a["took_ms"] < 2000
    rigid = house.align.rigid()
    assert np.linalg.norm(rigid.to_truth(np.array([a["x"], a["y"]])) - np.array(q["position"][:2])) < 0.1
    assert abs(a["z"] - q["position"][2]) < 0.05                      # height above the floor
    assert ev.angle_diff(rigid.heading_to_truth(a["heading_deg"]), q["heading_deg"]) < 2.0
    assert abs(a["pitch_deg"] - q["pitch_deg"]) < 2.0                 # negative when looking down
    assert 0 <= a["heading_deg"] < 360 and 0 < a["sigma_m"] < 1


def test_only_map_and_image_are_required(client: TestClient) -> None:
    _, image = query("house", 5)
    a = client.post("/localize", json={"map_id": "house", "image_b64": image}).json()
    assert a["ok"] is True and a["t_capture_ms"] is None
    assert client.post("/localize", json={"map_id": "house"}).status_code == 422
    assert client.post("/localize", json={"image_b64": image}).status_code == 422


def test_failures_give_a_reason(client: TestClient) -> None:
    _, house_image = query("house", 0)
    _, office_image = query("office", 0)
    assert client.post("/localize", json={"map_id": "atlantis", "image_b64": house_image}).json() == {"ok": False, "reason": "no_map"}
    assert client.post("/localize", json={"map_id": "house", "image_b64": "not base64!"}).json() == {"ok": False, "reason": "bad_image"}
    not_a_jpeg = base64.b64encode(b"hello, this is not a picture").decode()
    assert client.post("/localize", json={"map_id": "house", "image_b64": not_a_jpeg}).json() == {"ok": False, "reason": "bad_image"}
    assert client.post("/localize", json={"map_id": "house", "image_b64": ""}).json() == {"ok": False, "reason": "bad_image"}
    # A frame of the other building: refused, not given a made-up pose.
    assert client.post("/localize", json={"map_id": "house", "image_b64": office_image}).json() == {"ok": False, "reason": "few_matches"}
    q, image = query("house", 3)
    upside_down = client.post("/localize", json={"map_id": "house", "image_b64": image, "g": [-q["g"][0], -q["g"][1], q["g"][2]]})
    assert upside_down.json() == {"ok": False, "reason": "implausible"}


def test_data_url_prefix_is_accepted(client: TestClient) -> None:
    _, image = query("house", 5)
    a = client.post("/localize", json={"map_id": "house", "image_b64": "data:image/jpeg;base64," + image}).json()
    assert a["ok"] is True


def test_cors_is_open(client: TestClient) -> None:
    r = client.options("/localize", headers={"Origin": "http://localhost:8081", "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "content-type"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    assert client.get("/health", headers={"Origin": "http://localhost:8081"}).headers["access-control-allow-origin"] == "*"


def test_token_is_enforced_when_set(maps_dir: Path) -> None:
    guarded = TestClient(create_app(maps_dir, token="s3cret"))
    assert guarded.get("/health").status_code == 200
    assert guarded.post("/warm", json={"map_id": "house"}).status_code == 401
    assert guarded.post("/warm", json={"map_id": "house"}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert guarded.post("/warm", json={"map_id": "house"}, headers={"Authorization": "Bearer s3cret"}).json() == {"ok": True}


def test_missing_map_is_fetched_once(tmp_path: Path, house: Built) -> None:
    calls: list[str] = []

    def fetch(map_id: str, dest: Path) -> bool:
        calls.append(map_id)
        if map_id != "remote":
            return False
        dest.mkdir(parents=True)
        for name in ("map.json", "loc.npz"):
            (dest / name).write_bytes((house.out_dir / name).read_bytes())
        return True

    c = TestClient(create_app(tmp_path, fetch=fetch))
    assert c.post("/warm", json={"map_id": "remote"}).json() == {"ok": True}
    assert c.post("/warm", json={"map_id": "remote"}).json() == {"ok": True}
    assert c.post("/warm", json={"map_id": "absent"}).json() == {"ok": False, "reason": "no_map"}
    assert calls == ["remote", "absent"]
