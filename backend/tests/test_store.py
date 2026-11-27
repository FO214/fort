"""Accounts, scans and maps: the same behaviour in memory and on Postgres.

The Postgres half runs when TEST_DATABASE_URL points at a database that has
supabase/migrations/20261127000001_init.sql applied; otherwise it is skipped.
"""
import os
import uuid

import pytest

from app.store import COMPLETE, PLAYABLE, PROCESSING, MemoryStore, PgStore, SavedMap, Scan, scan_json

from .scanmap import scan_map

PG_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield MemoryStore()
        return
    if not PG_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    s = await PgStore.connect(PG_URL)
    await s.pool.execute("truncate profiles, scans, maps")
    yield s
    await s.close()


def uid() -> str:
    return str(uuid.uuid4())


async def test_a_profile_is_made_on_first_sight_and_keeps_its_name(store):
    ada = uid()
    assert await store.get_profile(ada) is None
    assert (await store.upsert_profile(ada, "Ada"))["name"] == "Ada"
    # A later call with no name (a token that carries none) must not blank it.
    assert (await store.upsert_profile(ada, ""))["name"] == "Ada"
    assert (await store.upsert_profile(ada, "Ada L"))["name"] == "Ada L"
    p = await store.get_profile(ada)
    assert p["id"] == ada and p["created_at"] > 0


async def test_a_scan_is_stored_updated_and_listed_newest_first(store):
    ada, bo = uid(), uid()
    first = Scan(id="s_one", owner=ada, name="Flat", map_id="m_one", phone_height_m=1.4,
                 device={"model": "iPhone 15", "lidar": False}, clips=[{"duration_s": 40.0}, {"duration_s": 12.5}])
    await store.put_scan(first)
    await store.put_scan(Scan(id="s_two", owner=ada, name="Office", map_id="m_two"))
    await store.put_scan(Scan(id="s_bo", owner=bo, name="Bo's", map_id="m_bo"))
    got = await store.get_scan("s_one")
    assert got.name == "Flat" and got.status == "uploading" and got.device == {"model": "iPhone 15", "lidar": False}
    assert got.clips == [{"duration_s": 40.0}, {"duration_s": 12.5}] and got.phone_height_m == pytest.approx(1.4)
    assert got.created_at > 0 and got.updated_at >= got.created_at

    got.status, got.stage, got.fraction, got.error = PROCESSING, "camera path", 0.4, None
    await store.put_scan(got)
    again = await store.get_scan("s_one")
    assert (again.status, again.stage) == (PROCESSING, "camera path") and again.fraction == pytest.approx(0.4)
    assert again.created_at == pytest.approx(got.created_at, abs=0.01)

    assert {s.id for s in await store.list_scans(ada)} == {"s_one", "s_two"}        # only her own
    assert [s.id for s in await store.list_scans(bo)] == ["s_bo"]
    assert await store.get_scan("s_nope") is None

    # A filmed scan is the default kind; an imported capture keeps its kind and its size (bigger than 32 bits hold).
    assert again.kind == "video" and again.files() == ["clip-000.mp4", "clip-000.json", "clip-001.mp4", "clip-001.json"]
    await store.put_scan(Scan(id="s_lidar", owner=bo, name="Garage", map_id="m_lidar", kind="import", capture_bytes=3_000_000_000))
    imported = await store.get_scan("s_lidar")
    assert imported.kind == "import" and imported.capture_bytes == 3_000_000_000 and imported.files() == ["capture.zip"]
    assert imported.public()["kind"] == "import"


async def test_a_map_keeps_its_whole_floor_plan_and_goes_with_its_scan(store):
    ada, bo = uid(), uid()
    await store.put_scan(Scan(id="s_one", owner=ada, name="Flat", map_id="m_one"))
    data = scan_map(id="m_one", name="Flat")
    await store.put_map(SavedMap(id="m_one", owner=ada, name="Flat", status=PLAYABLE, data=data,
                                 files={"map": "maps/a/m_one/map.json", "loc": "maps/a/m_one/loc.npz", "preview": "maps/a/m_one/preview.png", "splat": None},
                                 scan_id="s_one"))
    m = await store.get_map("m_one")
    assert m.data == data and m.files["splat"] is None and m.status == PLAYABLE and m.owner == ada
    assert m.summary()["stats"]["area_m2"] == 200.0 and m.summary()["has_splat"] is False

    m.status, m.files = COMPLETE, {**m.files, "splat": "maps/a/m_one/splat.ply"}
    m.name = "Flat, upstairs"
    await store.put_map(m)
    m2 = await store.get_map("m_one")
    assert m2.status == COMPLETE and m2.summary()["has_splat"] and m2.name == "Flat, upstairs"
    assert m2.created_at == pytest.approx(m.created_at, abs=0.01)

    assert [x.id for x in await store.list_maps(ada)] == ["m_one"] and await store.list_maps(bo) == []
    await store.delete_map("m_one")
    assert await store.get_map("m_one") is None and await store.get_scan("s_one") is None
    await store.delete_map("m_one")                                         # deleting twice is not an error


def test_the_scan_json_written_next_to_the_clips_matches_the_contract():
    s = Scan(id="s_one", owner="u", name="Flat", map_id="m_one", phone_height_m=1.3, device={"model": "Pixel 9"},
             clips=[{"duration_s": 41.2}, {"duration_s": 8}], created_at=1_800_000_000.0)
    j = scan_json(s)
    assert j["version"] == 1 and j["name"] == "Flat" and j["phone_height_m"] == 1.3 and j["device"] == {"model": "Pixel 9"}
    assert j["created_at"].endswith("Z") and j["created_at"].startswith("2027-")
    assert j["clips"] == [{"file": "clip-000.mp4", "log": "clip-000.json", "duration_s": 41.2},
                          {"file": "clip-001.mp4", "log": "clip-001.json", "duration_s": 8.0}]


def test_the_scan_json_of_an_imported_capture():
    s = Scan(id="s_two", owner="u", name="Garage", map_id="m_two", kind="import", capture_bytes=123_456, created_at=1_800_000_000.0)
    j = scan_json(s)
    assert j["kind"] == "import" and j["capture"] == {"file": "capture.zip", "bytes": 123_456} and j["clips"] == []
    assert scan_json(Scan(id="s", owner="u", name="n", map_id="m", clips=[{"duration_s": 1}]))["kind"] == "video"
