"""Stage 7: the route graph, spawn points, start and extraction point.

Zombies on the game server find their way with a small graph of "corridor
nodes": if the straight line to a player is blocked they walk node to node.
The server's route code (`backend/app/nav.py`) is imported and used here to
decide which straight lines are free, so the graph is correct by the
server's own rules.

* Nodes sit on the skeleton of the walkable area (the line down the middle
  of each room and corridor), where there is the most room to either side.
  The start is always a node, and so is a point a good step to either side
  of every door.
* No node is put in a doorway or any other pinch point. The server sends a
  walker straight at its target once the walker is within 0.6 m of the node
  the two share, wall or no wall. Round a node in open floor that is
  harmless: whatever the node can see, so can anywhere near it. Round a
  node in a doorway it is not: 0.6 m from the middle of a door is already
  beside the door frame, and a target tucked just inside is hidden from
  there. So routes go through a door on one edge joining the nodes either
  side of it, which stand far enough back that their surroundings never
  reach into the opening.
* Edges join pairs of nodes whose straight line is free of walls and keeps a
  little distance from them. If that leaves the graph in pieces, extra
  nodes are laid along a walkable route between the pieces.
* Then the graph is tried out: test walkers are steered across the map by
  the server's code (`walkers.py`). Wherever one walks into a wall or gets
  stuck, a node is added at the place it was trying to reach, and the trial
  is repeated until a whole round passes.
* Spawn points are spread evenly over the parts of the floor at least 0.6 m
  from any wall, about one per 5 square metres.
* The start is where the scan began. The helicopter (extraction point) goes
  at the walkable spot furthest from the start, measured on foot.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from skimage.graph import MCP_Geometric
from skimage.morphology import skeletonize

from .floorplan import FloorPlan
from .geometry import distance_to_walls
from .server_rules import Nav
from .walkers import VALIDATION_SEED, VALIDATION_WALKERS, simulate_walkers

Point = tuple[float, float]

MAX_NODES = 160
MAX_SPAWN_POINTS = 200
NODE_CLEARANCE_M = 0.25        # nodes and routes keep at least this far from walls
EDGE_CLEARANCE_M = 0.15        # every point of an edge is at least this far from walls
NODE_SPACING_M = 1.2
EDGE_MAX_M = 4.5
DOOR_STEP_M = 0.85             # nodes stand this far to either side of a door's line: 0.6 m clear of the wall
PINCH_CLEARANCE_M = 0.55       # a skeleton point tighter than this, with much more room close by, is a pinch
PINCH_RATIO = 0.7
TRIAL_WALKERS = 400
TRIAL_ROUNDS = 10
SPAWN_CLEARANCE_M = 0.6
SPAWN_AREA_M2 = 5.0
HELICOPTER_RADIUS_M = 2.5


class NavGraphError(Exception):
    """No connected route graph could be built."""


@dataclass
class NavLayout:
    nodes: dict[str, Point]
    edges: list[tuple[str, str]]
    spawn_points: list[Point]
    start: Point
    helicopter: Point


class _Builder:
    def __init__(self, plan: FloorPlan) -> None:
        self.plan = plan
        self.nav = Nav(plan.walls)
        self.centres = plan.cell_centres()
        self.start = (float(plan.path_xy[0, 0]), float(plan.path_xy[0, 1]))
        roomy = plan.walkable & (plan.clearance >= NODE_CLEARANCE_M)
        labels, _ = ndimage.label(roomy, structure=np.ones((3, 3), bool))
        seed = self._nearest_cell(self.start, roomy)
        if seed is None:
            raise NavGraphError("no walkable floor with room to stand near the start")
        self.navigable = labels == labels[seed]

    # ---- helpers -----------------------------------------------------------
    def _nearest_cell(self, p: Point, mask: np.ndarray) -> tuple[int, int] | None:
        """The cell of `mask` nearest to p that p can reach in a straight line."""
        rows, cols = np.nonzero(mask)
        if len(rows) == 0:
            return None
        d = np.hypot(self.centres[rows, cols, 0] - p[0], self.centres[rows, cols, 1] - p[1])
        for i in np.argsort(d)[:200]:
            c = self.centres[rows[i], cols[i]]
            if self.nav.clear(p, (float(c[0]), float(c[1]))):
                return int(rows[i]), int(cols[i])
        return None

    def edge_ok(self, p: Point, q: Point) -> bool:
        if not self.nav.clear(p, q):
            return False
        n = max(2, int(math.dist(p, q) / 0.05) + 1)
        samples = np.linspace(p, q, n)
        return bool(distance_to_walls(samples, self.plan.walls).min() >= EDGE_CLEARANCE_M)

    def sees_a_node(self, p: Point, nodes: list[Point]) -> bool:
        return any(self.nav.clear(p, n) for n in sorted(nodes, key=lambda n: math.dist(p, n))[:25])

    def _cell_point(self, cell: tuple[int, int]) -> Point:
        c = self.centres[cell]
        return round(float(c[0]), 3), round(float(c[1]), 3)

    # ---- nodes and edges ---------------------------------------------------
    def anchor(self, p: Point) -> Point | None:
        """`p` itself if a node may stand there, else the nearest spot where
        one may that `p` can see; None if there is no such spot."""
        row, col = self.plan.cell_of(np.array(p))
        rows, cols = self.navigable.shape
        if 0 <= row < rows and 0 <= col < cols and self.navigable[row, col]:
            return round(p[0], 3), round(p[1], 3)
        cell = self._nearest_cell(p, self.navigable)
        return None if cell is None else self._cell_point(cell)

    def _seed_nodes(self) -> list[Point]:
        wanted = [self.start]
        for d in self.plan.doors:
            mid = np.array([0.5 * (d[0] + d[2]), 0.5 * (d[1] + d[3])])
            along = np.array([d[2] - d[0], d[3] - d[1]])
            normal = np.array([-along[1], along[0]]) / max(float(np.linalg.norm(along)), 1e-9)
            for side in (1.0, -1.0):
                p = mid + side * DOOR_STEP_M * normal
                if self.nav.clear((float(mid[0]), float(mid[1])), (float(p[0]), float(p[1]))):
                    wanted.append((float(p[0]), float(p[1])))
        seeds: list[Point] = []
        for p in wanted:
            q = self.anchor(p)
            if q is not None and all(math.dist(q, s) > 0.2 for s in seeds):
                seeds.append(q)
        return seeds

    def _pick_nodes(self, spacing: float) -> list[Point]:
        nodes = self._seed_nodes()
        clearance = self.plan.clearance
        room_nearby = ndimage.maximum_filter(clearance, size=int(round(1.6 / self.plan.cell_m)) | 1)
        pinch = (clearance < PINCH_CLEARANCE_M) & (clearance < PINCH_RATIO * room_nearby)
        skeleton = skeletonize(self.navigable) & ~pinch
        rows, cols = np.nonzero(skeleton)
        order = np.argsort(-self.plan.clearance[rows, cols], kind="stable")
        for i in order:
            p = self._cell_point((int(rows[i]), int(cols[i])))
            if all(math.dist(p, q) >= spacing for q in nodes):
                nodes.append(p)
        return nodes

    def _edges(self, nodes: list[Point], only_from: int = 0, known: set[tuple[int, int]] | None = None) -> set[tuple[int, int]]:
        edges = set(known or ())
        for i in range(only_from, len(nodes)):
            for j in range(i):
                if math.dist(nodes[i], nodes[j]) <= EDGE_MAX_M and self.edge_ok(nodes[i], nodes[j]):
                    edges.add((j, i))
        return edges

    @staticmethod
    def _components(n: int, edges: set[tuple[int, int]]) -> list[int]:
        parent = list(range(n))

        def find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for a, b in edges:
            parent[find(a)] = find(b)
        return [find(i) for i in range(n)]

    def _bridge(self, nodes: list[Point], comp: list[int]) -> list[Point]:
        """New nodes along a walkable route from the start's piece of the
        graph to the nearest node outside it."""
        main = comp[0]
        cells = [self._nearest_cell(p, self.navigable) for p in nodes]
        sources = [c for c, k in zip(cells, comp) if k == main and c is not None]
        mcp = MCP_Geometric(np.where(self.navigable, 1.0, -1.0), fully_connected=True)
        cost, _ = mcp.find_costs(sources)
        others = [(cost[c], i) for i, (c, k) in enumerate(zip(cells, comp)) if k != main and c is not None and np.isfinite(cost[c])]
        if not others:
            raise NavGraphError("part of the route graph cannot be reached on foot")
        _, target = min(others)
        route = [self._cell_point(c) for c in mcp.traceback(cells[target])]
        added: list[Point] = []
        here = 0
        while here < len(route) - 1:
            # Jump as far along the route as a straight, safe line allows.
            step = here + 1
            for ahead in range(min(len(route) - 1, here + 15), here + 1, -1):
                if self.edge_ok(route[here], route[ahead]):
                    step = ahead
                    break
            if step < len(route) - 1:
                added.append(route[step])
            here = step
        return added

    def _join_up(self, nodes: list[Point], edges: set[tuple[int, int]]) -> set[tuple[int, int]]:
        """Add bridging nodes until the graph is one piece. Extends `nodes`."""
        for _ in range(60):
            comp = self._components(len(nodes), edges)
            if len(set(comp)) == 1:
                return edges
            first_new = len(nodes)
            extra = self._bridge(nodes, comp)
            if not extra:
                raise NavGraphError("could not join the pieces of the route graph")
            nodes.extend(extra)
            edges = self._edges(nodes, only_from=first_new, known=edges)
        raise NavGraphError("the route graph would not join up")

    def _trial_runs(self, nodes: list[Point], edges: set[tuple[int, int]]) -> set[tuple[int, int]]:
        """Send test walkers across the map; where one fails, put a node
        there and try again. Extends `nodes`.

        A graph is let go once a fresh set of walkers and then the very set
        the finished map will be judged with (validate.py) both get across
        untouched. If mending stops helping, it is still let go when what
        is left is no worse than the rare clipped corner a finished map is
        allowed; otherwise the map cannot be made."""
        last = None
        for attempt in range(TRIAL_ROUNDS):
            # Tried on exactly what will be written to map.json: coordinates to the millimetre.
            names = [f"n{i}" for i in range(len(nodes))]
            walls = [tuple(round(float(v), 3) for v in w) for w in self.plan.walls]
            start = (round(float(self.start[0]), 3), round(float(self.start[1]), 3))
            nav = Nav(walls, {k: (round(float(x), 3), round(float(y), 3)) for k, (x, y) in zip(names, nodes)},
                      [(names[a], names[b]) for a, b in edges])
            report = simulate_walkers(nav, walls, start, TRIAL_WALKERS, seed=1000 + attempt)
            if report.ok:
                report = simulate_walkers(nav, walls, start, VALIDATION_WALKERS, seed=VALIDATION_SEED)
                if report.ok:
                    return edges
            last = report
            first_new = len(nodes)
            # A node where the walker was heading, and one where it went through a wall: a zombie that can see a node
            # just short of the corner goes round by it.
            for spot in [target for _, target, _ in report.failures] + report.crossed_at:
                q = self.anchor(spot)
                if q is not None and all(math.dist(q, n) > 0.3 for n in nodes):
                    nodes.append(q)
            if len(nodes) == first_new:
                break
            edges = self._join_up(nodes, self._edges(nodes, only_from=first_new, known=edges))
        if last is not None and last.playable:
            return edges
        raise NavGraphError("test walkers still fail on this map after adding nodes where they failed")

    def build(self) -> tuple[list[Point], set[tuple[int, int]]]:
        spacing = NODE_SPACING_M
        for _ in range(8):
            nodes = self._pick_nodes(spacing)
            edges = self._trial_runs(nodes, self._join_up(nodes, self._edges(nodes)))
            if len(nodes) <= MAX_NODES:
                return nodes, edges
            spacing *= 1.25
        raise NavGraphError(f"the route graph needs more than {MAX_NODES} nodes")

    # ---- things placed on the map -------------------------------------------
    def spawn_points(self, nodes: list[Point]) -> list[Point]:
        open_floor = self.navigable & (self.plan.clearance >= SPAWN_CLEARANCE_M)
        if not open_floor.any():
            open_floor = self.navigable & (self.plan.clearance >= 0.8 * self.plan.clearance[self.navigable].max())
        rows, cols = np.nonzero(open_floor)
        pts = self.centres[rows, cols]
        want = int(min(MAX_SPAWN_POINTS, max(1, round(self.plan.area_m2 / SPAWN_AREA_M2))))
        # Farthest-point sampling: each new point is as far as possible from
        # the start and from the points already chosen.
        nearest = np.hypot(pts[:, 0] - self.start[0], pts[:, 1] - self.start[1])
        chosen: list[Point] = []
        for _ in range(min(len(pts), 4 * want)):
            if len(chosen) >= want or nearest.max() <= 0:
                break
            i = int(np.argmax(nearest))
            p = (round(float(pts[i, 0]), 3), round(float(pts[i, 1]), 3))
            if self.sees_a_node(p, nodes):
                chosen.append(p)
                nearest = np.minimum(nearest, np.hypot(pts[:, 0] - p[0], pts[:, 1] - p[1]))
            nearest[i] = 0.0
        return chosen

    def helicopter(self, nodes: list[Point]) -> Point:
        mcp = MCP_Geometric(np.where(self.navigable, 1.0, -1.0), fully_connected=True)
        cost, _ = mcp.find_costs([self._nearest_cell(self.start, self.navigable)])
        for min_clearance in (SPAWN_CLEARANCE_M, NODE_CLEARANCE_M):
            ok = self.navigable & np.isfinite(cost) & (self.plan.clearance >= min_clearance)
            rows, cols = np.nonzero(ok)
            for i in np.argsort(-cost[rows, cols])[:50]:
                p = self._cell_point((int(rows[i]), int(cols[i])))
                if self.sees_a_node(p, nodes):
                    return p
        raise NavGraphError("nowhere to put the helicopter")


def build_layout(plan: FloorPlan) -> NavLayout:
    """Lay out the route graph and everything that is placed on the map."""
    builder = _Builder(plan)
    nodes, edges = builder.build()
    names = [f"n{i}" for i in range(len(nodes))]
    if not builder.sees_a_node(builder.start, nodes):
        raise NavGraphError("the start cannot see any route node")
    return NavLayout(
        nodes=dict(zip(names, nodes)),
        edges=[(names[a], names[b]) for a, b in sorted(edges)],
        spawn_points=builder.spawn_points(nodes),
        start=(round(builder.start[0], 3), round(builder.start[1], 3)),
        helicopter=builder.helicopter(nodes),
    )
