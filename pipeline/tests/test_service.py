"""The localisation service's HTTP endpoints, as docs/protocols.md section 4
describes them, through FastAPI's test client."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import cv2
import jwt
import numpy as np
import pytest
from fastapi.testclient import TestClient

from fortmap.serve import create_app, pass_allows
from tools import evaluate as ev

from .conftest import Built, localizer_for


@pytest.fixture(scope="module")
def client(maps_dir: Path) -> TestClient:
    return TestClient(create_app(maps_dir))


def query(building: str, index: int = 0) -> tuple[dict, str]:
    qdir = ev.DATA / building / "queries"
    q = json.loads((qdir / "queries.json").read_text())["queries"][index]
    return q, base64.b64encode((qdir / q["file"]).read_bytes()).decode()


@pytest.fixture(scope="module")
def answerable(house: Built) -> list[int]:
    """Indices of a few house queries the localiser can answer (a handful of
    the eighty look at too little to be placed, and that is not what these
    tests are about)."""
    loc = localizer_for(house)
    qdir = ev.DATA / "house" / "queries"
    meta = json.loads((qdir / "queries.json").read_text())
    good = [i for i, q in enumerate(meta["queries"][:12]) if loc.localize(cv2.imread(str(qdir / q["file"])), 68.0, q["g"]).ok]
    assert len(good) >= 8
    return good


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_warm_loads_a_map(client: TestClient) -> None:
    assert client.post("/warm", json={"map_id": "office"}).json() == {"ok": True}
    assert "office" in client.get("/health").json()["maps_loaded"]
    assert client.post("/warm", json={"map_id": "nowhere"}).json() == {"ok": False, "reason": "no_map"}
    assert client.post("/warm", json={"map_id": "../house"}).json() == {"ok": False, "reason": "no_map"}


def test_localize_answers_as_the_contract_says(client: TestClient, house: Built, answerable: list[int]) -> None:
    q, image = query("house", answerable[0])
    body = {"map_id": "house", "image_b64": image, "fov_h_deg": 68.0, "g": q["g"],
            "prior": {"x": 3.0, "y": 2.0, "radius_m": 8.0}, "t_capture_ms": 1732701234567}
    r = client.post("/localize", json=body)
    assert r.status_code == 200
    a = r.json()
    assert set(a) == {"ok", "x", "y", "z", "heading_deg", "pitch_deg", "inliers", "sigma_m", "fov_h_deg", "fov_sure", "t_capture_ms", "took_ms"}
    assert a["fov_h_deg"] == 68.0 and a["fov_sure"] is True             # told, so used as given
    assert a["ok"] is True and a["t_capture_ms"] == 1732701234567
    assert isinstance(a["inliers"], int) and isinstance(a["took_ms"], int) and a["took_ms"] < 2000
    rigid = house.align.rigid()
    assert np.linalg.norm(rigid.to_truth(np.array([a["x"], a["y"]])) - np.array(q["position"][:2])) < 0.1
    assert abs(a["z"] - q["position"][2]) < 0.05                      # height above the floor
    assert ev.angle_diff(rigid.heading_to_truth(a["heading_deg"]), q["heading_deg"]) < 2.0
    assert abs(a["pitch_deg"] - q["pitch_deg"]) < 2.0                 # negative when looking down
    assert 0 <= a["heading_deg"] < 360 and 0 < a["sigma_m"] < 1


def test_only_map_and_image_are_required(client: TestClient, answerable: list[int]) -> None:
    _, image = query("house", answerable[1])
    a = client.post("/localize", json={"map_id": "house", "image_b64": image}).json()
    assert a["ok"] is True and a["t_capture_ms"] is None
    assert client.post("/localize", json={"map_id": "house"}).status_code == 422
    assert client.post("/localize", json={"image_b64": image}).status_code == 422


def test_failures_give_a_reason(client: TestClient, answerable: list[int]) -> None:
    _, house_image = query("house", 0)
    _, office_image = query("office", 0)
    assert client.post("/localize", json={"map_id": "atlantis", "image_b64": house_image}).json() == {"ok": False, "reason": "no_map"}
    assert client.post("/localize", json={"map_id": "house", "image_b64": "not base64!"}).json() == {"ok": False, "reason": "bad_image"}
    not_a_jpeg = base64.b64encode(b"hello, this is not a picture").decode()
    assert client.post("/localize", json={"map_id": "house", "image_b64": not_a_jpeg}).json() == {"ok": False, "reason": "bad_image"}
    assert client.post("/localize", json={"map_id": "house", "image_b64": ""}).json() == {"ok": False, "reason": "bad_image"}
    # A frame of the other building: refused, not given a made-up pose.
    assert client.post("/localize", json={"map_id": "house", "image_b64": office_image}).json() == {"ok": False, "reason": "few_matches"}
    q, image = query("house", answerable[2])
    upside_down = client.post("/localize", json={"map_id": "house", "image_b64": image, "g": [-q["g"][0], -q["g"][1], q["g"][2]]})
    assert upside_down.json() == {"ok": False, "reason": "implausible"}


def test_data_url_prefix_is_accepted(client: TestClient, answerable: list[int]) -> None:
    _, image = query("house", answerable[1])
    a = client.post("/localize", json={"map_id": "house", "image_b64": "data:image/jpeg;base64," + image}).json()
    assert a["ok"] is True


def test_cors_is_open(client: TestClient) -> None:
    r = client.options("/localize", headers={"Origin": "http://localhost:8081", "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "content-type"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    assert client.get("/health", headers={"Origin": "http://localhost:8081"}).headers["access-control-allow-origin"] == "*"


SECRET = "the-secret-the-game-server-and-this-service-share"


def game_server_pass(map_id: str, secret: str = SECRET, lasts_s: float = 3600) -> dict[str, str]:
    """A pass made exactly as the game server makes it (backend/app/api.py, loc_grant)."""
    token = jwt.encode({"map": map_id, "exp": int(time.time() + lasts_s)}, secret, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def test_with_a_secret_set_only_the_game_servers_pass_for_that_map_gets_in(maps_dir: Path, answerable: list[int]) -> None:
    guarded = TestClient(create_app(maps_dir, token_secret=SECRET))
    _, image = query("house", answerable[1])
    assert guarded.get("/health").status_code == 200                                     # health is public
    for path, body in (("/warm", {"map_id": "house"}), ("/localize", {"map_id": "house", "image_b64": image})):
        assert guarded.post(path, json=body).status_code == 401                                              # no pass
        assert guarded.post(path, json=body, headers={"Authorization": "Bearer nonsense"}).status_code == 401
        assert guarded.post(path, json=body, headers=game_server_pass("office")).status_code == 401          # a pass for another map
        assert guarded.post(path, json=body, headers=game_server_pass("house", lasts_s=-5)).status_code == 401   # expired
        assert guarded.post(path, json=body, headers=game_server_pass("house", secret="someone-else")).status_code == 401
        assert guarded.post(path, json=body, headers=game_server_pass("house")).json()["ok"] is True


def test_a_pass_is_only_ever_accepted_as_hs256() -> None:
    good = jwt.encode({"map": "house", "exp": int(time.time()) + 60}, SECRET, algorithm="HS256")
    assert pass_allows(good, SECRET, "house") and not pass_allows(good, SECRET, "house", now=time.time() + 120)
    # A token that claims to need no signature, and one signed another way with the same key: both refused.
    unsigned = jwt.encode({"map": "house", "exp": int(time.time()) + 60}, None, algorithm="none")
    other = jwt.encode({"map": "house", "exp": int(time.time()) + 60}, SECRET, algorithm="HS512")
    assert not pass_allows(unsigned, SECRET, "house") and not pass_allows(other, SECRET, "house")
    for junk in ("", "a.b", "a.b.c", "....", good + "x", good[:-2]):
        assert not pass_allows(junk, SECRET, "house")
    # A pass with no expiry is not a pass.
    assert not pass_allows(jwt.encode({"map": "house"}, SECRET, algorithm="HS256"), SECRET, "house")


def test_a_map_built_by_a_local_pipeline_is_found_in_the_game_servers_storage(tmp_path: Path, house: Built, answerable: list[int]) -> None:
    """`--storage-root`: the service looks in maps/{user}/{map}/ of the server's local storage."""
    from fortmap.job import make_map_fetcher
    from fortmap.storage import LocalStorage

    storage = LocalStorage(tmp_path / "storage")
    for name in ("map.json", "loc.npz"):
        storage.upload(house.out_dir / name, f"maps/u_ada/m_home/{name}")
    c = TestClient(create_app(tmp_path / "cache", fetch=make_map_fetcher(storage)))
    assert c.post("/warm", json={"map_id": "m_home"}).json() == {"ok": True}
    assert c.post("/warm", json={"map_id": "m_other"}).json() == {"ok": False, "reason": "no_map"}
    _, image = query("house", answerable[1])
    assert c.post("/localize", json={"map_id": "m_home", "image_b64": image}).json()["ok"] is True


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
