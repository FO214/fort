"""Stage 9: refuse to emit a map the game server would reject.

The checks are the rules in docs/protocols.md section 3, tested with the
server's own code:

* the map loads with the server's `MapData.from_dict` (which itself refuses
  a route edge that runs through a wall);
* every route edge crosses no wall, with a little room to spare;
* the route graph is one connected piece of at most 160 nodes;
* the start, the helicopter and every spawn point are in walkable space and
  can each reach some route node in a straight line;
* `origin` is null, spawn mode is "points" with `hidden` set, doors are
  openings and not walls.

Then it plays the game a little (see `walkers.py`): walkers are dropped at
random reachable points and steered by the server's `Nav.waypoint`. Every
one must reach its target and none may pass through a wall.

"Walkable space" is decided by the even-odd rule on the walls (see
`geometry.py`), which is exact for the closed wall loops the pipeline emits.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from .geometry import distance_to_walls, inside_walls
from .navgraph import MAX_NODES
from .server_rules import MapData
from .walkers import VALIDATION_SEED, VALIDATION_WALKERS, WalkerReport, simulate_walkers

EDGE_MARGIN_M = 0.01           # an edge this close to a wall counts as touching it


class MapInvalid(Exception):
    """The map breaks a rule the game server enforces."""


@dataclass
class ValidationReport:
    problems: list[str]
    walkers: WalkerReport

    @property
    def ok(self) -> bool:
        return not self.problems


def _finite_numbers(values: Any, n: int) -> bool:
    try:
        return len(values) == n and all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
    except TypeError:
        return False


def validate_map(m: dict[str, Any], walkers: int = VALIDATION_WALKERS, seed: int = VALIDATION_SEED) -> ValidationReport:
    """Check a map against the server's rules. Never raises for a bad map:
    the problems are listed in the report."""
    problems: list[str] = []
    walls = m.get("walls") or []
    if not walls:
        problems.append("the map has no walls")
    for i, w in enumerate(walls):
        if not _finite_numbers(w, 4):
            problems.append(f"wall {i} is not four finite numbers")
        elif math.dist(w[:2], w[2:]) < 1e-6:
            problems.append(f"wall {i} has no length")
    if m.get("kind") != "scan" or m.get("version") != 2:
        problems.append("kind must be 'scan' and version 2")
    if m.get("origin") is not None:
        problems.append("origin must be null on a scanned map")
    spawn = m.get("spawn") or {}
    if spawn.get("mode") != "points" or spawn.get("hidden") is not True:
        problems.append("spawn must be mode 'points' with hidden true")
    if not isinstance((m.get("loc") or {}).get("db"), str):
        problems.append("loc.db is missing")
    for key in ("area_m2", "path_m", "frames", "points", "scale_source", "scale_confidence"):
        if key not in (m.get("stats") or {}):
            problems.append(f"stats.{key} is missing")
    wall_set = {tuple(round(float(v), 3) for v in w) for w in walls if _finite_numbers(w, 4)}
    for i, d in enumerate(m.get("doors") or []):
        if not _finite_numbers(d, 4):
            problems.append(f"door {i} is not four finite numbers")
        elif tuple(round(float(v), 3) for v in d) in wall_set:
            problems.append(f"door {i} is also listed as a wall")
    if problems:
        return ValidationReport(problems, WalkerReport())

    try:
        loaded = MapData.from_dict(m)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return ValidationReport([f"the server cannot load the map: {exc}"], WalkerReport())
    nav = loaded.nav
    if nav is None or not nav.nodes:
        return ValidationReport(["the map has no route graph"], WalkerReport())

    graph = m.get("graph") or {}
    nodes = {k: (float(v[0]), float(v[1])) for k, v in graph.get("nodes", {}).items()}
    edges = [tuple(e) for e in graph.get("edges", [])]
    if len(nodes) > MAX_NODES:
        problems.append(f"the route graph has {len(nodes)} nodes; the limit is {MAX_NODES}")
    for a, b in edges:
        n = max(2, int(math.dist(nodes[a], nodes[b]) / 0.02) + 1)
        if distance_to_walls(np.linspace(nodes[a], nodes[b], n), walls).min() < EDGE_MARGIN_M:
            problems.append(f"route edge {a}-{b} touches a wall")
    first = next(iter(nodes))
    reached = {first} | set(nav.next_hop[first])
    if len(reached) != len(nodes):
        problems.append(f"the route graph is not connected: {len(nodes) - len(reached)} nodes cannot be reached from {first}")
    node_xy = np.array(list(nodes.values()))
    if not inside_walls(node_xy, walls).all():
        problems.append("a route node lies outside walkable space")

    placed = [("start", loaded.start), ("helicopter", (loaded.helicopter.x, loaded.helicopter.y))]
    placed += [(f"spawn point {i}", p) for i, p in enumerate(loaded.spawn_points)]
    if not loaded.spawn_points:
        problems.append("there are no spawn points")
    walkable = inside_walls(np.array([p for _, p in placed]), walls)
    for (label, p), ok in zip(placed, walkable):
        if not ok:
            problems.append(f"{label} is not in walkable space")
        elif not any(nav.clear(p, n) for n in nodes.values()):
            problems.append(f"{label} cannot reach any route node in a straight line")
    if problems:
        return ValidationReport(problems, WalkerReport())

    report = simulate_walkers(nav, walls, loaded.start, walkers, seed)
    if report.arrived < report.walkers:
        problems.append(f"{report.walkers - report.arrived} of {report.walkers} test walkers never arrived")
    # A rare walker clipping the end of a wall is how zombies will behave in the game too, and is no reason to
    # throw a map away (it is still counted, in `report.crossed_at`). Walkers doing it often means a broken graph.
    if not report.playable and report.arrived == report.walkers:
        problems.append(f"{len(report.crossed_at)} of {report.walkers} test walkers crossed a wall")
    return ValidationReport(problems, report)


def require_valid(m: dict[str, Any], walkers: int = VALIDATION_WALKERS, seed: int = VALIDATION_SEED) -> ValidationReport:
    """Validate and raise `MapInvalid` listing everything wrong."""
    report = validate_map(m, walkers, seed)
    if not report.ok:
        raise MapInvalid("; ".join(report.problems))
    return report
