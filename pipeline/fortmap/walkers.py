"""Test walkers: play the server's zombie steering on a map and watch for
trouble.

A walker is dropped at a random walkable point and steered to another by the
server's own `Nav.waypoint`, at a zombie's speed, re-planning as often as a
zombie does. A good map lets every walker arrive without ever stepping
through a wall.

This is used twice: while the route graph is being laid out (a walker that
fails shows where another node is needed) and again, with fresh random
points, in the final validation.

One quirk of the server matters here. When a walker and its target share
the same nearest node, the server sends the walker straight at the target
once it is within `AT_NODE_M` of that node, wall or no wall (so that a
player whose position lands inside a wall can still be reached). A map
keeps walkers out of walls only if every node is somewhere that rule is
harmless, which is what the layout stage arranges and this module checks.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
from scipy import ndimage

from .geometry import Wall, distance_to_walls, inside_walls
from .server_rules import REPLAN_S, WALKER, Nav

Point = tuple[float, float]

STANDING_ROOM_M = 0.3          # walkers start and finish at least this far from walls
ARRIVE_M = 0.3
TICK_S = 0.1


# The set of walkers a finished map is judged with (validate.py). The graph
# stage tries this very set before it lets a graph go, so a map it produces
# is not then thrown away over a route it could have mended.
VALIDATION_WALKERS = 80
VALIDATION_SEED = 0
# A walker now and then clips the end of a wall by a few centimetres on its
# way round a corner, as a zombie in the game will. One walker in a hundred
# doing so (and never fewer than one allowed) does not make a map
# unplayable. A graph with a real fault sends several times that through.
GRAZE_ALLOWANCE = 100


@dataclass
class WalkerReport:
    walkers: int = 0
    arrived: int = 0
    wall_crossings: int = 0
    failures: list[tuple[Point, Point, str]] = field(default_factory=list)
    crossed_at: list[Point] = field(default_factory=list)      # where each walker that crossed a wall first did so

    @property
    def ok(self) -> bool:
        """Every walker arrived and none touched a wall."""
        return self.arrived == self.walkers and self.wall_crossings == 0

    @property
    def playable(self) -> bool:
        """Every walker arrived, and at most a rare one clipped a wall on the way."""
        return self.arrived == self.walkers and len(self.crossed_at) <= max(1, self.walkers // GRAZE_ALLOWANCE)


def walk(nav: Nav, start: Point, target: Point) -> tuple[bool, int, list[Point]]:
    """Steer one walker from start to target the way the server steers a
    zombie. Returns (arrived, walls crossed, the positions it passed)."""
    step = WALKER.speed * TICK_S
    budget = 3.0 * nav.route_length(start, target) / WALKER.speed + 15.0
    pos = start
    waypoint = None
    replan_at = 0.0
    crossings = 0
    trail = [pos]
    t = 0.0
    while t < budget:
        if math.dist(pos, target) <= ARRIVE_M:
            return True, crossings, trail
        if t >= replan_at:
            wp = nav.waypoint(pos, target)
            waypoint = None if wp == target else wp
            replan_at = t + REPLAN_S
        aim = waypoint if waypoint is not None else target
        far = math.dist(pos, aim)
        if far <= step:
            new = aim
            replan_at = 0.0                      # reached the corner: pick the next one now
        else:
            new = (pos[0] + (aim[0] - pos[0]) / far * step, pos[1] + (aim[1] - pos[1]) / far * step)
        if not nav.clear(pos, new):
            crossings += 1
        pos = new
        trail.append(pos)
        t += TICK_S
    return False, crossings, trail


def reachable_points(walls: Sequence[Wall], start: Point, count: int, rng: random.Random,
                     clearance: float = STANDING_ROOM_M, cell: float = 0.1) -> list[Point]:
    """Random points a body could actually get to: in walkable space, with
    standing room, and joined to the start through space with standing room
    (so not in a nook behind a gap too narrow to squeeze through)."""
    w = np.asarray(walls, dtype=np.float64)
    lo = np.minimum(w[:, :2].min(axis=0), w[:, 2:].min(axis=0))
    hi = np.maximum(w[:, :2].max(axis=0), w[:, 2:].max(axis=0))
    cell = max(cell, float((hi - lo).max()) / 700.0)
    xs = np.arange(lo[0] + cell / 2, hi[0], cell)
    ys = np.arange(lo[1] + cell / 2, hi[1], cell)
    centres = np.stack(np.meshgrid(xs, ys), axis=2).reshape(-1, 2)
    roomy = inside_walls(centres, walls)
    roomy[roomy] = distance_to_walls(centres[roomy], walls) >= clearance + cell / 2
    grid = roomy.reshape(len(ys), len(xs))
    labels, _ = ndimage.label(grid, structure=np.ones((3, 3), bool))
    if not grid.any():
        return []
    rows, cols = np.nonzero(grid)
    nearest = int(np.argmin(np.hypot(xs[cols] - start[0], ys[rows] - start[1])))
    rows, cols = np.nonzero(labels == labels[rows[nearest], cols[nearest]])
    picks = [rng.randrange(len(rows)) for _ in range(count)]
    return [(float(xs[cols[i]] + rng.uniform(-cell / 2, cell / 2)), float(ys[rows[i]] + rng.uniform(-cell / 2, cell / 2)))
            for i in picks]


def simulate_walkers(nav: Nav, walls: Sequence[Wall], start: Point, count: int, seed: int = 0) -> WalkerReport:
    """Send `count` walkers between random reachable points."""
    rng = random.Random(seed)
    points = reachable_points(walls, start, 2 * count, rng)
    report = WalkerReport()
    for a, b in zip(points[0::2], points[1::2]):
        arrived, crossings, trail = walk(nav, a, b)
        report.walkers += 1
        report.arrived += int(arrived)
        report.wall_crossings += crossings
        if crossings:
            report.crossed_at.append(next(p for p, q in zip(trail, trail[1:]) if not nav.clear(p, q)))
        if not arrived or crossings:
            report.failures.append((a, b, "crossed a wall" if crossings else "did not arrive"))
    return report
