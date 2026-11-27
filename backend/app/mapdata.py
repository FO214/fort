"""Map files. A map is a flat plane in metres plus the things placed on it:
where the squad starts, where the helicopter is, and where zombies come from.

Three kinds of map share one file format:

* The open arena: no walls, no fixed place in the world. Zombies spawn in a
  ring around the squad and walk in straight lines.
* A building drawn by hand: an outline and walls in metres, a corridor graph
  for zombies to follow, fixed spawn points, and an origin that pins it to
  real latitude/longitude.
* A scanned building (`kind: "scan"`): the same, but produced by the mapping
  pipeline from a player's video, saved to their account, and never pinned to
  latitude/longitude. Players are placed on it by their camera, not by GPS.
  See docs/protocols.md, section 3.

Map file keys (all distances in metres, x right and y up):

    id, name            identifier and display name
    origin              [lat, lon] of map (0, 0), or null
    rotation_deg        compass bearing of the +y axis
    start               [x, y] where the squad begins
    helicopter          {x, y, radius_m, qr}
    outline             [[x, y], ...] building footprint, for drawing
    walls               [[x1, y1, x2, y2], ...] things zombies cannot walk through
    labels              [{"text", "x", "y"}, ...] room names, for drawing
    graph               {"nodes": {name: [x, y]}, "edges": [[a, b], ...]}
    spawn               {"mode": "ring" | "points", "min_m", "max_m", "hidden"}
                        hidden: prefer spawn points no player can see
    spawn_points        [[x, y], ...] used when mode is "points"
    kind                "gps" (the default) or "scan"
    doors               [[x1, y1, x2, y2], ...] openings, for drawing only
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional, Sequence

from .geo import dist_xy, from_local, to_local
from .nav import Nav

MAPS_DIR = Path(__file__).resolve().parent.parent / "maps"

Point = tuple[float, float]


@dataclass
class Helicopter:
    x: float
    y: float
    radius_m: float = 6.0
    qr: str = "LOONIE:HELI"


@dataclass
class MapData:
    id: str
    name: str
    start: Point
    helicopter: Helicopter
    origin: Optional[Point] = None           # (lat, lon) of map (0, 0), or None
    rotation_deg: float = 0.0                # compass bearing of the +y axis
    spawn_mode: str = "ring"                 # ring: around the squad · points: fixed
    spawn_min_m: float = 14.0
    spawn_max_m: float = 20.0
    spawn_points: list[Point] = field(default_factory=list)
    outline: list[Point] = field(default_factory=list)
    walls: list[tuple[float, float, float, float]] = field(default_factory=list)
    labels: list[dict[str, Any]] = field(default_factory=list)
    graph: Optional[dict[str, Any]] = None
    kind: str = "gps"                        # gps: placed by GPS · scan: placed by camera
    doors: list[tuple[float, float, float, float]] = field(default_factory=list)
    spawn_hidden: bool = False               # prefer spawn points out of every player's sight
    loc_scale: float = 1.0                   # map metres per metre of the positioning database (see rescale_map)
    nav: Optional[Nav] = field(default=None, compare=False, repr=False)

    # ---- construction ----------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MapData":
        h = d["helicopter"]
        sp = d.get("spawn") or {}
        origin = d.get("origin")
        walls = [(float(w[0]), float(w[1]), float(w[2]), float(w[3])) for w in d.get("walls", [])]
        graph = d.get("graph") or None
        nav = None
        if walls or graph:
            # Raises if a corridor edge runs through a wall: catch a bad map at load, not mid-game.
            nav = Nav(walls, (graph or {}).get("nodes"), [tuple(e) for e in (graph or {}).get("edges", [])])
        return cls(
            id=d["id"], name=d.get("name", d["id"]),
            start=(float(d["start"][0]), float(d["start"][1])),
            helicopter=Helicopter(float(h["x"]), float(h["y"]), float(h.get("radius_m", 6.0)),
                                  str(h.get("qr", "LOONIE:HELI"))),
            origin=(float(origin[0]), float(origin[1])) if origin else None,
            rotation_deg=float(d.get("rotation_deg", 0.0)),
            spawn_mode=sp.get("mode", "points" if d.get("spawn_points") else "ring"),
            spawn_min_m=float(sp.get("min_m", 14.0)),
            spawn_max_m=float(sp.get("max_m", 20.0)),
            spawn_points=[(float(p[0]), float(p[1])) for p in d.get("spawn_points", [])],
            outline=[(float(p[0]), float(p[1])) for p in d.get("outline", [])],
            walls=walls,
            labels=[{"text": str(lb["text"]), "x": float(lb["x"]), "y": float(lb["y"])} for lb in d.get("labels", [])],
            graph=graph,
            kind="scan" if d.get("kind") == "scan" else "gps",
            doors=[(float(w[0]), float(w[1]), float(w[2]), float(w[3])) for w in d.get("doors", [])],
            spawn_hidden=bool(sp.get("hidden", False)),
            loc_scale=float((d.get("loc") or {}).get("scale", 1.0)) if isinstance(d.get("loc"), dict) else 1.0,
            nav=nav,
        )

    def with_origin(self, lat: float, lon: float) -> "MapData":
        """A copy anchored to a real-world point. Maps that already have an
        origin keep it: the building does not move because the host did."""
        if self.origin is not None:
            return self
        return replace(self, origin=(lat, lon))

    # ---- wire ------------------------------------------------------------
    def public(self) -> dict[str, Any]:
        h = self.helicopter
        return {
            "id": self.id, "name": self.name,
            "origin": list(self.origin) if self.origin else None,
            "rotation_deg": self.rotation_deg,
            "start": list(self.start),
            "helicopter": {"x": h.x, "y": h.y, "radius_m": h.radius_m, "qr": h.qr},
            "outline": [list(p) for p in self.outline],
            "walls": [list(w) for w in self.walls],
            "labels": self.labels,
            "kind": self.kind,
            "doors": [list(w) for w in self.doors],
        }

    # ---- coordinates -------------------------------------------------------
    def to_local(self, lat: float, lon: float) -> Point:
        if self.origin is None:
            raise ValueError("map has no origin")
        return to_local(lat, lon, self.origin[0], self.origin[1], self.rotation_deg)

    def to_latlon(self, x: float, y: float) -> Point:
        if self.origin is None:
            raise ValueError("map has no origin")
        return from_local(x, y, self.origin[0], self.origin[1], self.rotation_deg)

    # ---- spawning ----------------------------------------------------------
    def spawn_position(self, rng: random.Random, players: Sequence[Point],
                       around: Optional[Point] = None) -> Point:
        """Somewhere for a zombie to appear: never on top of a player, and
        close enough that it reaches the squad while the wave still matters.

        `around` is the point the wave is pressing on (a player, or the
        helicopter during the hold); it defaults to the map start."""
        centre = around or (players[0] if players else self.start)

        def clearance(p: Point) -> float:
            return min((dist_xy(p[0], p[1], q[0], q[1]) for q in players), default=math.inf)

        if self.spawn_mode == "points" and self.spawn_points:
            far_enough = [p for p in self.spawn_points if clearance(p) >= self.spawn_min_m]
            if self.spawn_hidden and self.nav:
                # A zombie should come round a corner, not pop up in plain view.
                unseen = [p for p in far_enough if not any(self.nav.clear(p, q) for q in players)]
                far_enough = unseen or far_enough
            if far_enough:
                # Prefer the nearer half (by corridor, not through walls) so
                # zombies do not spend the whole wave walking in.
                walk = self.nav.route_length if self.nav else (lambda p, q: dist_xy(p[0], p[1], q[0], q[1]))
                far_enough.sort(key=lambda p: walk(p, centre))
                pick = rng.choice(far_enough[: max(1, (len(far_enough) + 1) // 2)])
            else:
                pick = max(self.spawn_points, key=clearance)
            jittered = (pick[0] + rng.uniform(-1.0, 1.0), pick[1] + rng.uniform(-1.0, 1.0))
            if self.nav and not self.nav.clear(pick, jittered):
                return pick                    # the nudge would have put it inside a wall
            return jittered

        best: Optional[Point] = None
        best_clear = -1.0
        for _ in range(12):
            a = rng.uniform(0.0, 2 * math.pi)
            r = rng.uniform(self.spawn_min_m, self.spawn_max_m)
            p = (centre[0] + math.sin(a) * r, centre[1] + math.cos(a) * r)
            c = clearance(p)
            if c >= self.spawn_min_m * 0.85:
                return p
            if c > best_clear:
                best, best_clear = p, c
        assert best is not None
        return best


_cache: dict[str, MapData] = {}


def load_map(map_id: str) -> MapData:
    if map_id not in _cache:
        path = MAPS_DIR / f"{map_id}.json"
        if not path.is_file():
            raise KeyError(map_id)
        _cache[map_id] = MapData.from_dict(json.loads(path.read_text()))
    return _cache[map_id]


def builtin_maps() -> list[str]:
    """The maps that ship with the server, open to everyone."""
    return sorted(p.stem for p in MAPS_DIR.glob("*.json"))


def available_maps() -> list[str]:
    return sorted(set(builtin_maps()) | set(_cache))


def map_choices() -> list[dict[str, str]]:
    """Id and display name of every built-in map, for the lobby's picker.
    A player's own saved maps are added by the caller, who knows who is asking."""
    return [{"id": mid, "name": load_map(mid).name, "kind": load_map(mid).kind} for mid in builtin_maps()]


MAX_GRAPH_NODES = 160
_SAVED_LIMIT = 64
_saved_order: list[str] = []


def register_map(d: dict[str, Any]) -> MapData:
    """Make a saved map loadable by id, like a built-in one, for the rooms
    that play on it. Raises ValueError if the map is not sound."""
    problems = scan_map_problems(d)
    if problems:
        raise ValueError("; ".join(problems))
    m = MapData.from_dict(d)
    if m.id in builtin_maps():
        raise ValueError("a saved map cannot take a built-in map's id")
    _cache[m.id] = m
    if m.id in _saved_order:
        _saved_order.remove(m.id)
    _saved_order.append(m.id)
    while len(_saved_order) > _SAVED_LIMIT:               # an old one is simply loaded again when next picked
        _cache.pop(_saved_order.pop(0), None)
    return m


def scan_map_problems(d: dict[str, Any]) -> list[str]:
    """Everything wrong with a scanned map, by the rules in docs/protocols.md
    section 3. An empty list means the game can be played on it."""
    try:
        m = MapData.from_dict(d)
    except (KeyError, TypeError, ValueError, IndexError) as e:
        return [f"not a map: {e}"]
    out: list[str] = []
    nav = m.nav
    if nav is None or not nav.nodes:
        return ["no walls or no routes: nothing for zombies to follow"]
    if len(nav.nodes) > MAX_GRAPH_NODES:
        out.append(f"{len(nav.nodes)} route nodes; at most {MAX_GRAPH_NODES}")
    first = next(iter(nav.nodes))
    if any(n != first and n not in nav.next_hop[first] for n in nav.nodes):
        out.append("the routes are not all connected")

    def reachable(p: Point) -> bool:
        return any(nav.clear(p, n) for n in nav.nodes.values())

    if not reachable(m.start):
        out.append("the start cannot reach any route")
    if not reachable((m.helicopter.x, m.helicopter.y)):
        out.append("the extraction point cannot reach any route")
    stranded = sum(1 for p in m.spawn_points if not reachable(p))
    if stranded:
        out.append(f"{stranded} spawn points cannot reach any route")
    if not m.spawn_points:
        out.append("no spawn points")
    if m.origin is not None:
        out.append("a scanned map must not be pinned to latitude and longitude")
    return out


def rescale_map(d: dict[str, Any], k: float) -> dict[str, Any]:
    """The same map with every distance multiplied by `k`: the fix for a scan
    whose real-world scale came out a little wrong."""
    def pt(p: Any) -> list[float]:
        return [round(float(p[0]) * k, 3), round(float(p[1]) * k, 3)]

    def seg(w: Any) -> list[float]:
        return [round(float(v) * k, 3) for v in w[:4]]

    out = json.loads(json.dumps(d))
    out["start"] = pt(d["start"])
    h = dict(d["helicopter"])
    h["x"], h["y"] = round(float(h["x"]) * k, 3), round(float(h["y"]) * k, 3)
    out["helicopter"] = h
    for key in ("outline", "spawn_points"):
        out[key] = [pt(p) for p in d.get(key, [])]
    for key in ("walls", "doors"):
        out[key] = [seg(w) for w in d.get(key, [])]
    out["labels"] = [{**lb, "x": round(float(lb["x"]) * k, 3), "y": round(float(lb["y"]) * k, 3)} for lb in d.get("labels", [])]
    if d.get("graph"):
        out["graph"] = {"nodes": {n: pt(p) for n, p in d["graph"].get("nodes", {}).items()}, "edges": d["graph"].get("edges", [])}
    if isinstance(d.get("loc"), dict):
        out["loc"] = {**d["loc"], "scale": round(float(d["loc"].get("scale", 1.0)) * k, 6)}
    if isinstance(d.get("stats"), dict):
        s = dict(d["stats"])
        if "area_m2" in s:
            s["area_m2"] = round(float(s["area_m2"]) * k * k, 1)
        if "path_m" in s:
            s["path_m"] = round(float(s["path_m"]) * k, 1)
        s["scale_source"] = "measured by the player"
        s["scale_confidence"] = 1.0
        out["stats"] = s
    return out
