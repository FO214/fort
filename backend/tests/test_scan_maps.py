"""Playing on a map that came from a scan: what makes one sound, where
zombies appear on it, and a squad picking a saved map over the game socket."""
import copy
import random
from dataclasses import replace

import jwt
import pytest
from fastapi.testclient import TestClient

from app import main, mapdata
from app.api import Context
from app.config import Config
from app.mapdata import MapData, register_map, rescale_map, scan_map_problems
from app.store import PLAYABLE, SavedMap

from .scanmap import scan_map


# ------------------------------------------------------------ what makes a scanned map sound

def test_the_test_map_is_sound():
    assert scan_map_problems(scan_map()) == []
    m = MapData.from_dict(scan_map())
    assert m.kind == "scan" and m.spawn_hidden and m.doors == [(10.0, 4.0, 10.0, 6.0)] and m.origin is None
    pub = m.public()
    assert pub["kind"] == "scan" and pub["doors"] == [[10.0, 4.0, 10.0, 6.0]] and pub["origin"] is None


def test_every_way_a_scanned_map_can_be_unplayable_is_named():
    def problems(change):
        m = scan_map()
        change(m)
        return " | ".join(scan_map_problems(m))

    assert "runs through a wall" in problems(lambda m: m["graph"]["edges"].append(["sw", "east"]))
    assert "not all connected" in problems(lambda m: m["graph"]["edges"].remove(["door", "east"]))
    assert "start cannot reach" in problems(lambda m: m.update(start=[40, 33]))
    assert "extraction point cannot reach" in problems(lambda m: m["helicopter"].update(x=-30, y=-13))
    assert "2 spawn points cannot reach" in problems(lambda m: m["spawn_points"].extend([[50, 41], [-9, -4]]))
    assert "no spawn points" in problems(lambda m: m.update(spawn_points=[]))
    assert "must not be pinned" in problems(lambda m: m.update(origin=[43.47, -80.54]))
    assert "nothing for zombies to follow" in problems(lambda m: m.update(graph=None, walls=[]))
    assert "not a map" in problems(lambda m: m.pop("helicopter"))

    def crowd(m):
        m["graph"]["nodes"].update({f"x{i}": [1 + (i % 8), 1 + (i // 8) * 0.4] for i in range(170)})
    assert "at most 160" in problems(crowd)


def test_rescaling_keeps_the_map_sound_and_every_distance_in_step():
    big = rescale_map(scan_map(), 1.25)
    assert scan_map_problems(big) == []
    assert big["start"] == [3.75, 6.25] and big["helicopter"]["x"] == 21.25 and big["helicopter"]["radius_m"] == 2.5
    assert big["walls"][4] == [12.5, 0.0, 12.5, 5.0] and big["doors"] == [[12.5, 5.0, 12.5, 7.5]]
    assert big["outline"][2] == [25.0, 12.5] and big["spawn_points"][0] == [2.5, 2.5]
    assert big["graph"]["nodes"]["door"] == [12.5, 6.25] and big["graph"]["edges"] == scan_map()["graph"]["edges"]
    assert big["loc"]["scale"] == 1.25 and big["stats"]["area_m2"] == 312.5 and big["stats"]["path_m"] == 75.0
    # The original is untouched, and scaling back returns to it.
    back = rescale_map(big, 0.8)
    assert back["walls"] == [[float(v) for v in w] for w in scan_map()["walls"]]


def test_a_saved_map_is_registered_by_id_and_cannot_shadow_a_built_in_one():
    m = register_map(scan_map(id="m_reg"))
    assert mapdata.load_map("m_reg") is m
    assert "m_reg" not in [c["id"] for c in mapdata.map_choices()]            # nobody else is offered it
    with pytest.raises(ValueError, match="built-in"):
        register_map(scan_map(id="arena"))
    with pytest.raises(ValueError, match="not all connected"):
        bad = scan_map(id="m_bad")
        bad["graph"]["edges"].remove(["door", "east"])
        register_map(bad)
    mapdata._cache.pop("m_reg", None)


def test_zombies_appear_where_no_player_can_see_them_when_there_is_such_a_place():
    m = MapData.from_dict(scan_map())
    rng = random.Random(3)
    ada = (3.0, 5.0)                                     # west room
    # Every spawn point in the west room is in her sight; the east room is hidden by the dividing wall,
    # except (15, 1.5) is visible through the door only from some spots. From (3, 5) she sees (12, 8)? No: wall.
    for _ in range(40):
        p = m.spawn_position(rng, [ada], around=ada)
        nearest = min(m.spawn_points, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)
        assert not m.nav.clear(nearest, ada), f"spawned in plain view at {p}"
    # Two players covering both rooms: nowhere is hidden, so it falls back to far enough away.
    bo = (15.0, 5.0)
    p = m.spawn_position(rng, [ada, bo], around=ada)
    assert min(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 for q in (ada, bo)) >= m.spawn_min_m - 1.5
    # A hand-drawn map that does not ask for it keeps the old behaviour.
    plain = scan_map()
    plain["spawn"]["hidden"] = False
    seen = 0
    pm = MapData.from_dict(plain)
    for _ in range(40):
        p = pm.spawn_position(rng, [ada], around=ada)
        nearest = min(pm.spawn_points, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)
        seen += pm.nav.clear(nearest, ada)
    assert seen > 0


# ------------------------------------------------------------ a squad on a saved map

LOC_SECRET = "a-secret-shared-with-the-localisation-service"


@pytest.fixture
def server(tmp_path, monkeypatch):
    cfg = replace(Config.from_env(), auth_mode="dev", storage="local", storage_root=str(tmp_path), database_url=None,
                  loc_url="https://loc.example.test", loc_token_secret=LOC_SECRET)
    ctx = Context.from_config(cfg)
    monkeypatch.setattr(main, "ctx", ctx)
    with TestClient(main.app) as client:
        client.ctx = ctx
        yield client
    for mid in [k for k in mapdata._cache if k.startswith("m_")]:
        mapdata._cache.pop(mid, None)


def account(server, name):
    r = server.post("/auth/dev", json={"name": name}).json()
    return r["token"], r["user"]["id"]


def save_map(server, owner, map_id, name="Home"):
    import asyncio
    asyncio.run(server.ctx.store.put_map(SavedMap(id=map_id, owner=owner, name=name, status=PLAYABLE, data=scan_map(id=map_id, name=name))))


def until(ws, kind):
    for _ in range(200):
        m = ws.receive_json()
        if m["t"] == kind:
            return m
    raise AssertionError(f"no {kind}")


def test_the_host_plays_on_their_own_saved_map_and_the_squad_is_placed_by_camera(server):
    ada_token, ada_id = account(server, "Ada")
    bo_token, bo_id = account(server, "Bo")
    save_map(server, ada_id, "m_adas")
    save_map(server, bo_id, "m_bos", name="Bo's place")

    with server.websocket_connect("/ws") as ada:
        ada.send_json({"t": "create", "name": "Ada", "auth": ada_token})
        welcome = until(ada, "welcome")
        assert welcome["positioning"] is True                          # this server has a positioning service
        # The built-in maps, then her own. Not Bo's.
        offered = {c["id"]: c for c in welcome["maps"]}
        assert offered["m_adas"] == {"id": "m_adas", "name": "Home", "kind": "scan"} and "arena" in offered and "m_bos" not in offered
        until(ada, "lobby")

        ada.send_json({"t": "set_map", "map": "m_bos"})               # someone else's map
        assert until(ada, "error")["msg"] == "Unknown map"
        ada.send_json({"t": "set_map", "map": "m_adas"})
        lobby = until(ada, "lobby")
        assert lobby["settings"]["map"] == "m_adas" and lobby["map"]["kind"] == "scan" and lobby["map"]["name"] == "Home"
        assert len(lobby["map"]["walls"]) == 6 and lobby["map"]["doors"] == [[10.0, 4.0, 10.0, 6.0]]

        # A guest who is not signed in at all still plays on it: the map travels with the room.
        with server.websocket_connect("/ws") as guest:
            guest.send_json({"t": "join", "code": welcome["code"], "name": "Cy"})
            assert until(guest, "welcome")["map"]["id"] == "m_adas"
            guest.send_json({"t": "set_map", "map": "arena"})
            assert "host" in until(guest, "error")["msg"]
            until(ada, "lobby")
            for ws in (ada, guest):
                ws.send_json({"t": "ready", "ready": True})
            # The host's phone offers its GPS fix out of habit; on a scanned map it must not be used.
            ada.send_json({"t": "start", "lat": 43.47, "lon": -80.54})
            for ws in (ada, guest):
                started = until(ws, "started")
                assert started["map"]["origin"] is None and started["map"]["kind"] == "scan"
                # Where to send camera frames, and a pass that names this map and nothing else.
                assert started["loc"]["url"] == "https://loc.example.test"
                assert jwt.decode(started["loc"]["token"], LOC_SECRET, algorithms=["HS256"])["map"] == "m_adas"
                assert started["loc"]["scale"] == 1.0
            snap = until(ada, "snap")
            assert [(p["x"], p["y"]) for p in snap["p"]] == [(3.0, 5.0), (3.0, 5.0)]       # everyone begins at the scan's start


def test_a_resized_map_tells_the_phones_how_far_it_has_grown_from_its_positioning_database(server):
    """The positioning database is built once, in the scan's own metres. A map
    the owner has resized says by how much, so each phone can convert."""
    token, uid = account(server, "Ada")
    save_map(server, uid, "m_adas")
    k = 2.0 / 1.8
    assert server.patch("/maps/m_adas", headers={"Authorization": f"Bearer {token}"}, json={"scale": k}).status_code == 200
    with server.websocket_connect("/ws") as ada:
        ada.send_json({"t": "create", "name": "Ada", "auth": token})
        until(ada, "welcome")
        ada.send_json({"t": "set_map", "map": "m_adas"})
        until(ada, "lobby")
        lobby = until(ada, "lobby")
        assert lobby["map"]["walls"][1] == pytest.approx([20 * k, 0, 20 * k, 10 * k], abs=0.01)
        ada.send_json({"t": "start"})
        assert until(ada, "started")["loc"]["scale"] == pytest.approx(k, rel=1e-5)


def test_a_host_who_is_not_signed_in_is_offered_only_the_built_in_maps(server):
    _, ada_id = account(server, "Ada")
    save_map(server, ada_id, "m_adas")
    with server.websocket_connect("/ws") as anon:
        anon.send_json({"t": "create", "name": "Nobody"})
        welcome = until(anon, "welcome")
        assert all(c["kind"] == "gps" for c in welcome["maps"]) and "arena" in [c["id"] for c in welcome["maps"]]
        until(anon, "lobby")
        anon.send_json({"t": "set_map", "map": "m_adas"})
        assert until(anon, "error")["msg"] == "Unknown map"
        anon.send_json({"t": "start"})
        started = until(anon, "started")
        assert "loc" not in started and started["map"]["kind"] == "gps"


def test_a_stale_sign_in_is_refused_at_the_door_so_the_app_can_sign_in_again(server):
    with server.websocket_connect("/ws") as ws:
        ws.send_json({"t": "create", "name": "Ada", "auth": "an.old.token"})
        m = ws.receive_json()
        assert m["t"] == "error" and m["detail"] == "auth"


def test_a_server_with_no_positioning_service_says_so_before_anyone_starts(tmp_path, monkeypatch):
    """Scanned maps still load, but nobody could be placed on one: the phones are told up front."""
    cfg = replace(Config.from_env(), auth_mode="dev", storage="local", storage_root=str(tmp_path), database_url=None, loc_url=None, loc_token_secret=None)
    ctx = Context.from_config(cfg)
    monkeypatch.setattr(main, "ctx", ctx)
    with TestClient(main.app) as client:
        client.ctx = ctx
        token, uid = account(client, "Ada")
        save_map(client, uid, "m_adas")
        with client.websocket_connect("/ws") as ada:
            ada.send_json({"t": "create", "name": "Ada", "auth": token})
            assert until(ada, "welcome")["positioning"] is False
            ada.send_json({"t": "set_map", "map": "m_adas"})
            until(ada, "lobby")
            until(ada, "lobby")
            ada.send_json({"t": "start"})
            assert "loc" not in until(ada, "started")
    mapdata._cache.pop("m_adas", None)


# ------------------------------------------------- allowances sized for GPS do not apply indoors

def scan_room():
    """A two-player mission on the two-room scanned map (20 m by 10 m, helicopter at (17, 5), radius 2.5 m)."""
    from app.mission import Tuning
    from app.models import Settings
    from app.room import Room

    register_map(scan_map(id="m_slack"))
    r = Room("SCAN", Settings(map="m_slack"), now=1000.0, tuning=Tuning(grace_s=9999, hold_grace_s=9999), rng=random.Random(5))
    a, b = r.add_player("Ada"), r.add_player("Bo")
    r.start(a.id, 1000.0)
    return r, a, b


def test_on_a_scanned_map_a_vague_position_is_not_an_arrival_at_the_helicopter():
    """Outdoors the helicopter's radius grows by up to 10 m to forgive GPS. A
    scanned building can be smaller than that: a phone the camera has not
    pinned down yet would 'arrive' from the far end of the house."""
    r, a, b = scan_room()
    try:
        assert r.mission.phase == "journey"
        # Ada, 8 m from the helicopter, with a position that claims to be good to only 30 m.
        r.update_pos(a.id, 9.0, 5.0, 30.0, 90.0, 0.0)
        r.update_pos(b.id, 3.0, 5.0, 30.0, 90.0, 0.0)
        r.tick(1000.1)
        assert r.mission.phase == "journey"                       # with the GPS allowance (2.5 + 10 m) this was an arrival
        # A real arrival still is one: inside the radius plus at most a metre.
        r.update_pos(a.id, 13.5, 5.0, 0.3, 90.0, 0.0)             # 3.5 m out, well placed: outside 2.5 m plus half a metre
        r.tick(1000.2)
        assert r.mission.phase == "journey"
        r.update_pos(a.id, 14.6, 5.0, 0.3, 90.0, 0.0)             # 2.4 m out
        r.tick(1000.3)
        assert r.mission.phase == "holdout"
    finally:
        mapdata._cache.pop("m_slack", None)


def test_the_same_vague_position_does_arrive_on_a_gps_map():
    from app.mission import Tuning
    from app.models import Settings
    from app.room import Room

    r = Room("GPS", Settings(), now=1000.0, tuning=Tuning(grace_s=9999, hold_grace_s=9999), rng=random.Random(5))
    a = r.add_player("Ada")
    r.start(a.id, 1000.0, 43.47, -80.54)
    h = r.map.helicopter
    r.update_pos(a.id, h.x, h.y - (h.radius_m + 8.0), 30.0, 0.0, 0.0)   # 8 m outside the radius, GPS good to 30 m
    r.tick(1000.1)
    assert r.mission.phase == "holdout"


def test_on_a_scanned_map_reviving_means_standing_by_them():
    """Outdoors two phones' GPS errors (up to 25 m) are added to the 4 m revive
    range. Indoors that would reach through walls into the next room."""
    from app.room import GameError
    from app.world import WALKER

    r, a, b = scan_room()
    try:
        r.update_pos(a.id, 3.0, 5.0, 20.0, 90.0, 0.0)
        r.update_pos(b.id, 12.0, 5.0, 20.0, 270.0, 0.0)          # 9 m away, both phones vague
        z = r.world.spawn(WALKER, a.x, a.y + 1.0)
        t = 1000.0
        for _ in range(4000):
            if a.state != "alive":
                break
            t += 0.05
            r.tick(t)
        assert a.state == "knocked"
        r.world.damage(z.id, 99)
        with pytest.raises(GameError, match="far"):               # 4 m + at most 2 m; with the GPS allowance this reached
            r.revive(b.id, a.id, True, t)
        r.update_pos(b.id, 8.5, 5.0, 20.0, 270.0, 0.0)           # 5.5 m: within 4 + 2
        r.revive(b.id, a.id, True, t)
        assert a.revive_by == b.id
    finally:
        mapdata._cache.pop("m_slack", None)
