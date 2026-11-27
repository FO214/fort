"""Stage 6: trace the floor plan by casting rays.

Seen from above, every 3D point a camera observed tells us two things: there
is something solid where the point is, and there was nothing in the way
between the camera and the point (or the camera could not have seen it).

So lay a grid over the floor (cells of about 10 cm) and, for every camera
and every point it saw at wall height, walk the grid along the line between
them: the cells on the way are "seen free", the cell at the end is "hit".
Only points between about 0.3 m and 1.9 m above the floor are used, so the
floor and ceiling do not count as obstacles and door lintels do not close
doorways.

Walkable space is what was seen free and never hit, tidied up, plus a strip
along the camera path itself (the person demonstrably walked there). Only
the connected piece that contains the path is kept.

Walls are the edge of that region, traced, straightened and simplified into
segments. Because the map frame was turned to line up with the building,
edges that are nearly along an axis are snapped exactly onto it.

Doors are gaps in a wall: places where a wall stops and the same line
continues as wall again less than about 1.3 m further on, with open space on
both sides of the gap. The gap between a table and a wall is not a door, so
small free-standing blobs (furniture) are left out of the search.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy import ndimage
from skimage import measure

from .geometry import Wall, distance_to_walls, inside_walls, polygon_area, ray_hit_distance
from .level import BAND_M, Levelled
from .sfm import SfmResult

CELL_M = 0.1
MAX_RAY_M = 10.0               # ignore sightings from further than this: too imprecise
PATH_HALF_WIDTH_M = 0.35       # this close to the camera path is walkable by definition
MIN_POINTS_HIT = 3             # points in one cell before it counts as solid
MIN_FREE_SAMPLES = 4           # ray samples through a cell before it counts as seen free
SIMPLIFY_M = 0.12              # walls are straightened to within this
SNAP_DEG = 8.0                 # edges this close to an axis are put exactly on it
DOOR_MIN_M, DOOR_MAX_M = 0.55, 1.3
MAX_GRID_CELLS = 700           # per side; larger scans get a coarser grid


class FloorPlanError(Exception):
    """No sensible walkable area could be traced."""


@dataclass
class FloorPlan:
    cell_m: float
    origin: np.ndarray            # (2,) map position of the grid's lower-left corner
    walkable: np.ndarray          # (rows, cols) bool; row index grows with y
    clearance: np.ndarray         # (rows, cols) metres from each cell centre to the nearest wall
    walls: list[Wall]
    polygons: list[np.ndarray]    # closed wall loops, walkable space on the left of each edge
    outline: list[tuple[float, float]]
    doors: list[Wall]
    path_xy: np.ndarray           # (k, 2) camera positions in walking order
    area_m2: float

    def cell_centres(self) -> np.ndarray:
        """(rows, cols, 2) map position of every cell centre."""
        rows, cols = self.walkable.shape
        xs = self.origin[0] + (np.arange(cols) + 0.5) * self.cell_m
        ys = self.origin[1] + (np.arange(rows) + 0.5) * self.cell_m
        return np.stack(np.meshgrid(xs, ys), axis=2)

    def cell_of(self, xy: np.ndarray) -> tuple[int, int]:
        """(row, col) of the cell containing a map position."""
        col = int(np.floor((xy[0] - self.origin[0]) / self.cell_m))
        row = int(np.floor((xy[1] - self.origin[1]) / self.cell_m))
        return row, col


def _cells(xy: np.ndarray, origin: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray]:
    col = np.floor((xy[..., 0] - origin[0]) / cell).astype(np.int64)
    row = np.floor((xy[..., 1] - origin[1]) / cell).astype(np.int64)
    return row, col


def cast_rays(cams: np.ndarray, hits: np.ndarray, shape: tuple[int, int], origin: np.ndarray, cell: float,
              chunk: int = 20000) -> np.ndarray:
    """Count, per cell, the samples of camera-to-point rays passing through.
    Each ray stops three quarters of a cell short of its end so that it does
    not mark the cell of the surface it landed on."""
    rows, cols = shape
    counts = np.zeros(rows * cols, np.int64)
    step = cell / 2.0
    delta = hits - cams
    length = np.linalg.norm(delta, axis=1)
    keep = (length > cell) & (length <= MAX_RAY_M)
    cams, delta, length = cams[keep], delta[keep], length[keep]
    for start in range(0, len(cams), chunk):
        c = cams[start:start + chunk]
        d = delta[start:start + chunk]
        n = length[start:start + chunk]
        t = np.arange(0.0, float(n.max()), step)
        pos = c[:, None, :] + (d / n[:, None])[:, None, :] * t[None, :, None]
        valid = t[None, :] < (n[:, None] - 0.75 * cell)
        r, k = _cells(pos, origin, cell)
        valid &= (r >= 0) & (r < rows) & (k >= 0) & (k < cols)
        counts += np.bincount((r * cols + k)[valid], minlength=rows * cols)
    return counts.reshape(shape)


def _path_strip(path_xy: np.ndarray, shape: tuple[int, int], origin: np.ndarray, cell: float) -> np.ndarray:
    """Cells within PATH_HALF_WIDTH_M of the camera path."""
    canvas = np.zeros(shape, np.uint8)
    px = np.round((path_xy - origin) / cell - 0.5).astype(np.int32)
    thickness = max(1, int(round(2 * PATH_HALF_WIDTH_M / cell)))
    for a, b in zip(px[:-1], px[1:]):
        if np.linalg.norm((b - a) * cell) < 2.5:           # do not bridge a gap in the path
            cv2.line(canvas, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), 1, thickness)
    for p in px:
        cv2.circle(canvas, (int(p[0]), int(p[1])), thickness // 2, 1, -1)
    return canvas.astype(bool)


def _fill_small_holes(mask: np.ndarray, max_cells: int) -> np.ndarray:
    holes, n = ndimage.label(~mask)
    if n == 0:
        return mask
    sizes = np.bincount(holes.ravel())
    edge = np.unique(np.concatenate([holes[0], holes[-1], holes[:, 0], holes[:, -1]]))
    small = sizes <= max_cells
    small[0] = False
    small[edge] = False
    return mask | small[holes]


def _fill_unseen_pockets(mask: np.ndarray, solid: np.ndarray) -> np.ndarray:
    """Fill holes in the walkable area that nothing solid explains. A real
    obstacle shows up as hits along its edge; a pocket the rays simply never
    crossed (the far side of a table, a patch nobody looked at) has no such
    edge and is taken to be floor."""
    holes, n = ndimage.label(~mask)
    if n == 0:
        return mask
    touches_edge = np.zeros(n + 1, bool)
    touches_edge[np.unique(np.concatenate([holes[0], holes[-1], holes[:, 0], holes[:, -1]]))] = True
    rim = (~mask) & ndimage.binary_dilation(mask, structure=np.ones((3, 3), bool))
    rim_cells = np.bincount(holes[rim], minlength=n + 1)
    rim_solid = np.bincount(holes[rim & solid], minlength=n + 1)
    fill = (~touches_edge) & (rim_solid < 0.3 * np.maximum(rim_cells, 1))
    fill[0] = False
    return mask | fill[holes]


def _snap_to_axes(poly: np.ndarray) -> np.ndarray:
    """Put nearly horizontal and nearly vertical edges exactly on their axis.
    Each such edge is moved to its own average position; a corner between a
    horizontal and a vertical edge lands where the two lines meet."""
    n = len(poly)
    nxt = np.roll(poly, -1, axis=0)
    d = nxt - poly
    length = np.linalg.norm(d, axis=1)
    tol = np.sin(np.radians(SNAP_DEG))
    horizontal = (np.abs(d[:, 1]) <= tol * length) & (length >= 0.25)
    vertical = (np.abs(d[:, 0]) <= tol * length) & (length >= 0.25)
    out = poly.copy()
    for i in range(n):
        j = (i + 1) % n
        if horizontal[i]:
            out[i, 1] = out[j, 1] = 0.5 * (poly[i, 1] + poly[j, 1])
    for i in range(n):
        j = (i + 1) % n
        if vertical[i]:
            out[i, 0] = out[j, 0] = 0.5 * (poly[i, 0] + poly[j, 0])
    # A vertex shared by two horizontal (or two vertical) edges was written
    # twice; take the longer edge's value so long walls stay put.
    for i in range(n):
        p = (i - 1) % n
        if horizontal[i] and horizontal[p]:
            long_edge = i if length[i] >= length[p] else p
            out[i, 1] = 0.5 * (poly[long_edge, 1] + poly[(long_edge + 1) % n, 1])
        if vertical[i] and vertical[p]:
            long_edge = i if length[i] >= length[p] else p
            out[i, 0] = 0.5 * (poly[long_edge, 0] + poly[(long_edge + 1) % n, 0])
    return out


def _drop_redundant(poly: np.ndarray) -> np.ndarray:
    """Remove repeated vertices and vertices in the middle of a straight run."""
    changed = True
    while changed and len(poly) > 3:
        changed = False
        prev = np.roll(poly, 1, axis=0)
        nxt = np.roll(poly, -1, axis=0)
        a = poly - prev
        b = nxt - poly
        cross = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        la = np.linalg.norm(a, axis=1)
        lb = np.linalg.norm(b, axis=1)
        straight = (la < 1e-6) | ((cross <= 1e-6 * np.maximum(la * lb, 1e-12)) & ((a * b).sum(axis=1) > 0))
        if straight.any():
            poly = poly[~straight]
            changed = True
    return poly


def trace_polygons(mask: np.ndarray, origin: np.ndarray, cell: float) -> list[np.ndarray]:
    """Edges of a walkable mask as simplified closed loops in map metres."""
    padded = np.pad(mask, 1).astype(np.float32)
    polygons: list[np.ndarray] = []
    for contour in measure.find_contours(padded, 0.5):
        xy = np.stack([origin[0] + (contour[:, 1] - 1 + 0.5) * cell, origin[1] + (contour[:, 0] - 1 + 0.5) * cell], axis=1)
        simple = cv2.approxPolyDP(xy[:-1].astype(np.float32).reshape(-1, 1, 2), SIMPLIFY_M, True).reshape(-1, 2)
        if len(simple) < 3:
            continue
        poly = _drop_redundant(_snap_to_axes(simple.astype(np.float64)))
        if len(poly) >= 3 and abs(polygon_area(poly)) >= 0.05:
            polygons.append(np.round(poly, 3))
    return polygons


def polygons_to_walls(polygons: list[np.ndarray]) -> list[Wall]:
    walls: list[Wall] = []
    for poly in polygons:
        for a, b in zip(poly, np.roll(poly, -1, axis=0)):
            if np.linalg.norm(b - a) > 1e-6:
                walls.append((float(a[0]), float(a[1]), float(b[0]), float(b[1])))
    return walls


def _orient(polygons: list[np.ndarray], walls: list[Wall]) -> list[np.ndarray]:
    """Order each loop so that walkable space lies on the left of every edge."""
    out = []
    for poly in polygons:
        lengths = np.linalg.norm(np.roll(poly, -1, axis=0) - poly, axis=1)
        i = int(np.argmax(lengths))
        a, b = poly[i], poly[(i + 1) % len(poly)]
        left = np.array([-(b - a)[1], (b - a)[0]]) / lengths[i]
        probe = 0.5 * (a + b) + 0.03 * left
        out.append(poly if inside_walls(probe[None, :], walls)[0] else poly[::-1].copy())
    return out


def _is_furniture(poly: np.ndarray) -> bool:
    """A small, chunky island in the walkable area: a table or a pillar, as
    opposed to a stretch of wall (long, or thin)."""
    extent = np.sort(np.ptp(poly, axis=0))
    return polygon_area(poly) < 0 and extent[0] > 0.45 and extent[1] < 2.5


def find_doors(polygons: list[np.ndarray]) -> list[Wall]:
    """Gaps in walls. At every corner that sticks out into walkable space,
    carry on in the direction each wall face was going: if that line meets
    wall again within a door's width, and there is open floor on both sides
    of the gap, it is a door. `polygons` must be oriented with walkable
    space on the left, so that islands run clockwise."""
    walls = polygons_to_walls(polygons)
    wall_array = np.asarray(walls)
    owner = np.array([i for i, poly in enumerate(polygons)
                      for a, b in zip(poly, np.roll(poly, -1, axis=0)) if np.linalg.norm(b - a) > 1e-6])
    furniture = [_is_furniture(poly) for poly in polygons]

    def struck(point: np.ndarray) -> int:
        """Which loop owns the wall at `point`."""
        a = wall_array[:, :2]
        ab = wall_array[:, 2:] - a
        t = np.clip(((point - a) * ab).sum(axis=1) / np.maximum((ab ** 2).sum(axis=1), 1e-12), 0.0, 1.0)
        return int(owner[np.argmin(np.linalg.norm(a + t[:, None] * ab - point, axis=1))])

    candidates: list[tuple[np.ndarray, np.ndarray]] = []
    for index, poly in enumerate(polygons):
        if furniture[index]:
            continue
        n = len(poly)
        for i in range(n):
            prev, here, nxt = poly[(i - 1) % n], poly[i], poly[(i + 1) % n]
            a = here - prev
            b = nxt - here
            if a[0] * b[1] - a[1] * b[0] >= -1e-9:           # not a corner poking into the room
                continue
            for d in (a / np.linalg.norm(a), -b / np.linalg.norm(b)):
                reach = ray_hit_distance(here + 0.02 * d, d, walls) + 0.02
                if not (DOOR_MIN_M <= reach <= DOOR_MAX_M):
                    continue
                end = here + reach * d
                mid = 0.5 * (here + end)
                normal = np.array([-d[1], d[0]])
                depth = [ray_hit_distance(mid, s * normal, walls) for s in (1.0, -1.0)]
                if min(depth) < 0.65:
                    continue
                # A step through the gap on either side, the room must be
                # wider than the gap; otherwise this is a corridor, not a door.
                widths = [ray_hit_distance(mid + s * 0.6 * normal, d, walls) + ray_hit_distance(mid + s * 0.6 * normal, -d, walls)
                          for s in (1.0, -1.0)]
                if min(widths) >= reach + 0.3 and not furniture[struck(end)]:
                    candidates.append((here, end))
    # The two faces of one wall each produce a candidate for the same door.
    doors: list[Wall] = []
    used = [False] * len(candidates)
    for i, (a0, a1) in enumerate(candidates):
        if used[i]:
            continue
        group = [(a0, a1)]
        used[i] = True
        da = (a1 - a0) / np.linalg.norm(a1 - a0)
        for j in range(i + 1, len(candidates)):
            b0, b1 = candidates[j]
            db = (b1 - b0) / np.linalg.norm(b1 - b0)
            if not used[j] and abs(float(da @ db)) > 0.9 and np.linalg.norm(0.5 * (a0 + a1) - 0.5 * (b0 + b1)) < 0.45:
                group.append((b0, b1) if da @ db > 0 else (b1, b0))
                used[j] = True
        p0 = np.mean([g[0] for g in group], axis=0)
        p1 = np.mean([g[1] for g in group], axis=0)
        for axis in (0, 1):                               # a door in a wall along an axis is drawn along it
            if abs(p1[axis] - p0[axis]) < 0.15 * np.linalg.norm(p1 - p0):
                p0[axis] = p1[axis] = 0.5 * (p0[axis] + p1[axis])
        doors.append((round(float(p0[0]), 3), round(float(p0[1]), 3), round(float(p1[0]), 3), round(float(p1[1]), 3)))
    return doors


def build_floorplan(lev: Levelled, sfm: SfmResult) -> FloorPlan:
    """Trace walkable space, walls and doors from the levelled model."""
    order = np.flatnonzero(lev.registered)
    path_xy = lev.centres[order][:, :2]
    tracks = sfm.track_lengths()
    good = (tracks >= 3) & (sfm.point_error <= 2.0)
    in_band = good & (lev.points[:, 2] > BAND_M[0]) & (lev.points[:, 2] < BAND_M[1])
    if in_band.sum() < 100:
        raise FloorPlanError("too few points at wall height to trace a floor plan")
    band_xy = lev.points[in_band][:, :2]

    lo = np.minimum(np.percentile(band_xy, 0.5, axis=0), path_xy.min(axis=0)) - 1.0
    hi = np.maximum(np.percentile(band_xy, 99.5, axis=0), path_xy.max(axis=0)) + 1.0
    cell = max(CELL_M, float((hi - lo).max()) / MAX_GRID_CELLS)
    cols, rows = (np.ceil((hi - lo) / cell).astype(int) + 1).tolist()
    shape = (rows, cols)

    r, c = _cells(band_xy, lo, cell)
    inside = (r >= 0) & (r < rows) & (c >= 0) & (c < cols)
    hit_count = np.bincount((r * cols + c)[inside], minlength=rows * cols).reshape(shape)
    solid = ndimage.binary_closing(hit_count >= MIN_POINTS_HIT, structure=np.ones((3, 3), bool))

    seen = in_band[sfm.obs_point] & lev.registered[sfm.obs_frame]
    cams = lev.centres[sfm.obs_frame[seen]][:, :2]
    ends = lev.points[sfm.obs_point[seen]][:, :2]
    free = cast_rays(cams, ends, shape, lo, cell) >= MIN_FREE_SAMPLES

    # Opening with a 5 x 5 block drops anything narrower than half a metre:
    # slivers between furniture, and gaps nobody could squeeze through.
    walk = free & ~solid
    walk = ndimage.binary_opening(walk, structure=np.ones((5, 5), bool))
    walk |= _path_strip(path_xy, shape, lo, cell)
    walk = _fill_small_holes(walk, max_cells=int(0.15 / cell ** 2))
    labels, _ = ndimage.label(walk)
    pr, pc = _cells(path_xy, lo, cell)
    on_path = labels[np.clip(pr, 0, rows - 1), np.clip(pc, 0, cols - 1)]
    on_path = on_path[on_path > 0]
    if len(on_path) == 0:
        raise FloorPlanError("the camera path does not lie in any walkable area")
    walk = labels == np.bincount(on_path).argmax()
    walk = _fill_small_holes(walk, max_cells=int(0.15 / cell ** 2))
    walk = _fill_unseen_pockets(walk, solid)

    polygons = trace_polygons(walk, lo, cell)
    if not polygons:
        raise FloorPlanError("the walkable area has no traceable edge")
    walls = polygons_to_walls(polygons)
    polygons = _orient(polygons, walls)

    # Rebuild the grid from the final walls so that everything downstream
    # agrees exactly with what the game server will be given.
    plan = FloorPlan(cell_m=cell, origin=lo, walkable=np.zeros(shape, bool), clearance=np.zeros(shape, np.float32),
                     walls=walls, polygons=polygons, outline=[], doors=[], path_xy=path_xy, area_m2=0.0)
    centres = plan.cell_centres().reshape(-1, 2)
    plan.walkable = inside_walls(centres, walls).reshape(shape)
    clearance = np.zeros(rows * cols, np.float32)
    flat = plan.walkable.ravel()
    clearance[flat] = distance_to_walls(centres[flat], walls)
    plan.clearance = clearance.reshape(shape)
    plan.area_m2 = float(sum(polygon_area(p) for p in polygons))
    outer = max(polygons, key=lambda p: abs(polygon_area(p)))
    plan.outline = [(float(x), float(y)) for x, y in outer]
    plan.doors = find_doors(polygons)
    return plan
