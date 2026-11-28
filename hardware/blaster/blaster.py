"""
FortIRL blaster, version 0.6 (rifle): every printed part, as parametric CAD.

    python blaster.py            writes print/*.stl (ready to slice), assembly/*.stl (for pictures),
                                 blaster.step (for editing in real CAD) and report.json

A rifle layout: a full stock, a receiver with the grip, trigger and magazine,
a handguard, and a round barrel shroud with an orange muzzle. About 620 mm.
A folding stand (two thin legs, like a bipod) slides onto a rail under the
front of the barrel, so the gun can be stood on a table on that and the foot
of its grip. The legs fold back flat under the barrel for carrying.

Axes: X runs along the barrel (0 at the butt), Y is up, Z is across the gun.
The body is a clamshell: side A is z >= 0, side B is z <= 0, and each side is
cut into three along its length so every piece fits a 220 x 220 mm bed. The
two sides are cut at different places, so the pieces overlap like bricks and
the screws in the overlaps tie one section to the next.

The body is not a flat slab. It is built from masses of different thickness
(stock 30 mm, receiver and handguard 36, magazine well 41, trigger guard 14),
with bevelled steps between them, raised plates and bosses, sunk slots, and a
grip that is an oval in section with finger grooves.

That is possible because each body piece prints with its INSIDE face (the
flat face where the two sides meet) on the bed and its outside facing up.
Seen that way the outside is a landscape that only ever rises from the bed,
so it needs no supports, whatever its shape. The price is inside: the pockets
open onto the bed, so their far walls are bridges. The longest is 40 mm (the
magazine well). The round parts and the magazine print standing up.

All dimensions in millimetres.
"""
import bisect
import json
import math
import os

import cadquery as cq
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))

# ------------------------------------------------------------------ numbers

# Half the gun's width, by region.
T_STOCK = 15.0
T_PAD = 17.5         # butt pad
T_COMB = 17.0        # cheek rest
T_BODY = 18.0        # receiver and handguard: the same as the barrel shroud's radius, so they run flush
T_WELL = 20.5        # the block round the magazine well
T_GUARD = 7.0        # trigger guard
ENGRAVE = 1.1        # how deep fine marks are cut

SPLITS_A = (145.0, 322.0)      # where side A is cut: just behind the receiver's step, and just ahead of the magazine block
SPLITS_B = (133.0, 338.0)      # where side B is cut
BODY_TOP = 54.0
RAIL_TOP = 60.0
RAIL_HALF = 8.0
RAIL_X = (176.0, 440.0)
BODY_END = 470.0     # the front of the handguard
SHROUD_END = 600.0
OVERALL = 620.0

SCREW_CLEAR = 3.4    # an M3 screw passes freely
SCREW_PILOT = 2.8    # an M3 screw cuts its own thread in the plastic
HEAD_D = 6.4

MAGNET_D, MAGNET_DEEP = 3.2, 2.2          # for 3 x 2 mm disc magnets, pressed in. Small on purpose: kinder to the phone's compass
# A TO-92 Hall switch: 4.1 wide, 3.2 tall, 1.6 thick, legs out of one end.
HALL_W, HALL_H, HALL_T = 4.6, 3.6, 1.9

RX = 74.0                                 # where the receiver's insides are measured from
PIVOT = (170.0 + RX, 8.0)                 # the trigger turns on an M3 screw here
REST_DEG, PULL_DEG = 4.0, -19.0           # trigger angle at rest and fully pulled
TRIGGER_SLOT = 4.5                        # half the width of the slot the trigger lives in (the trigger is 8 thick)
MAG_TRAVEL = 12.0                         # how far the magazine is slapped up
MAG_PIN = (224.0 + RX, 4.0)               # the screw that stops it falling out
MAG_SLOT = (204 + RX, 244 + RX, 30, 8.9)  # magazine well: x0, x1, top, half width
MAG_HALF = 8.0                            # half the magazine's thickness where it slides in the well

BARREL_Y = 31.0
TENON_R = 11.0                            # the part of the shroud that sits inside the handguard
SHROUD_R = 18.0
SOCKET_X = (432.0, 472.0)
RIB_X = (448.0, 454.0)                    # a rib in the socket and a groove in the tenon: it cannot pull out

BAY = (338, 424, 20, 42, 7)               # electronics bay: x0, x1, y0, y1, half width
POST = (404.0, 32.0)                      # a post through the bay, for a screw
CABLE_SLOT = (409, 415)                   # ahead of the phone mount and past the bay's screw post: the board sits at the
                                          # back of the bay, so its plug and cable get a long, gentle run to here

# ---- the stand: a dovetail rail under the front of the barrel shroud, and a foot that slides onto it from the muzzle end.
# Seen from the front the rail is a neck with a dovetail below it: the neck is long enough that the stand's jaws pass
# under the muzzle cap, which is wider than the shroud.
RAIL_NECK = 4.0                           # half the neck's width
RAIL_NECK_Y = 8.5                         # where the neck ends and the dovetail begins
RAIL_FLOOR_Y = 3.5                        # the rail's underside
RAIL_FLARE = (RAIL_NECK_Y - RAIL_FLOOR_Y) / math.tan(math.radians(60))    # how much wider each side is at the bottom
STAND_RAIL_X = (550.0, 574.0)             # the rail at full section. Ahead of that its end slopes up to the shroud at 45 degrees
STAND_X = (552.0, 590.0)                  # the stand's head, pushed home. Its front 4 mm sit under the muzzle cap
STAND_FIT = 0.3                           # the gap between rail and slot, each side and underneath
HEAD_BOTTOM = -3.0                        # the underside of the head
STAND_SPLAY = 20.0                        # each leg leans out this far, seen from the front
STAND_RAKE = 8.0                          # and forward this far, seen from the side: the gun's weight then holds it open
HINGE = (584.5, 4.0, 10.0)                # where a leg's pivot screw meets the side of the head (the other leg: -z)
PIN_R = 6.0                               # a second screw this far behind the pivot rides in a curved slot in the leg
LEG_T = 6.0                               # how thick a leg is
LEG_W = 8.0                               # how wide
LEG_BACK = 9.8                            # the leg's back edge, behind the pivot. Folded, it is the edge next to the barrel
LEG_GAP = 0.15                            # between a leg and the side of the head
CLICK = 0.8                               # how far the tooth on the leg's spring finger reaches into the pin's path
FINGER_T, FINGER_LEN = 1.6, 10.0          # the spring finger: its thickness, and its length from tooth to root
KEEPER_X = (484.0, 494.0)                 # two fins under the barrel that the folded legs clip onto
FINGER_TOP = 0.7                          # how far above the pivot the leg's back edge reaches. Folded, this end points at the muzzle
MUZZLE_BACK = 586.0                       # where the muzzle cap begins
HOOK_R = 7.4                              # the top back corner of a leg stays this close to its pivot
HEAD_SUNK = 1.8                           # how deep the screw heads sit in the leg (button heads: 1.65 mm tall, 5.7 across)
KEEP_GAP, KEEP_BITE = 0.35, 0.8           # room between fin and leg, and how far the fin's ridge reaches past the leg's face
CATCH_X = 556.0                           # a groove across the rail's underside that the stand's spring leaf clicks into
CATCH_DEEP, CATCH_BITE = 0.85, 0.65       # how deep the groove is, and how far the leaf's bump reaches into it
LEAF_X = (552.0, 562.0)                   # the spring leaf: a strip of the slot's floor, held at one side only
LEAF_T = 1.1
KEY_Y = (-1.5, 3.5)                       # a bar across the back of the socket (heights from the barrel's axis) and a slot
KEY_LEN = 7.0                             # across the shroud's root: with a stand hung on it the shroud must not turn

# ---- the outside, from the side. Each mass is a shape drawn in X and Y and given a thickness.
STOCK = [(0, 46), (0, -28), (8, -36), (34, -36), (40, -28), (48, -21.65), (170, 18), (170, 54),
         (150, 54), (142, 46), (124, 46), (118, 50), (46, 50), (40, 46)]
STOCK_HOLE = [(24, 34), (126, 35.92), (126, 16.72), (24, -16)]                  # the skeleton stock
PAD = [(0, 46), (0, -28), (8, -36), (13, -36), (13, 46)]
COMB = [(48, 50), (116, 50), (120, 46.5), (120, 38.3), (44, 36.9), (44, 46.2)]
RECEIVER = [(146, 10.2), (170, 18), (178, 0), (182, -4), (274, -4), (274, -12), (322, -12), (322, 2), (326, 6),
            (340, 6), (340, 54), (150, 54), (146, 50)]
WELL_BLOCK = [(276, -12), (321, -12), (321, 24), (317, 28), (280, 28), (276, 24)]
HANDGUARD = [(336, 6), (340, 6), (348, 9.5), (366, 9.5), (374, 6), (380, 6), (388, 9.5), (406, 9.5), (414, 6),
             (420, 6), (428, 9.5), (446, 9.5), (454, 6), (462, 6), (470, 14), (470, 47), (463, 54), (336, 54)]
NOSE_BAND = [(460, 6), (462, 6), (470, 14), (470, 47), (463, 54), (460, 54)]
GUARD = [(204, -2), (204, -24), (212, -30), (268, -30), (274, -24), (274, -2)]
WINDOW = [(221, -4), (216.5, -20), (219.5, -24), (264, -24), (268, -20), (268, -4)]   # where the trigger finger goes
TANG = [(161, 15.1), (165.5, 2), (171, -3.5), (182, -5), (182, 6), (172, 18)]      # sits over the web of the hand
MEDALLION = [(227, 18.5), (259, 18.5), (263, 22.5), (263, 42.5), (259, 46.5), (227, 46.5), (223, 42.5), (223, 22.5)]
PORT = [(282, 32.5), (314, 32.5), (316, 34.5), (316, 42), (314, 44), (282, 44), (280, 42), (280, 34.5)]   # side A
CATCH = [(286, 31.5), (300, 31.5), (300, 44.5), (286, 44.5)]                                             # side B

# ---- the grip: an oval at every height. (y, its back edge, its front edge, half its width)
# The back swells into the palm and hooks rearward at the top, over the web of the hand. The front is drawn
# here without its finger grooves; they are a wave added on top.
GRIP = [(-95, 151.0, 197.6, 15.5), (-80, 154.0, 201.5, 15.7), (-55, 159.5, 208.0, 16.3), (-30, 168.5, 213.5, 15.5),
        (-14, 173.6, 216.9, 14.9), (-4, 174.6, 219.0, 14.5), (4, 171.0, 220.4, 14.2), (8, 169.0, 221.0, 14.0)]
GRIP_BASE = [(-103, 149.4, 195.8, 15.4), (-101, 147.6, 198.0, 17.2), (-97.5, 148.4, 199.0, 17.2)]   # a flared foot
FINGER_Y = (-43.0, -64.0, -85.0)          # middle, ring and little finger
FINGER_PITCH, FINGER_DEEP = 21.0, 3.5

# ---- screws that hold side A to side B: (x, y, where the underside of the head sits, length). Heads sit in
# side A, 0.5 mm below the surface. Side B's holes are blind: nothing shows on that side.
S20, S25 = (11.5, 20), (14.5, 25)
SCREWS = [
    (19.5, 38) + S20, (19.5, -25) + S20, (36, 40.3) + S20, (128, 40.5) + S20, (80, -4.6) + S20,     # stock
    (139, 38) + S20, (139, 18) + S20,                                                               # first overlap
    (188, 45) + S25, (190, 10) + S25, (172, 27) + S25,                                              # rear of the receiver
    (192, -22) + S20, (177, -90) + S20,                                                             # grip, above and below its grooves
    (214, 45) + S25, (208, 16) + S25,                                                               # behind the trigger
    (272, 45) + S25, (272, 8) + S25,                                                                # between trigger and magazine
    (330, 45.5) + S25, (330, 16.5) + S25,                                                           # second overlap
    (346, 45.5) + S25, (364, 15) + S25, (426, 15) + S25, (420, 45.5) + S25,                         # handguard
    POST + S25,                                                                                     # through the bay's post
    (462, 46) + S25, (462, 15.5) + S25,                                                             # nose, above and below the barrel
]
PIVOT_SCREW = PIVOT + S25                 # crosses the trigger's slot
PIN_SCREW = MAG_PIN + (12.5, 25)          # crosses the magazine well, so its head sits deeper
CLAMP_X = 350.0                           # where the phone clamp starts
CLAMP_SCREWS = [(CLAMP_X + 7, 40), (CLAMP_X + 23, 40)]

# ---- the brand marks, from mobile/src/brand/geometry.ts (drawn y-down on their own grids)
FORMATION_SEGMENT = [(64, 2), (74, 12), (74, 22), (108, 56), (75, 56), (64, 45)]
GLYPHS = {
    "F": (68, [(0, 0), (68, 0), (61, 22), (24, 22), (24, 40), (56, 40), (49, 60), (24, 60), (24, 100), (0, 100)], []),
    "O": (76, [(14, 0), (62, 0), (76, 14), (76, 86), (62, 100), (14, 100), (0, 86), (0, 14)],
          [[(28, 22), (48, 22), (52, 26), (52, 74), (48, 78), (28, 78), (24, 74), (24, 26)]]),
    "R": (78, [(0, 0), (60, 0), (74, 14), (74, 48), (63, 59), (78, 100), (52, 100), (39, 63), (24, 63), (24, 100), (0, 100)],
          [[(24, 22), (46, 22), (50, 26), (50, 38), (46, 42), (24, 42)]]),
    "T": (74, [(0, 0), (74, 0), (67, 22), (49, 22), (49, 100), (25, 100), (25, 22), (7, 22)], []),
    "I": (24, [(0, 0), (24, 0), (24, 100), (0, 100)], []),
    "L": (64, [(0, 0), (24, 0), (24, 78), (64, 78), (57, 100), (0, 100)], []),
}
WORD = [("F", 5), ("O", 9), ("R", 4), ("T", 6), ("I", 9), ("R", 6), ("L", 0)]
LEAN = math.tan(math.radians(10))



# ------------------------------------------------------------------ helpers

def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def ccw(points):
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    return list(points) if area > 0 else list(reversed(points))


def prism(points, z0, z1):
    return cq.Workplane("XY").workplane(offset=z0).polyline(ccw(points)).close().extrude(z1 - z0)


def rod_z(x, y, d, z0, z1):
    return cq.Workplane("XY").workplane(offset=z0).center(x, y).circle(d / 2).extrude(z1 - z0)


def rod_y(x, z, d, y0, y1):
    """A cylinder whose axis runs along Y."""
    c = cq.Workplane("XY").circle(d / 2).extrude(y1 - y0).rotate((0, 0, 0), (1, 0, 0), -90)
    return c.translate((x, y0, z))


def rod_x(y, z, d, x0, x1):
    """A cylinder whose axis runs along X."""
    c = cq.Workplane("XY").circle(d / 2).extrude(x1 - x0).rotate((0, 0, 0), (0, 1, 0), 90)
    return c.translate((x0, y, z))


def turned_x(profile):
    """A solid of revolution about the barrel's axis. `profile` is (x, radius) pairs, closed."""
    s = cq.Workplane("XY").polyline(profile).close().revolve(360, (0, 0, 0), (1, 0, 0))
    return s.translate((0, BARREL_Y, 0))


def inset(points, d):
    """The polygon moved inwards by `d` on every side (outwards if negative), corners kept sharp."""
    pts = ccw(points)
    n = len(pts)
    lines = []
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        length = math.hypot(x1 - x0, y1 - y0)
        nx, ny = -(y1 - y0) / length, (x1 - x0) / length         # points into a counter-clockwise polygon
        lines.append((x0 + nx * d, y0 + ny * d, x1 - x0, y1 - y0))
    out = []
    for i in range(n):
        ax, ay, adx, ady = lines[i - 1]
        bx, by, bdx, bdy = lines[i]
        t = ((bx - ax) * bdy - (by - ay) * bdx) / (adx * bdy - ady * bdx)
        out.append((ax + adx * t, ay + ady * t))
    return out


def taper(points, z0, d0, z1, d1):
    """A solid between the polygon inset by d0 at height z0 and inset by d1 at z1: a chamfer, built directly."""
    def wire(z, d):
        return cq.Wire.makePolygon([cq.Vector(x, y, z) for x, y in inset(points, d)], close=True)
    return cq.Workplane("XY").newObject([cq.Solid.makeLoft([wire(z0, d0), wire(z1, d1)], ruled=True)])


def chamfered_plate(outline, holes, half, c):
    """A plate `2 * half` thick with the outline's edges, and its holes' edges, chamfered by `c` on both faces."""
    plate = prism(outline, -half + c, half - c)
    plate = plate.union(taper(outline, half - c, 0, half, c)).union(taper(outline, -half, c, -half + c, 0))
    for h in holes:
        plate = plate.cut(prism(h, -half + c - 0.01, half - c + 0.01))
        plate = plate.cut(taper(h, half - c - 0.01, 0, half + 0.01, -c - 0.01)).cut(taper(h, -half - 0.01, -c - 0.01, -half + c + 0.01, 0))
    return plate


def union(solids):
    out = solids[0]
    for s in solids[1:]:
        out = out.union(s)
    return out


def turned(shape, degrees, about=PIVOT):
    return shape.rotate((about[0], about[1], 0), (about[0], about[1], 1), degrees)


def rect(x0, x1, y0, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def section_x(points_yz, x0, x1):
    """A shape drawn in Y and Z, run along X."""
    return cq.Workplane("YZ").polyline(points_yz).close().extrude(x1 - x0).translate((x0, 0, 0))


def smooth(table, y):
    """A smooth curve through the rows of `table` (y first, ascending): the other columns at height `y`."""
    ys = [r[0] for r in table]
    i = max(0, min(len(ys) - 2, bisect.bisect_right(ys, y) - 1))
    r0, r1, r2, r3 = table[max(i - 1, 0)], table[i], table[i + 1], table[min(i + 2, len(table) - 1)]
    span = r2[0] - r1[0]
    t = (y - r1[0]) / span
    out = []
    for k in range(1, len(r1)):
        m1 = (r2[k] - r0[k]) / (r2[0] - r0[0]) * span
        m2 = (r3[k] - r1[k]) / (r3[0] - r1[0]) * span
        out.append((2 * t ** 3 - 3 * t ** 2 + 1) * r1[k] + (t ** 3 - 2 * t ** 2 + t) * m1
                   + (-2 * t ** 3 + 3 * t ** 2) * r2[k] + (t ** 3 - t ** 2) * m2)
    return out


def raised(points, base, top, c, side):
    """A plate on one outside face only, from `base` up to `top`, its edge chamfered by `c`. side: +1 is A, -1 is B."""
    p = prism(points, base, top - c).union(taper(points, top - c, 0, top, c))
    return p if side > 0 else p.mirror("XY")


def sunk(points, floor, surface, slope, side):
    """The solid to cut for a pocket in one outside face: down to `floor`, its walls leaning out by `slope`."""
    p = taper(points, floor, 0, surface + 0.02, -slope).union(prism(inset(points, -slope), surface, surface + 6))
    return p if side > 0 else p.mirror("XY")


def cut_in(points, surface, depth, side, holes=()):
    """The solid to cut for a mark in one outside face."""
    p = prism(points, surface - depth, surface + 6)
    for h in holes:
        p = p.cut(prism(h, surface - depth - 0.5, surface + 6.5))
    return p if side > 0 else p.mirror("XY")


def teardrop_x(y, r, x0, x1, cap):
    """A round hole along X that prints lying open on the bed: above 45 degrees its roof becomes two straight
    slopes and a short flat at `cap`, on both sides of the split."""
    k = r * math.sin(math.radians(45))
    flat = max(0.2, k - (cap - k))
    roof = [(y - k, k - 0.01), (y + k, k - 0.01), (y + flat, cap), (y - flat, cap)]
    floor = [(a, -b) for a, b in reversed(roof)]
    return rod_x(y, 0, 2 * r, x0, x1).union(section_x(roof, x0, x1)).union(section_x(floor, x0, x1))


# ------------------------------------------------------------------ surface marks

def wordmark(x0, y0, cap, mirrored):
    """The FORTIRL wordmark as (outline, holes) pairs, `cap` mm tall with its bottom left at (x0, y0).
    `mirrored` flips it left to right, for the side of the gun that is seen from behind the page."""
    s = cap / 100.0
    total = sum(GLYPHS[ch][0] + gap for ch, gap in WORD) + 100 * LEAN
    def place(pts, dx):
        out = []
        for (x, y) in pts:
            u = (x + dx + (100 - y) * LEAN) * s
            out.append(((x0 + total * s - u) if mirrored else (x0 + u), y0 + (100 - y) * s))
        return out
    letters, dx = [], 0.0
    for ch, gap in WORD:
        w, outer, holes = GLYPHS[ch]
        letters.append((place(outer, dx), [place(h, dx) for h in holes]))
        dx += w + gap
    return letters, total * s


def formation(cx, cy, size, mirrored):
    """The Formation insignia: four identical segments, each a quarter turn from the last."""
    s = size / 120.0
    segments, pts = [], FORMATION_SEGMENT
    for _ in range(4):
        segments.append([((cx + (60 - x) * s) if mirrored else (cx + (x - 60) * s), cy + (60 - y) * s) for (x, y) in pts])
        pts = [(120 - y, x) for (x, y) in pts]
    return segments


# ------------------------------------------------------------------ the body

def grip_at(y):
    """The grip's oval at height y: centre, half depth front to back, half width."""
    back, front, b = smooth(GRIP, y)
    if -95.5 <= y <= -32.5:                                  # three grooves and the ridges between them
        front -= FINGER_DEEP * 0.5 * (1 + math.cos(2 * math.pi * (y - FINGER_Y[0]) / FINGER_PITCH))
    return ((back + front) / 2, (front - back) / 2, b)


def make_grip():
    """An oval at every height, leaning back about 15 degrees, on a flared foot. It swells into the palm, hooks
    back over the web of the hand, and its front is waved into three grooves that wrap round for the fingers.
    Grooves across the sides are cut to an even depth, following the curve."""
    def ring(y, cx, a, b, n=40, power=2.6):
        pts = []
        for k in range(n):
            t = 2 * math.pi * k / n
            c, s = math.cos(t), math.sin(t)
            pts.append(cq.Vector(cx + a * math.copysign(abs(c) ** (2 / power), c), y, b * math.copysign(abs(s) ** (2 / power), s)))
        return cq.Wire.makePolygon(pts, close=True)

    def loft(shrink):
        rows = [(y, (bk + fr) / 2, (fr - bk) / 2 - shrink, b - shrink) for (y, bk, fr, b) in GRIP_BASE]
        for y in [-95 + 3 * i for i in range(22)] + [-28, -22, -14, -8, -4, 0, 4, 8]:
            cx, a, b = grip_at(y)
            rows.append((y, cx, a - shrink, b - shrink))
        return cq.Workplane("XY").newObject([cq.Solid.makeLoft([ring(*r) for r in rows], ruled=True)])

    slabs = []
    y = -36.0
    while y > -88:
        near_screw = any(abs(y + 1.0 - sy) < 6.0 for (sx, sy, _, _) in SCREWS if sy < -10 and 150 < sx < 220)
        if not near_screw:
            cx, a, b = grip_at(y + 1.0)
            slabs.append(box(cx - 0.52 * a, cx + 0.34 * a, y, y + 2.0, -40, 40))
        y -= 4.4
    return loft(0).cut(union(slabs).cut(loft(0.9)))


def make_body():
    # ---- the masses. The receiver and handguard are also bevelled 5 mm along the top, and the handguard along
    # the bottom, by trimming them to a shape drawn in Y and Z.
    top_bevel = [(-200, -60), (-200, 60), (7, 60), (67, 0), (7, -60)]
    diamond = [(-6.5, 0), (30.25, 36.75), (67, 0), (30.25, -36.75)]
    band_diamond = [(-8.2, 0), (30.25, 38.45), (68.7, 0), (30.25, -38.45)]
    masses = [
        chamfered_plate(STOCK, [STOCK_HOLE], T_STOCK, 2.5),
        chamfered_plate(PAD, [], T_PAD, 2.5),
        chamfered_plate(COMB, [], T_COMB, 2.0),
        chamfered_plate(RECEIVER, [], T_BODY, 2.5).intersect(section_x(top_bevel, 100, 400)),
        chamfered_plate(WELL_BLOCK, [], T_WELL, 2.5),
        chamfered_plate(HANDGUARD, [], T_BODY, 2.5).intersect(section_x(diamond, 300, 500)),
        chamfered_plate(NOSE_BAND, [], T_BODY + 1.2, 1.2).intersect(section_x(band_diamond, 400, 500)),
        chamfered_plate(GUARD, [WINDOW], T_GUARD, 1.5),
        chamfered_plate(TANG, [], 13.0, 2.0),
        make_grip(),
        chamfered_plate(MEDALLION, [], T_BODY + 1.6, 1.2),
    ]
    # Rail along the top, with the undercut sides of a real one, and teeth.
    rail = [(BODY_TOP - 0.5, -6.5), (56, -6.5), (57.5, -RAIL_HALF), (59.2, -RAIL_HALF), (RAIL_TOP, -7.2),
            (RAIL_TOP, 7.2), (59.2, RAIL_HALF), (57.5, RAIL_HALF), (56, 6.5), (BODY_TOP - 0.5, 6.5)]
    masses.append(section_x(rail, RAIL_X[0], RAIL_X[1]))
    # Charging handle behind the rail.
    masses += [box(152, 174, BODY_TOP - 0.5, 57.5, -7, 7), box(152, 159, BODY_TOP - 0.5, 57.5, -12.5, 12.5)]
    # Bosses: round the trigger's pivot, a selector with its lever, the magazine release.
    masses += [rod_z(PIVOT[0], PIVOT[1], 13, -T_BODY - 1.0, T_BODY + 1.0), rod_z(PIVOT[0], PIVOT[1], 10.5, -T_BODY - 1.6, T_BODY + 1.6),
               rod_z(197, 28, 11, -T_BODY - 1.4, T_BODY + 1.4),
               prism([(184, 25.8), (197, 25.8), (197, 30.2), (184, 30.2), (182.4, 28)], -T_BODY - 2.2, T_BODY + 2.2),
               rod_z(269, 22, 9, -T_BODY - 1.8, T_BODY + 1.8)]
    # Side B only: a bolt catch where side A has its port.
    masses.append(raised(CATCH, T_BODY - 0.1, T_BODY + 1.4, 1.0, -1))
    body = union(masses)

    cuts = [prism(WINDOW, -40, 40)]
    for g in range(int(RAIL_X[0]) + 4, int(RAIL_X[1]) - 4, 8):
        cuts.append(box(g, g + 4, RAIL_TOP - 2.5, RAIL_TOP + 1, -RAIL_HALF - 1, RAIL_HALF + 1))
    for x in (153.2, 155.6):                                           # grip marks on the charging handle's ears
        cuts += [box(x, x + 1.2, 56.6, 58, 7, 13), box(x, x + 1.2, 56.6, 58, -13, -7)]

    # ---- trigger: room for the hub and arm, the blade's way out, the tail, and the spring above the tail
    ts = TRIGGER_SLOT
    cuts += [
        box(164 + RX, 181 + RX, 3.4, 31, -ts, ts),
        box(158 + RX, 181 + RX, -4.5, 3.4, -ts, ts),
        box(146 + RX, 165 + RX, 3.4, 17.1, -ts, ts),
        rod_y(153 + RX, 0, 6.2, 13, 26),
    ]
    # ---- sensor 1, behind a 1 mm wall in front of the trigger arm, legs up into the wire channel
    cuts += [
        box(182 + RX, 182 + RX + HALL_T, 20.5, 20.5 + HALL_W, -HALL_W / 2, HALL_W / 2),
        box(182 + RX, 182 + RX + HALL_T, 24, 35, -1.6, 1.6),
    ]
    # ---- magazine well
    x0, x1, top, half = MAG_SLOT
    cuts.append(box(x0, x1, -13, top, -half, half))
    # ---- sensor 2, flat above the front of the magazine, legs forward and up into the channel
    cuts += [
        box(236 + RX, 236 + RX + HALL_H, 31, 31 + HALL_T, -HALL_W / 2, HALL_W / 2),
        box(238 + RX, 244 + RX, 31, 35, -1.6, 1.6),
    ]
    # ---- electronics bay in the handguard, the wire channel that leads to it, and the slot the cable leaves by
    bx0, bx1, by0, by1, bh = BAY
    cuts.append(box(180 + RX, bx0 + 2, 34, 38, -2.5, 2.5))
    cuts.append(box(bx0, bx1, by0, by1, -bh, bh))
    cuts.append(box(CABLE_SLOT[0], CABLE_SLOT[1], by1 - 1, RAIL_TOP + 1, -3.5, 3.5))
    # ---- the socket the barrel shroud sits in, with a rib across it that the shroud's groove locks onto
    cuts += [teardrop_x(BARREL_Y, TENON_R + 0.25, SOCKET_X[0], RIB_X[0], 13.0),
             teardrop_x(BARREL_Y, TENON_R - 1.15, RIB_X[0] - 0.01, RIB_X[1] + 0.01, 13.0),
             teardrop_x(BARREL_Y, TENON_R + 0.25, RIB_X[1], SOCKET_X[1], 13.0)]
    body = body.cut(union(cuts))

    # A bar across the back of the socket. The shroud's root has a slot that fits over it, so the shroud cannot turn
    # (the stand hangs from a rail under it). The bar is off-centre, so the shroud only goes in rail-down.
    body = body.union(box(SOCKET_X[0] - 1, SOCKET_X[0] + KEY_LEN, BARREL_Y + KEY_Y[0], BARREL_Y + KEY_Y[1],
                          -TENON_R - 0.25, TENON_R + 0.25))

    # A post through the bay for a screw, so the handguard cannot gape in the middle.
    body = body.union(rod_z(POST[0], POST[1], 9, -bh - 0.5, bh + 0.5))

    # ---- the outside: sunk slots and pockets, then the fine marks
    cuts = []
    for side, mirrored in ((1, False), (-1, True)):
        # Butt pad: a ladder of grooves.
        for y in (-14, -8, -2, 4, 10, 16, 22, 28):
            cuts.append(cut_in(rect(3.5, 10.5, y, y + 2.2), T_PAD, 1.2, side))
        # Lower arm of the stock: slanted vents.
        for x in range(54, 118, 9):
            if abs(x + 3 - 80) < 10:
                continue                                            # leave the screw alone
            yc = ((-34 + 0.325 * (x - 10)) + (-16 + 0.3208 * (x - 24))) / 2
            cuts.append(cut_in([(x, yc - 3), (x + 3, yc - 3), (x + 6, yc + 3), (x + 3, yc + 3)], T_STOCK, 1.5, side))
        # Cheek rest: the name, with a rule either side.
        letters, width = wordmark(82 - 18.15, 40.3, 7.0, mirrored)
        for outer, holes in letters:
            cuts.append(cut_in(outer, T_COMB, ENGRAVE, side, holes))
        cuts += [cut_in(rect(50, 60, 43, 44.6), T_COMB, ENGRAVE, side), cut_in(rect(104, 114, 43, 44.6), T_COMB, ENGRAVE, side)]
        # Back of the receiver: two deep rings, like a lock nut. And a break between receiver and handguard.
        cuts += [cut_in(rect(152, 154, 14.5, 50), T_BODY, 2.0, side), cut_in(rect(158, 160, 16.5, 50), T_BODY, 2.0, side),
                 cut_in(rect(337, 339, 7, 53), T_BODY, 1.5, side)]
        # The insignia, on its raised plate.
        for seg in formation(243, 32.5, 22, mirrored):
            cuts.append(cut_in(seg, T_BODY + 1.6, ENGRAVE, side))
        # Magazine block: upright channels. Magazine release: a slot across it.
        for x in (283, 289.5, 304, 310.5):
            cuts.append(cut_in(rect(x, x + 2.4, -8, 22), T_WELL, 1.5, side))
        cuts.append(cut_in(rect(265.6, 272.4, 21.3, 22.7), T_BODY + 1.8, 0.8, side))
        # Handguard: two rows of long slots, sunk 2.5 mm.
        for x in (342, 360, 378, 412, 428, 444):
            for (ya, yb) in ((20.5, 25), (28, 32.5)):
                ym = (ya + yb) / 2
                cuts.append(cut_in([(x + 2, ya), (x + 12, ya), (x + 14, ym), (x + 12, yb), (x + 2, yb), (x, ym)], T_BODY, 2.5, side))
    # Side A: an ejection port, sunk, with a bolt showing in it.
    cuts.append(sunk(PORT, T_BODY - 2.5, T_BODY, 1.5, 1))
    for x in (286, 292, 298, 304):
        cuts.append(cut_in([(x, 34.5), (x + 2.2, 34.5), (x + 5.2, 42), (x + 3, 42)], T_BODY - 2.5, 0.9, 1))
    # Side B: grooves on the bolt catch.
    for y in (34, 37, 40):
        cuts.append(cut_in(rect(288, 298, y, y + 1.4), T_BODY + 1.4, 0.8, -1))

    # ---- screws: a free hole and a recess for the head in side A, a tight blind hole in side B
    for (x, y, zh, length) in SCREWS + [PIVOT_SCREW, PIN_SCREW]:
        cuts += [rod_z(x, y, SCREW_CLEAR, -0.01, zh + 0.01), rod_z(x, y, HEAD_D, zh, 40),
                 rod_z(x, y, SCREW_PILOT, zh - length - 1.5, 0.01)]
    # The phone clamp screws in from both sides.
    for (x, y) in CLAMP_SCREWS:
        cuts += [rod_z(x, y, SCREW_PILOT, T_BODY - 7.5, T_BODY + 1), rod_z(x, y, SCREW_PILOT, -T_BODY - 1, -T_BODY + 7.5)]
    return body.cut(union(cuts))


def split_body(body):
    big = 2000
    a = body.intersect(box(-big, big, -big, big, 0, big))
    b = body.intersect(box(-big, big, -big, big, -big, 0))
    names = ("stock", "receiver", "handguard")
    out = {}
    for side, half, cuts in (("A", a, SPLITS_A), ("B", b, SPLITS_B)):
        edges = (-big,) + tuple(cuts) + (big,)
        for i, n in enumerate(names):
            out[f"body_{side}_{n}"] = half.intersect(box(edges[i], edges[i + 1], -big, big, -big, big))
    return out


# ------------------------------------------------------------------ the round front end

def ringed(x0, x1, r, grooves, depth=1.5, width=3.0):
    """Profile points along a cylinder from x0 to x1 with ring grooves cut in. The side of each groove that
    would hang in the air when the part is printed standing on its front end is sloped at 45 degrees."""
    pts = [(x0, r)]
    for g in grooves:
        pts += [(g - depth, r), (g, r - depth), (g + width, r - depth), (g + width, r)]
    pts.append((x1, r))
    return pts


def stand_rail():
    """The rail under the shroud that the stand slides onto. Its front end slopes at 45 degrees: that is what lets
    it print (the shroud stands on its front end, so the rail grows out of the tube), and it is the stop the stand
    is pushed home against."""
    w0, w1 = RAIL_NECK, RAIL_NECK + RAIL_FLARE
    top = BARREL_Y - SHROUD_R + 3.0                           # inside the tube's wall
    rail = section_x([(top, -w0), (RAIL_NECK_Y, -w0), (RAIL_FLOOR_Y, -w1), (RAIL_FLOOR_Y, w1), (RAIL_NECK_Y, w0), (top, w0)],
                     STAND_RAIL_X[0], STAND_RAIL_X[1] + 20)
    k = STAND_RAIL_X[1] - RAIL_FLOOR_Y                        # the sloped end is the plane x = k + y
    rail = rail.cut(prism([(k + RAIL_FLOOR_Y - 2, RAIL_FLOOR_Y - 2), (k + 60, RAIL_FLOOR_Y - 2), (k + 60, 40), (k + 40, 40)], -20, 20))
    # The catch: a groove across the underside, with 45 degree sides so that it prints and so that a firm pull
    # brings the stand back off.
    groove = prism([(CATCH_X - CATCH_DEEP - 0.01, RAIL_FLOOR_Y - 0.01), (CATCH_X + CATCH_DEEP + 0.01, RAIL_FLOOR_Y - 0.01),
                    (CATCH_X, RAIL_FLOOR_Y + CATCH_DEEP)], -20, 20)
    return rail.cut(groove)


def make_shroud():
    """The barrel shroud: a round tube with ring ridges at the back and vents at the front. Its narrow root
    sits in the handguard, locked by a rib and kept from turning by a slot across its end. Under its front is
    the rail for the stand, and further back two fins that the stand's legs clip onto when they are folded.
    Prints standing on its front end."""
    bore = 7.0
    g0, g1 = RIB_X[0] - 0.6, RIB_X[1] + 0.6
    profile = [(SOCKET_X[0] + 1, bore), (SOCKET_X[0] + 1, TENON_R),
               (g0 - 1.6, TENON_R), (g0, TENON_R - 1.6), (g1, TENON_R - 1.6), (g1, TENON_R),     # the locking groove
               (BODY_END, TENON_R)]
    profile += ringed(BODY_END, SHROUD_END, SHROUD_R, (479, 488, 497, 506, 515, 524))
    profile += [(SHROUD_END, bore)]
    s = turned_x(profile)
    # Vents: two rings of six slots. None straight underneath: the rail is there.
    for x in (534, 562):
        for k in range(6):
            if k == 3:
                continue
            slot = box(x, x + 21, SHROUD_R - 4, SHROUD_R + 2, -2.6, 2.6).rotate((0, 0, 0), (1, 0, 0), k * 60)
            s = s.cut(slot.translate((0, BARREL_Y, 0)))
    s = s.union(stand_rail()).union(stand_keeper())
    # The slot that fits over the bar in the socket.
    return s.cut(box(SOCKET_X[0], SOCKET_X[0] + KEY_LEN + 0.6, BARREL_Y + KEY_Y[0] - 0.3, BARREL_Y + KEY_Y[1] + 0.3, -20, 20))


def make_muzzle():
    """Caps the front of the shroud. Print it in orange, standing on its front face."""
    r = 21.0
    profile = [(586, SHROUD_R + 0.25), (586, r)]
    profile += ringed(586, OVERALL - 1.5, r, (594, 602, 610), depth=1.5, width=3.0)[1:]
    profile += [(OVERALL, r - 1.5), (OVERALL, 8.0), (SHROUD_END, 8.0), (SHROUD_END, SHROUD_R + 0.25)]
    m = turned_x(profile)
    for k in range(4):                                      # ports, for looks
        port = box(604.5, 616, r - 5, r + 2, -3, 3).rotate((0, 0, 0), (1, 0, 0), 45 + k * 90)
        m = m.cut(port.translate((0, BARREL_Y, 0)))
    return m


# ------------------------------------------------------------------ the stand: a folding bipod

def on_side(shape, side=1):
    """Take a shape drawn flat (X towards the muzzle, Y up the side of the head, Z outwards, a leg's pivot at
    the origin) to the sloping side of the stand's head. side=-1 gives its mirror image, on the other side."""
    s = shape.rotate((0, 0, 0), (1, 0, 0), -STAND_SPLAY).translate(HINGE)
    return s if side > 0 else s.mirror("XY")


def off_side(shape):
    """The reverse of on_side, for the right-hand side."""
    return shape.translate((-HINGE[0], -HINGE[1], -HINGE[2])).rotate((0, 0, 0), (1, 0, 0), STAND_SPLAY)


def polar(r, degrees):
    return (r * math.cos(math.radians(degrees)), r * math.sin(math.radians(degrees)))


def arc_band(r0, r1, a0, a1, z0, z1, steps=40):
    """Part of a ring, between two angles."""
    angles = [a0 + (a1 - a0) * k / steps for k in range(steps + 1)]
    return prism([polar(r1, a) for a in angles] + [polar(r0, a) for a in reversed(angles)], z0, z1)


LEG_DOWN, LEG_UP = -STAND_RAKE, 90.0        # a leg's angle from hanging straight down: open, and folded back
SLOT_A = (180.0 - STAND_RAKE, 276.0)        # the curved slot in the leg, as angles about the pivot. The pin sits at the
                                            # first end when the leg is down. Folded it is at 270: the last 6 degrees are
                                            # spare, because the clip under the barrel is what stops the leg there
TOOTH_A = SLOT_A[0] + math.degrees(1.35 / PIN_R)     # where the tooth's tip is: just past the pin when the leg is down


def make_stand_leg():
    """One leg, drawn flat, hanging straight down from its pivot at the origin, the muzzle to the right.

    The top of the leg is a small plate. The pivot screw goes through its front corner; a second screw, fixed
    in the head 6 mm behind the pivot, rides in a curved slot. The ends of the slot are how far the leg can
    swing. Down the back edge runs a spring finger with a tooth: as the leg comes down the pin pushes past the
    tooth and the leg clicks open; a firm push folds it again. The leg is the same shape all the way through,
    so it prints flat, and the finger bends within the layers.

    The leg hangs behind its pivot, not under it. That is what puts it right up against the barrel when it is
    folded back."""
    B, W = LEG_BACK, LEG_W
    z0, z1 = LEG_GAP, LEG_GAP + LEG_T
    front, top = 5.2, 5.6
    wall = PIN_R + SCREW_CLEAR / 2                              # the outside of the slot, and the finger's face
    # The top back corner is rounded off close to the pivot (HOOK_R): as the leg folds, that corner swings up
    # under the muzzle cap, and anything further out would hit it.
    a0 = math.degrees(math.acos(top / HOOK_R)) + 90.0
    hook = [polar(HOOK_R, a0 + (SLOT_A[0] - a0) * k / 12) for k in range(13)]
    outline = [(front, 2.6), (front - 3.0, top)] + hook + [(-HOOK_R, FINGER_TOP), (-B, FINGER_TOP),
               (-B, -110.5), (-B + 7.0, -117.5), (-B + 7.0, -130.0),                      # the heel, cut back
               (-B + W + 3.6, -130.0), (-B + W + 3.6, -110.0), (-B + W, -104.0),          # a toe
               (-B + W, -17.0), (front, -9.5)]
    leg = prism(outline, z0, z1)

    cuts = [arc_band(PIN_R - SCREW_CLEAR / 2, wall, SLOT_A[0], SLOT_A[1], z0 - 1, z1 + 1),
            rod_z(0, 0, SCREW_CLEAR, z0 - 1, z1 + 1)]
    cuts += [rod_z(*polar(PIN_R, a), SCREW_CLEAR, z0 - 1, z1 + 1) for a in SLOT_A]           # round ends
    # The finger: the strip along the back edge, freed by a gap in front of it.
    tooth_y = polar(wall - CLICK, TOOTH_A)[1]
    root = tooth_y - FINGER_LEN
    gap_x = (-B + FINGER_T, -B + FINGER_T + 0.8)
    cuts += [box(gap_x[0], gap_x[1], root, tooth_y - 1.2, z0 - 1, z1 + 1),
             rod_z((gap_x[0] + gap_x[1]) / 2, root, 0.8, z0 - 1, z1 + 1),                    # a round end, so it does not crack
             rod_z(gap_x[1], -math.sqrt(wall ** 2 - gap_x[1] ** 2) - 0.8, 2.2, z0 - 1, z1 + 1)]   # no knife edge where gap meets slot
    # The screw heads sit in a channel, flush with the outside of the leg, so the folded stand is no wider for them.
    cuts += [arc_band(PIN_R - HEAD_D / 2, PIN_R + HEAD_D / 2, SLOT_A[0], SLOT_A[1], z1 - HEAD_SUNK, z1 + 1),
             rod_z(0, 0, HEAD_D, z1 - HEAD_SUNK, z1 + 1)]
    cuts += [rod_z(*polar(PIN_R, a), HEAD_D, z1 - HEAD_SUNK, z1 + 1) for a in SLOT_A]
    leg = leg.cut(union(cuts))
    # The tooth: 45 degree sides, so the pin rides up it either way.
    tip, back = wall - CLICK, wall + 0.1
    spread = math.degrees((CLICK + 0.1) / wall)
    tooth = prism([polar(back, TOOTH_A - spread - 1.0), polar(tip, TOOTH_A - 1.0), polar(tip, TOOTH_A + 1.0),
                   polar(back, TOOTH_A + spread + 1.0)], z0, z1)
    leg = leg.union(tooth)

    # The foot: cut by the table, with the leg hanging the way it does when the gun stands on it.
    down = leg.rotate((0, 0, 0), (0, 0, 1), -LEG_DOWN)
    foot_y = GRIP_BASE[0][0]
    down = down.cut(off_side(box(300, 900, foot_y - 80, foot_y, -300, 300)))
    return down.rotate((0, 0, 0), (0, 0, 1), LEG_DOWN)


def leg_at(leg, fold, side):
    """A leg on the gun, at an angle from hanging straight down (LEG_DOWN: open, LEG_UP: folded back)."""
    return on_side(leg.rotate((0, 0, 0), (0, 0, 1), -fold), side)


def stand_screws(length=LEG_GAP + LEG_T + 0.2):
    """The four screws, as plain rods: a pivot and a pin on each side."""
    return [on_side(rod_z(x, 0, 3.0, -7.0, length), side) for side in (1, -1) for x in (0.0, -PIN_R)]


def make_stand_head():
    """The part of the stand that holds onto the gun. It slides onto the rail under the barrel from the muzzle
    end until it meets the rail's sloped end, and a spring leaf in the floor of its slot clicks into the groove
    under the rail. A firm pull forwards brings it off again.

    Its sides slope, wider at the bottom. Each side carries a leg on two screws, so the legs lean outwards when
    they are down and lie close together when they are folded back. It prints standing on its back face: the
    same shape nearly all the way up, and the leaf bends within the layers."""
    x0, x1 = STAND_X
    top = RAIL_NECK_Y - STAND_FIT                               # the jaws' tops: under the muzzle cap with room to spare
    floor = RAIL_FLOOR_Y - STAND_FIT
    lean = math.tan(math.radians(STAND_SPLAY))

    def half(y):                                                # half the head's width at a height: the legs lie on this
        return HINGE[2] - (y - HINGE[1]) * lean
    low = HEAD_BOTTOM + 2.5
    head = section_x([(top, -half(top)), (top, half(top)), (low, half(low)), (HEAD_BOTTOM, half(low) - 2.5),
                      (HEAD_BOTTOM, -half(low) + 2.5), (low, -half(low))], x0, x1)

    # The slot: the rail's own section, a little larger, closed at the front by a wall that matches the rail's
    # sloped end.
    w0 = RAIL_NECK + STAND_FIT
    w1 = w0 + (RAIL_NECK_Y - floor) / math.tan(math.radians(60))
    slot = section_x([(top + 2, -w0), (RAIL_NECK_Y, -w0), (floor, -w1), (floor, w1), (RAIL_NECK_Y, w0), (top + 2, w0)], x0 - 1, x1 + 1)
    k = STAND_RAIL_X[1] - RAIL_FLOOR_Y + STAND_FIT              # the wall's inside face is the plane x = k + y
    slot = slot.intersect(prism([(x0 - 2, floor - 1), (k + floor - 1, floor - 1), (k + top + 3, top + 3), (x0 - 2, top + 3)], -30, 30))
    head = head.cut(slot)

    # The spring leaf: a strip of the slot's floor at the back of the head, held along one side and free along
    # the other, with a gap under it to bend into. A ridge near its free edge is what clicks into the rail.
    lx0, lx1 = LEAF_X
    under = floor - LEAF_T
    free = w1 - 1.8                                             # the leaf's free edge
    gaps = [box(lx0 - 1, lx1 + 0.8, under - 1.3, under, -w1 + 0.1, free + 1.0),          # under the leaf
            box(lx0 - 1, lx1 + 0.8, under - 1.3, floor + 0.01, free, free + 1.0),        # past its free edge
            box(lx1, lx1 + 0.8, under - 1.3, floor + 0.01, -w1 + 0.1, free + 1.0)]       # across its front end
    head = head.cut(union(gaps))
    bx = CATCH_X + (CATCH_DEEP - CATCH_BITE)                    # so the ridge bears on the groove's front side when home
    rise = RAIL_FLOOR_Y + CATCH_BITE - floor
    ridge = prism([(bx - rise, floor), (bx + rise, floor), (bx, floor + rise)], free - 3.0, free - 0.2)
    head = head.union(ridge)

    # Holes for the four screws, square to the sloping sides. An M3 screw cuts its own thread in them.
    holes = [on_side(rod_z(x, 0, SCREW_PILOT, -8.5, 1.0), side) for side in (1, -1) for x in (0.0, -PIN_R)]
    return head.cut(union(holes))


def leg_face(y):
    """Where the inside face of a folded leg is (z), at a height."""
    s, c = math.sin(math.radians(STAND_SPLAY)), math.cos(math.radians(STAND_SPLAY))
    return (HINGE[2] + LEG_GAP * c) - (y - HINGE[1] - LEG_GAP * s) * s / c


def stand_keeper():
    """Two fins under the barrel, just ahead of the handguard. When a leg is folded back its far end slides up
    over the ridge at the bottom of a fin and sits between that ridge and a shoulder above: clipped. The leg
    is long and thin there, so it springs sideways over the ridge easily. Like the rail, the fins' front ends
    slope at 45 degrees so that they print."""
    s, c = math.sin(math.radians(STAND_SPLAY)), math.cos(math.radians(STAND_SPLAY))
    y_bot = HINGE[1] + LEG_GAP * s + (LEG_BACK - LEG_W) * c       # the folded leg's lower edge, on its inside face
    y_top = HINGE[1] + LEG_GAP * s + LEG_BACK * c                 # and its upper edge
    face = lambda y: leg_face(y) - KEEP_GAP
    peak = y_bot - 0.75
    low = peak - 1.8                                              # the underside of the fin
    def above(t):                                                 # a line 0.25 above the leg's upper edge, running outwards
        return (y_top + 0.25 * c + t * s, leg_face(y_top) - 0.25 * s + t * c)
    out = above(4.6)
    thick = 2.4
    fin = [(low, face(low)), (peak, leg_face(peak) + KEEP_BITE), (y_bot - 0.2, face(y_bot - 0.2)), above(-KEEP_GAP * c), out,
           (20.0, out[1]), (20.0, face(13.5) - thick), (13.5, face(13.5) - thick), (low, face(low) - thick)]
    x0, x1 = KEEPER_X
    fins = union([section_x(fin, x0, x1 + 30), section_x([(y, -z) for (y, z) in fin], x0, x1 + 30)])
    k = x1 - low                                                  # the sloped end is the plane x = k + y
    return fins.cut(prism([(k + low - 2, low - 2), (k + 80, low - 2), (k + 80, 40), (k + 40, 40)], -30, 30))


# ------------------------------------------------------------------ the moving parts

def make_trigger():
    """Drawn with its arm straight up. A hub on the pivot; an arm up to the
    magnet; a curved blade down for the finger; a tail back under the spring."""
    px, py = PIVOT
    hub = rod_z(px, py, 11, -4, 4)
    arm = box(px - 4, px + 4, py, 29, -4, 4)
    blade = prism([(px - 3.5, 5), (px - 5.6, -3), (px - 6.2, -10), (px - 5.2, -16), (px - 2.6, -21.5),
                   (px + 1.4, -21.5), (px - 0.8, -15), (px - 1.4, -9), (px - 0.6, -3), (px + 3.5, 5)], -4, 4)
    tail = box(px - 22, px - 4, 5, 10, -4, 4)
    nub = rod_y(px - 18, 0, 3.2, 9.5, 12)                       # keeps the spring from walking
    t = union([hub, arm, blade, tail, nub])
    t = t.cut(rod_z(px, py, SCREW_CLEAR, -5, 5))
    t = t.cut(rod_x(25, 0, MAGNET_D, px + 4 - MAGNET_DEEP, px + 5))    # magnet, in the front of the arm
    # Grooves across the face of the blade, for the finger.
    for y in (-17, -13.5, -10, -6.5):
        t = t.cut(box(px - 7.5, px - 5.0, y, y + 1.4, -5, 5))
    return t


MAG_SHOULDER = -26.0      # below this the magazine is thicker than the well. It stops 2 mm short of the well's mouth.


def make_magazine():
    """Drawn where it hangs at rest. The top is straight and 16 mm thick, to slide in the well; below the
    well it steps out to 24 mm and sweeps forward to a base plate. Prints standing on the base plate, so
    all four sliding faces are smooth walls."""
    x0, x1, top, _ = MAG_SLOT
    rest_top = top - MAG_TRAVEL
    lean = lambda y: (-30 - y) * (9.0 / 50.0) if y < -30 else 0.0
    upper = [(x0 + 0.3, rest_top), (x0 + 0.3, -30), (x0 + 0.3 + lean(-40), -40), (x1 - 0.3 + lean(-40), -40), (x1 - 0.3, -30), (x1 - 0.3, rest_top)]
    lower = [(x0 + 0.3, MAG_SHOULDER), (x0 + 0.3, -30), (x0 + 9.3, -80), (x1 + 8.7, -80), (x1 - 0.3, -30), (x1 - 0.3, MAG_SHOULDER)]
    foot = [(x0 + 7.3, -80), (x0 + 7.3, -88), (x0 + 9.3, -90), (x1 + 10.7, -90), (x1 + 12.7, -88), (x1 + 12.7, -80)]
    m = union([chamfered_plate(upper, [], MAG_HALF, 1.0), chamfered_plate(lower, [], 12.0, 1.5), chamfered_plate(foot, [], 13.5, 1.5)])
    # The slot the stop screw runs in: the magazine can rise MAG_TRAVEL and no more, and cannot drop out.
    m = m.cut(box(MAG_PIN[0] - 1.8, MAG_PIN[0] + 1.8, MAG_PIN[1] - MAG_TRAVEL - 2.2, MAG_PIN[1] + 2.0, -MAG_HALF - 1, MAG_HALF + 1))
    # Magnet in the top, under sensor 2.
    m = m.cut(rod_y(238 + RX, 0, MAGNET_D, rest_top - MAGNET_DEEP, rest_top + 1))
    # Ribs down both faces of the part that shows. Each groove's roof slopes, so it prints standing up.
    for y in (-37, -44, -51, -58, -65, -72):
        xa, xb = x0 + 4 + lean(y), x1 - 4 + lean(y)
        for sign in (1, -1):
            tri = [(y, sign * 12.1), (y, sign * 10.4), (y + 1.7, sign * 12.1)]
            m = m.cut(section_x(tri, xa, xb))
    return m


# ------------------------------------------------------------------ the phone clamp

CH_X0, CH_X1 = CLAMP_X + 13.5, CLAMP_X + 28.5     # the channel the phone's lower edge sits in (15 mm)
CH_FLOOR = 70.0
LEG_X = (CLAMP_X + 30.75, CLAMP_X + 38.75)        # the jaw's two legs: behind the phone
LEG_Z = (26.25, 34.25)
LEG_LEN = 116.0
PEG_X = CLAMP_X + 34.75


def make_clamp_base():
    """The bottom jaw. It sits over the top of the body like a saddle and is screwed in from each side. The
    phone's lower long edge rests in the channel. Two square holes guide the legs of the top jaw."""
    sx0, sx1 = CLAMP_X, CLAMP_X + 43.0
    inner = T_BODY + 0.3
    skirt = inner + 4.0
    block = box(sx0, sx1, 34, 66, -skirt, skirt)
    # The slot that fits over the body: straight sides, then in at 45 degrees to a flat that rests on the rail.
    k = RAIL_HALF + 0.4
    slot = [(33, -inner), (49.12, -inner), (49.12 + inner - k, -k), (RAIL_TOP + 0.2, -k),
            (RAIL_TOP + 0.2, k), (49.12 + inner - k, k), (49.12, inner), (33, inner)]
    block = block.cut(section_x(slot, sx0 - 1, sx1 + 1))
    fx0, fx1 = CLAMP_X + 10, CLAMP_X + 41
    floor = box(fx0, fx1, 66, CH_FLOOR, -45, 45)
    wedge = cq.Workplane("YZ").polyline([(66 - (45 - skirt), skirt), (66, skirt), (66, 45)]).close().extrude(fx1 - fx0).translate((fx0, 0, 0))
    lips = [box(fx0, CH_X0, CH_FLOOR, CH_FLOOR + 4, -45, 45),                 # screen side: low, so it hides little
            box(CH_X1, CH_X1 + 3.5, CH_FLOOR, CH_FLOOR + 9, -23.5, 23.5)]    # camera side, between the guides
    guides = [box(CH_X1, fx1, 66, 86, 23.5, 37), box(CH_X1, fx1, 66, 86, -37, -23.5)]
    pegs = [rod_z(PEG_X, 78, 4.2, 37, 43), rod_z(PEG_X, 78, 4.2, -43, -37), rod_z(PEG_X, 78, 6.4, 41.5, 43), rod_z(PEG_X, 78, 6.4, -43, -41.5)]
    c = union([block, floor, wedge, wedge.mirror("XY")] + lips + guides + pegs)
    for sign in (1, -1):
        z0, z1 = sorted((sign * (LEG_Z[0] - 0.25), sign * (LEG_Z[1] + 0.25)))
        c = c.cut(box(LEG_X[0] - 0.25, LEG_X[1] + 0.25, 32, 90, z0, z1))
    for (x, y) in CLAMP_SCREWS:
        c = c.cut(rod_z(x, y, SCREW_CLEAR, -skirt - 1, skirt + 1))
    # Ridges on the pad the phone rests on, and on the part of each skirt that shows behind the channel.
    for z in range(-40, 41, 8):
        c = c.cut(box(CH_X0 - 0.01, CH_X1 + 0.01, CH_FLOOR - 0.8, CH_FLOOR + 0.01, z - 1, z + 1))
    for x in (CLAMP_X + 2.2, CLAMP_X + 5.6):
        for sign in (1, -1):
            z0, z1 = sorted((sign * (skirt - 0.9), sign * (skirt + 1)))
            c = c.cut(box(x, x + 1.8, 44, 62, z0, z1))
    return c


def make_clamp_jaw(phone_width=76.0):
    """The top jaw: a bar with a lip that hooks over the phone's top edge, on two legs that slide down through
    the base. Nothing sticks up above it. Rubber bands from its pegs to the pegs on the base pull it down.
    Drawn for a phone `phone_width` wide; it takes anything from about 58 to 95 mm."""
    top = CH_FLOOR + phone_width + 4
    bar = box(LEG_X[0], LEG_X[1], top - 12, top, -LEG_Z[1], LEG_Z[1])
    legs = [box(LEG_X[0], LEG_X[1], top - 6 - LEG_LEN, top - 6, LEG_Z[0], LEG_Z[1]),
            box(LEG_X[0], LEG_X[1], top - 6 - LEG_LEN, top - 6, -LEG_Z[1], -LEG_Z[0])]
    arm = box(CH_X0 - 3.5, LEG_X[0], top - 4, top, -22, 22)
    # The lip slopes at 45 degrees underneath, so the jaw prints lying on its back without support.
    lip = prism([(CH_X0 - 3.5, top - 9), (CH_X0, top - 9), (CH_X0 + 5, top - 4), (CH_X0 - 3.5, top - 4)], -22, 22)
    pegs = [rod_z(PEG_X, top - 6, 4.2, LEG_Z[1], LEG_Z[1] + 6), rod_z(PEG_X, top - 6, 4.2, -LEG_Z[1] - 6, -LEG_Z[1]),
            rod_z(PEG_X, top - 6, 6.4, LEG_Z[1] + 4.5, LEG_Z[1] + 6), rod_z(PEG_X, top - 6, 6.4, -LEG_Z[1] - 6, -LEG_Z[1] - 4.5)]
    j = union([bar, arm, lip] + legs + pegs)
    for z in range(-16, 17, 8):                                                  # ridges on the pad
        j = j.cut(box(CH_X0 + 5, LEG_X[0] - 1, top - 4.01, top - 3.2, z - 1, z + 1))
    return j



# ------------------------------------------------------------------ build, check, export

def volume(shape):
    return shape.val().Volume()


def overlap(a, b):
    try:
        return a.intersect(b).val().Volume()
    except Exception:
        return 0.0


PRINT_AS = {}


def lay_flat(name, shape):
    """Turn a part the way it should sit on the printer, resting on z = 0."""
    if name.startswith("body_B"):
        s = shape.rotate((0, 0, 0), (1, 0, 0), 180)                 # inside face down, like side A already is
    elif name in ("clamp_base", "magazine"):
        s = shape.rotate((0, 0, 0), (1, 0, 0), 90)                  # upright: Y becomes the printer's Z
    elif name in ("clamp_jaw", "muzzle"):
        s = shape.rotate((0, 0, 0), (0, 1, 0), 90)                  # on its front face (the jaw: on its back)
    elif name == "barrel_shroud":
        s = shape.rotate((0, 0, 0), (0, 1, 0), 90)                  # standing on its front end
    elif name == "stand_head":
        s = shape.rotate((0, 0, 0), (0, 1, 0), -90)                 # on its back face
    elif name in PRINT_AS:
        s = PRINT_AS[name]                                          # the legs: flat, the face that meets the head down
    else:
        s = shape                                                   # side A, trigger: as drawn
    bb = s.val().BoundingBox()
    return s.translate((-bb.xmin, -bb.ymin, -bb.zmin))


def main():
    os.makedirs(os.path.join(HERE, "print"), exist_ok=True)
    os.makedirs(os.path.join(HERE, "assembly"), exist_ok=True)
    for folder in ("print", "assembly"):
        for f in os.listdir(os.path.join(HERE, folder)):
            if f.endswith(".stl"):
                os.remove(os.path.join(HERE, folder, f))

    body = make_body()
    parts = split_body(body)
    trigger = make_trigger()
    parts["barrel_shroud"] = make_shroud()
    parts["muzzle"] = make_muzzle()
    parts["trigger"] = turned(trigger, REST_DEG)
    parts["magazine"] = make_magazine()
    parts["clamp_base"] = make_clamp_base()
    parts["clamp_jaw"] = make_clamp_jaw()
    leg = make_stand_leg()
    parts["stand_head"] = make_stand_head()
    parts["stand_leg_R"] = leg_at(leg, LEG_DOWN, 1)
    parts["stand_leg_L"] = leg_at(leg, LEG_DOWN, -1)
    PRINT_AS["stand_leg_R"] = leg
    PRINT_AS["stand_leg_L"] = leg.mirror("XY").rotate((0, 0, 0), (1, 0, 0), 180)

    report = {"parts": {}, "checks": {}, "marks": {}}
    for name, shape in parts.items():
        flat = lay_flat(name, shape)
        cq.exporters.export(flat, os.path.join(HERE, "print", name + ".stl"), tolerance=0.03, angularTolerance=0.12)
        cq.exporters.export(shape, os.path.join(HERE, "assembly", name + ".stl"), tolerance=0.04, angularTolerance=0.15)
        size = trimesh.load(os.path.join(HERE, "print", name + ".stl")).extents          # measured from the file itself
        report["parts"][name] = {"volume_cm3": round(volume(shape) / 1000, 1), "on_the_bed_mm": [round(float(v), 1) for v in size]}

    # A stand-in phone for the pictures.
    phone = box(CH_X1 - 9, CH_X1, CH_FLOOR, CH_FLOOR + 76, -80, 80)       # resting against the camera-side lip
    cq.exporters.export(phone, os.path.join(HERE, "assembly", "_phone.stl"), tolerance=0.05)

    # ---- does anything collide?
    pin = rod_z(MAG_PIN[0], MAG_PIN[1], 3.0, -T_WELL, T_WELL)
    mag_up = parts["magazine"].translate((0, MAG_TRAVEL, 0))
    c = report["checks"]
    c["trigger_at_rest_hits_body_mm3"] = round(overlap(body, turned(trigger, REST_DEG)), 2)
    c["trigger_pulled_hits_body_mm3"] = round(overlap(body, turned(trigger, PULL_DEG)), 2)
    c["trigger_halfway_hits_body_mm3"] = round(overlap(body, turned(trigger, (REST_DEG + PULL_DEG) / 2)), 2)
    c["magazine_at_rest_hits_body_mm3"] = round(overlap(body, parts["magazine"]), 2)
    c["magazine_up_hits_body_mm3"] = round(overlap(body, mag_up), 2)
    c["magazine_at_rest_hits_its_pin_mm3"] = round(overlap(pin, parts["magazine"]), 2)
    c["magazine_up_hits_its_pin_mm3"] = round(overlap(pin, mag_up), 2)
    c["shroud_hits_body_mm3"] = round(overlap(body, parts["barrel_shroud"]), 2)
    c["muzzle_hits_shroud_mm3"] = round(overlap(parts["barrel_shroud"], parts["muzzle"]), 2)
    c["clamp_base_hits_body_mm3"] = round(overlap(body, parts["clamp_base"]), 2)
    c["jaw_hits_clamp_base_mm3"] = round(overlap(parts["clamp_base"], parts["clamp_jaw"]), 2)
    c["jaw_hits_body_mm3"] = round(overlap(body, parts["clamp_jaw"]), 2)
    for w in (58.0, 95.0):                                    # the smallest and largest phone it is meant for
        jw = make_clamp_jaw(w)
        c[f"jaw_at_{int(w)}mm_hits_base_mm3"] = round(overlap(parts["clamp_base"], jw), 2)
        c[f"jaw_at_{int(w)}mm_hits_body_mm3"] = round(overlap(body, jw), 2)
        leg_top = CH_FLOOR + w + 4 - 6
        c[f"jaw_at_{int(w)}mm_leg_in_guide_mm"] = round(min(86.0, leg_top) - max(43.3, leg_top - LEG_LEN), 1)
    c["phone_hits_clamp_mm3"] = round(overlap(parts["clamp_base"], phone) + overlap(parts["clamp_jaw"], phone), 2)

    # ---- the stand
    head, shroud, muzzle = parts["stand_head"], parts["barrel_shroud"], parts["muzzle"]
    gun = [shroud, muzzle, body]
    screws = stand_screws()

    def legs(fold):
        return [leg_at(leg, fold, 1), leg_at(leg, fold, -1)]

    def hits(these, those):
        return round(sum(overlap(a, b) for a in these for b in those), 2)

    def moved(shapes, d):
        return [sh.translate((d, 0, 0)) for sh in shapes]
    down, up = legs(LEG_DOWN), legs(LEG_UP)
    swing = (20, 30, 40, 55, 65, 72, 80)                                 # angles between open and folded
    # Pushed home it touches nothing but the rail; the legs touch nothing in either position or on the way.
    c["stand_head_home_hits_gun_mm3"] = hits([head], gun)
    c["stand_legs_down_hit_gun_or_head_mm3"] = hits(down, gun + [head])
    c["stand_legs_folded_hit_gun_or_head_mm3"] = hits(up, gun + [head])
    c["stand_legs_swinging_hit_gun_or_head_mm3"] = round(sum(hits(legs(a), gun + [head]) for a in swing), 2)
    c["stand_legs_hit_each_other_mm3"] = round(sum(overlap(*legs(a)) for a in (LEG_DOWN, 45, LEG_UP)), 2)
    c["stand_screws_hit_legs_mm3"] = round(sum(hits(legs(a), screws) for a in (LEG_DOWN,) + swing + (LEG_UP,)), 2)
    # The two clicks. Open: the pin has to push past the tooth on the leg's spring finger. Folded: the far end
    # of the leg has to spring over the ridge on a fin under the barrel.
    click_at = TOOTH_A - 180.0                                        # the leg's angle when the pin is on the tooth
    c["stand_open_click_is_at_deg_from_open"] = round(click_at - LEG_DOWN, 1)      # the pin is on the tooth from open to twice this
    c["stand_open_click_pin_on_tooth_mm3"] = hits(legs(click_at), screws)
    c["stand_open_click_reach_mm"] = round(CLICK - (SCREW_CLEAR - 3.0) / 2, 2)
    c["stand_folding_leg_passes_behind_muzzle_cap_by_mm"] = round(MUZZLE_BACK - (HINGE[0] + FINGER_TOP), 2)
    c["stand_folded_clip_leg_on_ridge_mm3"] = hits(legs(LEG_UP - 2.5), [shroud])
    c["stand_folded_clip_reach_mm"] = KEEP_BITE
    c["stand_leg_stops_folding_at_deg"] = next((a / 10 for a in range(900, 960) if hits(legs(a / 10), [shroud]) > 0), None)
    # On and off: with the legs down it slides past the muzzle; the catch bites; the rail's end stops it.
    whole = [head] + down + screws
    c["stand_sliding_off_legs_down_hits_muzzle_mm3"] = round(sum(hits(moved(whole, d), [muzzle]) for d in (3, 8, 14, 24, 40, 70)), 2)
    c["stand_sliding_off_legs_folded_hits_muzzle_mm3"] = round(sum(hits(moved(up, d), [muzzle]) for d in (3, 8, 14)), 2)
    c["stand_catch_bites_when_1mm_out_mm3"] = round(overlap(shroud, head.translate((1.0, 0, 0))), 3)
    c["stand_pushed_past_its_stop_by_1mm_mm3"] = round(overlap(shroud, head.translate((-1.0, 0, 0))), 2)
    c["stand_catch_bite_mm"] = CATCH_BITE
    # Standing: the feet are on the plane the grip stands on.
    boxes = [sh.val().BoundingBox() for sh in down]
    lowest = min(shape.val().BoundingBox().ymin for n, shape in parts.items() if not n.startswith("stand"))
    feet = [sh.intersect(box(300, 900, GRIP_BASE[0][0] - 1, GRIP_BASE[0][0] + 0.6, -300, 300)).val().BoundingBox() for sh in down]
    foot_x = (feet[0].xmin + feet[0].xmax) / 2
    foot_z = max(abs(f.zmin) for f in feet + [feet[0]]), max(abs(f.zmax) for f in feet)
    c["stand_feet_y_mm"] = round(min(b.ymin for b in boxes), 2)
    c["lowest_point_of_the_gun_without_it_y_mm"] = round(lowest, 2)          # the foot of the grip
    c["stand_feet_apart_mm"] = round(max(b.zmax for b in boxes) - min(b.zmin for b in boxes), 1)
    c["stand_foot_size_mm"] = [round(feet[0].xlen, 1), round(feet[0].zlen, 1)]
    c["stand_to_grip_foot_mm"] = round(foot_x - (GRIP_BASE[0][1] + GRIP_BASE[0][2]) / 2, 0)
    # Folded: how wide, how far below the barrel, how close to it.
    folded = [head] + up
    fb = [sh.val().BoundingBox() for sh in folded]
    c["stand_folded_width_mm"] = round(max(b.zmax for b in fb) - min(b.zmin for b in fb), 1)
    c["barrel_width_mm"] = 2 * SHROUD_R
    c["stand_folded_hangs_below_barrel_mm"] = round((BARREL_Y - SHROUD_R) - min(b.ymin for b in fb), 1)
    c["stand_folded_reaches_back_to_x_mm"] = round(min(b.xmin for b in fb), 1)
    c["handguard_front_x_mm"] = BODY_END
    lift = next((d / 10 for d in range(1, 40) if hits([sh.translate((0, d / 10, 0)) for sh in up], [turned_x([(BODY_END, 0), (BODY_END, SHROUD_R), (SHROUD_END, SHROUD_R), (SHROUD_END, 0)])]) > 0), None)
    c["stand_folded_legs_gap_to_barrel_mm"] = lift
    c["stand_open_width_mm"] = c["stand_feet_apart_mm"]
    # Where the weight is, taking every printed part as equally dense and adding a 200 g phone: it has to lie
    # between the grip's foot and the stand, or the gun tips over.
    dense = 0.55e-3                                                           # grams per cubic millimetre, as printed (walls and sparse fill)
    centres = [(volume(shape) * dense, shape.val().Center()) for shape in parts.values()]
    masses = [(m, p.x, p.y, p.z) for m, p in centres] + [(200.0, CH_X1 - 4.5, CH_FLOOR + 38.0, 0.0)]
    total = sum(m[0] for m in masses)
    cgx, cgy, cgz = (sum(m[0] * m[k] for m in masses) / total for k in (1, 2, 3))
    c["weight_with_phone_g_roughly"] = round(total, 0)
    c["stand_weight_g_roughly"] = round(sum(volume(parts[n]) for n in parts if n.startswith("stand")) * 1.0e-3, 0)   # these three print solid
    c["centre_of_weight_x_mm"] = round(cgx, 0)
    c["grip_foot_x_mm"] = [GRIP_BASE[0][1], GRIP_BASE[0][2]]
    c["share_of_weight_on_the_stand"] = round((cgx - (GRIP_BASE[0][1] + GRIP_BASE[0][2]) / 2) / c["stand_to_grip_foot_mm"], 2)
    # How far can it lean sideways before it falls over? It would roll about the line from the edge of the
    # grip's foot to the outside of a stand foot, so: how far inside that line the weight is, against how high.
    floor_y = GRIP_BASE[0][0]
    edges = []
    for side in (1, -1):
        ax, az = GRIP_BASE[0][2], side * GRIP_BASE[0][3]
        bx, bz = foot_x, side * c["stand_feet_apart_mm"] / 2
        edges.append(abs((bx - ax) * (cgz - az) - (bz - az) * (cgx - ax)) / math.hypot(bx - ax, bz - az))
    c["centre_of_weight_above_the_table_mm"] = round(cgy - floor_y, 0)
    c["centre_of_weight_off_centre_mm"] = round(cgz, 1)
    c["leans_this_far_sideways_before_falling_deg"] = round(math.degrees(math.atan2(min(edges), cgy - floor_y)), 0)

    # ---- how close does each magnet get to its sensor?
    def arm_magnet(deg):
        dx, dy = 3.0, 25 - PIVOT[1]                        # centre of the magnet, 1 mm inside the arm's front face
        a = math.radians(deg)
        return (PIVOT[0] + dx * math.cos(a) - dy * math.sin(a), PIVOT[1] + dx * math.sin(a) + dy * math.cos(a))
    s1 = (182 + RX + HALL_T / 2, 20.5 + HALL_W / 2)
    s2 = (236 + RX + HALL_H / 2, 31 + HALL_T / 2)
    for label, deg in (("rest", REST_DEG), ("pulled", PULL_DEG)):
        mx, my = arm_magnet(deg)
        c[f"trigger_magnet_to_sensor_{label}_mm"] = round(math.hypot(s1[0] - mx, s1[1] - my), 1)
    rest_top = MAG_SLOT[2] - MAG_TRAVEL
    c["magazine_magnet_to_sensor_rest_mm"] = round(s2[1] - (rest_top - 1), 1)
    c["magazine_magnet_to_sensor_up_mm"] = round(s2[1] - (rest_top + MAG_TRAVEL - 1), 1)
    c["magazine_shoulder_stops_short_of_the_well_mm"] = round(-12 - (MAG_SHOULDER + MAG_TRAVEL), 1)
    c["overall_length_mm"] = OVERALL
    c["screws_closing_the_body"] = len(SCREWS)
    every = SCREWS + [PIVOT_SCREW, PIN_SCREW]
    c["m3x20_screws"] = sum(1 for s in every if s[3] == 20)
    c["m3x25_screws"] = sum(1 for s in every if s[3] == 25)
    # The grip, for a hand: how far round it is at the palm, and from the back of the grip to the trigger.
    cx, a, b = grip_at(-55)
    h = ((a - b) / (a + b)) ** 2
    c["grip_girth_at_the_palm_mm"] = round(math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h))), 0)
    cx, a, b = grip_at(-10)
    c["grip_back_to_trigger_mm"] = round(PIVOT[0] - 6 - (cx - a), 0)
    c["width_mm"] = {"stock": 2 * T_STOCK, "receiver_and_handguard": 2 * T_BODY, "magazine_block": 2 * T_WELL,
                     "trigger_guard": 2 * T_GUARD, "grip_at_the_palm": round(2 * grip_at(-55)[2], 1)}

    # Where things are, for the pictures.
    m1 = arm_magnet(REST_DEG)
    report["marks"] = {
        "magnet1": [m1[0], m1[1]], "magnet1_tilt_deg": REST_DEG, "magnet2": [238 + RX, rest_top - 1.1],
        "sensor1": list(s1), "sensor2": list(s2), "pivot": list(PIVOT), "pin": list(MAG_PIN),
        "spring": [153 + RX, 17.5], "board": [BAY[0] + 13.25, (BAY[2] + BAY[3]) / 2], "usb": [BAY[0] + 20, (BAY[2] + BAY[3]) / 2],
        "cable_slot": [(CABLE_SLOT[0] + CABLE_SLOT[1]) / 2, RAIL_TOP], "bay": list(BAY), "post": list(POST),
        "screws": [[s[0], s[1], s[2]] for s in every],
        "wire": [182 + RX, BAY[0] + 2, 36], "screen": [CH_X1 - 9.1, CH_FLOOR + 38], "length": OVERALL,
        "trigger_blade": [PIVOT[0] - 3, -14], "clamp_x": CLAMP_X + 21, "rib": [RIB_X[0] + 3, BARREL_Y],
        "grip": [list(grip_at(y)) + [y] for y in (-20, -43, -55, -64, -85, -99)],
        "stand": {"x": list(STAND_X), "rail_x": list(STAND_RAIL_X), "rail_y": RAIL_FLOOR_Y, "catch_x": CATCH_X,
                  "foot_y": GRIP_BASE[0][0], "foot_x": foot_x, "foot_z": c["stand_feet_apart_mm"] / 2, "top_y": RAIL_NECK_Y,
                  "grip_foot_x": (GRIP_BASE[0][1] + GRIP_BASE[0][2]) / 2, "hinge": list(HINGE), "splay": STAND_SPLAY,
                  "down": LEG_DOWN, "up": LEG_UP, "pin_r": PIN_R, "leg_t": LEG_T + LEG_GAP, "keeper_x": list(KEEPER_X),
                  "head_bottom": HEAD_BOTTOM},
    }
    json.dump(report, open(os.path.join(HERE, "report.json"), "w"), indent=1)

    asm = cq.Assembly()
    for name, shape in parts.items():
        asm.add(shape, name=name)
    asm.save(os.path.join(HERE, "blaster.step"))
    print(json.dumps(report["checks"], indent=1))


if __name__ == "__main__":
    main()
