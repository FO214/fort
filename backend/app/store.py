"""Accounts, scans and saved maps.

Two stores with the same methods: one in memory (development, tests) and one
on Postgres (production: the Supabase project's database). The tables are in
supabase/migrations/0001_init.sql.

A scan is one upload being turned into a map. A map is the result: the
`map.json` the game plays on, plus where its other files are stored.
"""
from __future__ import annotations

import copy
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional, Protocol

# The life of a scan.
UPLOADING, QUEUED, PROCESSING, PLAYABLE, COMPLETE, FAILED = "uploading", "queued", "processing", "playable", "complete", "failed"
SCAN_STATES = (UPLOADING, QUEUED, PROCESSING, PLAYABLE, COMPLETE, FAILED)
# What a scan is made of.
VIDEO, IMPORT = "video", "import"
CAPTURE_FILE = "capture.zip"


@dataclass
class Scan:
    id: str
    owner: str
    name: str
    map_id: str
    status: str = UPLOADING
    stage: str = ""
    fraction: float = 0.0
    error: Optional[str] = None
    phone_height_m: float = 1.35
    device: dict[str, Any] = field(default_factory=dict)
    clips: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0
    kind: str = VIDEO                # video: clips filmed in the app. import: one capture from a scanning app.
    capture_bytes: int = 0           # an import's size, for the record

    def files(self) -> list[str]:
        """The names of the files this scan's upload consists of."""
        if self.kind == IMPORT:
            return [CAPTURE_FILE]
        return [f for i in range(len(self.clips)) for f in (f"clip-{i:03d}.mp4", f"clip-{i:03d}.json")]

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "map_id": self.map_id, "kind": self.kind, "status": self.status, "stage": self.stage,
                "fraction": round(self.fraction, 3), "error": self.error, "created_at": self.created_at, "updated_at": self.updated_at}


@dataclass
class SavedMap:
    id: str
    owner: str
    name: str
    status: str                      # playable (floor plan ready) or complete (splat too)
    data: dict[str, Any]             # the map.json
    files: dict[str, Optional[str]] = field(default_factory=dict)   # map, loc, preview, splat: storage paths
    scan_id: Optional[str] = None
    created_at: float = 0.0
    updated_at: float = 0.0

    def summary(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "status": self.status, "stats": self.data.get("stats", {}),
                "has_splat": bool(self.files.get("splat")), "created_at": self.created_at, "updated_at": self.updated_at}


class Store(Protocol):
    async def upsert_profile(self, user_id: str, name: str) -> dict[str, Any]: ...
    async def get_profile(self, user_id: str) -> Optional[dict[str, Any]]: ...
    async def put_scan(self, scan: Scan) -> None: ...
    async def get_scan(self, scan_id: str) -> Optional[Scan]: ...
    async def list_scans(self, owner: str) -> list[Scan]: ...
    async def put_map(self, m: SavedMap) -> None: ...
    async def get_map(self, map_id: str) -> Optional[SavedMap]: ...
    async def list_maps(self, owner: str) -> list[SavedMap]: ...
    async def delete_map(self, map_id: str) -> None: ...
    async def close(self) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self.profiles: dict[str, dict[str, Any]] = {}
        self.scans: dict[str, Scan] = {}
        self.maps: dict[str, SavedMap] = {}

    async def upsert_profile(self, user_id: str, name: str) -> dict[str, Any]:
        p = self.profiles.setdefault(user_id, {"id": user_id, "name": "", "created_at": time.time()})
        if name:
            p["name"] = name
        return dict(p)

    async def get_profile(self, user_id: str) -> Optional[dict[str, Any]]:
        p = self.profiles.get(user_id)
        return dict(p) if p else None

    async def put_scan(self, scan: Scan) -> None:
        now = time.time()
        scan.created_at = scan.created_at or now
        scan.updated_at = now
        self.scans[scan.id] = copy.deepcopy(scan)

    async def get_scan(self, scan_id: str) -> Optional[Scan]:
        return copy.deepcopy(self.scans.get(scan_id))

    async def list_scans(self, owner: str) -> list[Scan]:
        return sorted((copy.deepcopy(s) for s in self.scans.values() if s.owner == owner), key=lambda s: -s.created_at)

    async def put_map(self, m: SavedMap) -> None:
        now = time.time()
        m.created_at = m.created_at or now
        m.updated_at = now
        self.maps[m.id] = copy.deepcopy(m)

    async def get_map(self, map_id: str) -> Optional[SavedMap]:
        return copy.deepcopy(self.maps.get(map_id))

    async def list_maps(self, owner: str) -> list[SavedMap]:
        return sorted((copy.deepcopy(m) for m in self.maps.values() if m.owner == owner), key=lambda m: -m.created_at)

    async def delete_map(self, map_id: str) -> None:
        m = self.maps.pop(map_id, None)
        if m and m.scan_id:
            self.scans.pop(m.scan_id, None)

    async def close(self) -> None:
        return None


class PgStore:
    """The same, on Postgres. `pool` is an asyncpg pool."""

    def __init__(self, pool: Any) -> None:
        self.pool = pool

    @classmethod
    async def connect(cls, url: str) -> "PgStore":
        import asyncpg                                   # only needed when a database is configured
        # Supabase's pooled connections do not keep prepared statements between queries.
        return cls(await asyncpg.create_pool(url, min_size=1, max_size=5, statement_cache_size=0))

    async def upsert_profile(self, user_id: str, name: str) -> dict[str, Any]:
        row = await self.pool.fetchrow(
            """insert into profiles (id, name) values ($1::uuid, $2)
               on conflict (id) do update set name = case when excluded.name <> '' then excluded.name else profiles.name end
               returning id::text, name, extract(epoch from created_at) as created_at""", user_id, name)
        return dict(row)

    async def get_profile(self, user_id: str) -> Optional[dict[str, Any]]:
        row = await self.pool.fetchrow("select id::text, name, extract(epoch from created_at) as created_at from profiles where id = $1::uuid", user_id)
        return dict(row) if row else None

    async def put_scan(self, scan: Scan) -> None:
        await self.pool.execute(
            """insert into scans (id, owner, name, map_id, status, stage, fraction, error, phone_height_m, device, clips, kind, capture_bytes)
               values ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11::jsonb, $12, $13)
               on conflict (id) do update set name = excluded.name, status = excluded.status, stage = excluded.stage,
                 fraction = excluded.fraction, error = excluded.error, phone_height_m = excluded.phone_height_m,
                 device = excluded.device, clips = excluded.clips, updated_at = now()""",
            scan.id, scan.owner, scan.name, scan.map_id, scan.status, scan.stage, scan.fraction, scan.error,
            scan.phone_height_m, json.dumps(scan.device), json.dumps(scan.clips), scan.kind, scan.capture_bytes)

    _SCAN = """select id, owner::text, name, map_id, status, stage, fraction, error, phone_height_m, device::text, clips::text,
               kind, capture_bytes,
               extract(epoch from created_at) as created_at, extract(epoch from updated_at) as updated_at from scans"""

    @staticmethod
    def _scan(row: Any) -> Scan:
        d = dict(row)
        d["device"], d["clips"] = json.loads(d["device"]), json.loads(d["clips"])
        d["fraction"] = float(d["fraction"])
        d["phone_height_m"] = float(d["phone_height_m"])
        d["capture_bytes"] = int(d["capture_bytes"])
        d["created_at"], d["updated_at"] = float(d["created_at"]), float(d["updated_at"])
        return Scan(**d)

    async def get_scan(self, scan_id: str) -> Optional[Scan]:
        row = await self.pool.fetchrow(self._SCAN + " where id = $1", scan_id)
        return self._scan(row) if row else None

    async def list_scans(self, owner: str) -> list[Scan]:
        rows = await self.pool.fetch(self._SCAN + " where owner = $1::uuid order by created_at desc", owner)
        return [self._scan(r) for r in rows]

    async def put_map(self, m: SavedMap) -> None:
        await self.pool.execute(
            """insert into maps (id, owner, name, status, data, files, scan_id)
               values ($1, $2::uuid, $3, $4, $5::jsonb, $6::jsonb, $7)
               on conflict (id) do update set name = excluded.name, status = excluded.status, data = excluded.data,
                 files = excluded.files, updated_at = now()""",
            m.id, m.owner, m.name, m.status, json.dumps(m.data), json.dumps(m.files), m.scan_id)

    _MAP = """select id, owner::text, name, status, data::text, files::text, scan_id,
              extract(epoch from created_at) as created_at, extract(epoch from updated_at) as updated_at from maps"""

    @staticmethod
    def _map(row: Any) -> SavedMap:
        d = dict(row)
        d["data"], d["files"] = json.loads(d["data"]), json.loads(d["files"])
        d["created_at"], d["updated_at"] = float(d["created_at"]), float(d["updated_at"])
        return SavedMap(**d)

    async def get_map(self, map_id: str) -> Optional[SavedMap]:
        row = await self.pool.fetchrow(self._MAP + " where id = $1", map_id)
        return self._map(row) if row else None

    async def list_maps(self, owner: str) -> list[SavedMap]:
        rows = await self.pool.fetch(self._MAP + " where owner = $1::uuid order by created_at desc", owner)
        return [self._map(r) for r in rows]

    async def delete_map(self, map_id: str) -> None:
        async with self.pool.acquire() as con:
            async with con.transaction():
                scan_id = await con.fetchval("delete from maps where id = $1 returning scan_id", map_id)
                if scan_id:
                    await con.execute("delete from scans where id = $1", scan_id)

    async def close(self) -> None:
        await self.pool.close()


def scan_json(scan: Scan) -> dict[str, Any]:
    """The `scan.json` that goes next to the uploaded files (docs/protocols.md, section 2)."""
    out: dict[str, Any] = {
        "version": 1, "kind": scan.kind, "name": scan.name, "device": scan.device, "phone_height_m": scan.phone_height_m,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(scan.created_at or time.time())),
        "clips": [{"file": f"clip-{i:03d}.mp4", "log": f"clip-{i:03d}.json", "duration_s": float(c.get("duration_s", 0.0))}
                  for i, c in enumerate(scan.clips)],
    }
    if scan.kind == IMPORT:
        out["capture"] = {"file": CAPTURE_FILE, "bytes": scan.capture_bytes}
    return out


__all__ = ["Scan", "SavedMap", "Store", "MemoryStore", "PgStore", "scan_json", "asdict",
           "UPLOADING", "QUEUED", "PROCESSING", "PLAYABLE", "COMPLETE", "FAILED", "SCAN_STATES",
           "VIDEO", "IMPORT", "CAPTURE_FILE"]
