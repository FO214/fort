// Procedural single-floor buildings for the synthetic scans.
//
// Everything here is plain geometry in the game's top-view convention:
// metres, x to the right, y up the page, z up out of the floor. Headings are
// compass style (0 = +y, clockwise). No rendering happens in this file, so
// the same description drives both the pictures and the ground truth.
'use strict';

const WALL_HEIGHT = 2.6;
const WALL_THICKNESS = 0.12;
const DOOR_HEIGHT = 2.05;

// Small seeded generator (mulberry32) so a seed always gives the same building.
function rng(seed) {
  let a = seed >>> 0;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  next.range = (lo, hi) => lo + (hi - lo) * next();
  next.int = (lo, hi) => Math.floor(next.range(lo, hi + 1));
  next.pick = (list) => list[Math.floor(next() * list.length)];
  return next;
}

const r2 = (v) => Math.round(v * 100) / 100;

// A wall line is one straight run of wall; doors cut openings out of it.
// Returns the solid pieces left over, each as [x1, y1, x2, y2].
function cutWall(line, doors) {
  const [x1, y1, x2, y2] = line;
  const alongX = Math.abs(y2 - y1) < 1e-9;
  const lo = alongX ? Math.min(x1, x2) : Math.min(y1, y2);
  const hi = alongX ? Math.max(x1, x2) : Math.max(y1, y2);
  const fixed = alongX ? y1 : x1;
  const gaps = [];
  for (const d of doors) {
    const dAlongX = Math.abs(d.y2 - d.y1) < 1e-9;
    if (dAlongX !== alongX) continue;
    const dFixed = dAlongX ? d.y1 : d.x1;
    if (Math.abs(dFixed - fixed) > 1e-6) continue;
    const a = dAlongX ? Math.min(d.x1, d.x2) : Math.min(d.y1, d.y2);
    const b = dAlongX ? Math.max(d.x1, d.x2) : Math.max(d.y1, d.y2);
    if (b <= lo || a >= hi) continue;
    gaps.push([a, b]);
  }
  gaps.sort((p, q) => p[0] - q[0]);
  const pieces = [];
  let cursor = lo;
  for (const [a, b] of gaps) {
    if (a - cursor > 1e-6) pieces.push([cursor, a]);
    cursor = b;
  }
  if (hi - cursor > 1e-6) pieces.push([cursor, hi]);
  return pieces.map(([a, b]) => (alongX ? [r2(a), fixed, r2(b), fixed] : [fixed, r2(a), fixed, r2(b)]));
}

// A door in a wall that runs along x at height `y`, centred on `cx`.
function doorOnX(cx, y, width, room, side) {
  return { x1: r2(cx - width / 2), y1: y, x2: r2(cx + width / 2), y2: y, room, side };
}

// Wall-hugging furniture for one room, kept out of the strip the walker uses.
// `doorSide` is the wall the door is in ('s' or 'n'); nothing is put there.
// A shallow room has no space for furniture on the long wall opposite the
// door without the walker brushing past it, so there it only goes at the ends.
function furnish(rand, room, doorSide) {
  const { x0, y0, x1, y1 } = room;
  const half = WALL_THICKNESS / 2;
  const boxes = [];
  const heights = [0.45, 0.75, 1.1, 1.8, 2.0];
  const farY = doorSide === 's' ? y1 : y0;
  // Along the wall opposite the door.
  let x = x0 + half + rand.range(0.1, 0.6);
  while (x < x1 - half - 0.7 && boxes.length < 3) {
    const len = Math.min(rand.range(0.6, 1.5), x1 - half - 0.05 - x);
    const depth = rand.range(0.3, 0.45);
    if (rand() < 0.7 && y1 - y0 >= 3.2) {
      const ya = farY === y1 ? y1 - half - depth : y0 + half;
      boxes.push({ x0: r2(x), y0: r2(ya), x1: r2(x + len), y1: r2(ya + depth), h: rand.pick(heights) });
    }
    x += len + rand.range(0.5, 1.4);
  }
  // One box on each side wall, in the half of the room away from the door.
  const midY = (y0 + y1) / 2;
  for (const side of ['w', 'e']) {
    if (rand() < 0.6) {
      const depth = rand.range(0.3, 0.45);
      const span = Math.abs(farY - midY) - half - 0.6;
      const len = Math.min(rand.range(0.6, 1.2), span);
      if (len < 0.5) continue;
      const ya = farY === y1 ? farY - half - 0.5 - len : farY + half + 0.5;
      const xa = side === 'w' ? x0 + half : x1 - half - depth;
      boxes.push({ x0: r2(xa), y0: r2(ya), x1: r2(xa + depth), y1: r2(ya + len), h: rand.pick(heights) });
    }
  }
  return boxes;
}

// The loop a walker makes inside a room: a rectangle inset from the walls,
// no longer than `maxLong` so small offices do not eat the whole scan.
function loopRect(room, doorX, inset, maxLong) {
  let lx0 = room.x0 + inset;
  let lx1 = room.x1 - inset;
  const ly0 = Math.min(room.y0 + inset, (room.y0 + room.y1) / 2);
  const ly1 = Math.max(room.y1 - inset, (room.y0 + room.y1) / 2);
  if (lx1 - lx0 > maxLong) {
    const c = Math.min(Math.max(doorX, lx0 + maxLong / 2), lx1 - maxLong / 2);
    lx0 = c - maxLong / 2;
    lx1 = c + maxLong / 2;
  }
  return { x0: lx0, y0: ly0, x1: lx1, y1: ly1 };
}

function tableFor(rand, room, doorX, maxLong) {
  const lp = loopRect(room, doorX, 0.8, maxLong);
  const w = lp.x1 - lp.x0 - 1.1;
  const d = lp.y1 - lp.y0 - 1.1;
  if (w < 0.6 || d < 0.5) return null;
  const tw = Math.min(w, 1.6);
  const td = Math.min(d, 1.0);
  const cx = (lp.x0 + lp.x1) / 2;
  const cy = (lp.y0 + lp.y1) / 2;
  return { x0: r2(cx - tw / 2), y0: r2(cy - td / 2), x1: r2(cx + tw / 2), y1: r2(cy + td / 2), h: rand.pick([0.45, 0.75]) };
}

function finish(b, rand) {
  b.wall_height = WALL_HEIGHT;
  b.wall_thickness = WALL_THICKNESS;
  b.door_height = DOOR_HEIGHT;
  b.walls = [];
  for (const line of b.wall_lines) b.walls.push(...cutWall(line, b.doors));
  b.furniture = [];
  for (const room of b.rooms) {
    if (room.kind !== 'room') continue;
    const door = b.doors.find((d) => d.room === room.id);
    const doorX = (door.x1 + door.x2) / 2;
    b.furniture.push(...furnish(rand, room, door.side));
    const table = tableFor(rand, room, doorX, b.loop_max_m);
    if (table) b.furniture.push(table);
  }
  b.outline = [[0, 0], [b.width, 0], [b.width, b.depth], [0, b.depth]];
  return b;
}

// About 12 x 9 m: a hallway across the middle, three rooms above, two below.
function house(seed) {
  const rand = rng(seed);
  const W = r2(12 + rand.range(-0.3, 0.3));
  const D = r2(9 + rand.range(-0.3, 0.3));
  const hallW = r2(rand.range(1.55, 1.75));
  const hy0 = r2(D / 2 - hallW / 2 + rand.range(-0.25, 0.25));
  const hy1 = r2(hy0 + hallW);
  const topCuts = [0, r2(W / 3 + rand.range(-0.5, 0.5)), r2((2 * W) / 3 + rand.range(-0.5, 0.5)), W];
  const botCuts = [0, r2(W * 0.55 + rand.range(-0.8, 0.8)), W];
  const b = { name: 'house', seed, width: W, depth: D, loop_max_m: 3.0, rooms: [], doors: [], wall_lines: [] };
  b.rooms.push({ id: 'hall', kind: 'hall', x0: 0, y0: hy0, x1: W, y1: hy1 });
  b.wall_lines.push([0, 0, W, 0], [W, 0, W, D], [0, D, W, D], [0, 0, 0, D], [0, hy0, W, hy0], [0, hy1, W, hy1]);
  for (let i = 0; i < 3; i++) {
    const room = { id: `top${i}`, kind: 'room', x0: topCuts[i], y0: hy1, x1: topCuts[i + 1], y1: D };
    b.rooms.push(room);
    if (i > 0) b.wall_lines.push([topCuts[i], hy1, topCuts[i], D]);
    const cx = rand.range(room.x0 + 1.0, room.x1 - 1.0);
    b.doors.push(doorOnX(cx, hy1, rand.range(0.9, 1.0), room.id, 's'));
  }
  for (let i = 0; i < 2; i++) {
    const room = { id: `bot${i}`, kind: 'room', x0: botCuts[i], y0: 0, x1: botCuts[i + 1], y1: hy0 };
    b.rooms.push(room);
    if (i > 0) b.wall_lines.push([botCuts[i], 0, botCuts[i], hy0]);
    const cx = rand.range(room.x0 + 1.0, room.x1 - 1.0);
    b.doors.push(doorOnX(cx, hy0, rand.range(0.9, 1.0), room.id, 'n'));
  }
  b.corridor = { kind: 'line', y: (hy0 + hy1) / 2, x0: 0.7, x1: W - 0.7 };
  return finish(b, rand);
}

// About 18 x 10 m: a ring corridor round a core of two rooms, with a row of
// three offices above and three below. Walking the ring brings you back where you began.
function office(seed) {
  const rand = rng(seed);
  const W = r2(18 + rand.range(-0.4, 0.4));
  const D = r2(10 + rand.range(-0.2, 0.2));
  const rowD = 2.6;
  const legW = 1.3;
  const by = rowD;                 // top of the bottom row
  const ty = r2(D - rowD);         // bottom of the top row
  const cx0 = legW;
  const cx1 = r2(W - legW);
  const cy0 = r2(by + legW);
  const cy1 = r2(ty - legW);
  const b = { name: 'office', seed, width: W, depth: D, loop_max_m: 1.8, rooms: [], doors: [], wall_lines: [] };
  b.rooms.push(
    { id: 'legS', kind: 'hall', x0: 0, y0: by, x1: W, y1: cy0 },
    { id: 'legN', kind: 'hall', x0: 0, y0: cy1, x1: W, y1: ty },
    { id: 'legW', kind: 'hall', x0: 0, y0: by, x1: cx0, y1: ty },
    { id: 'legE', kind: 'hall', x0: cx1, y0: by, x1: W, y1: ty },
  );
  b.wall_lines.push(
    [0, 0, W, 0], [W, 0, W, D], [0, D, W, D], [0, 0, 0, D],
    [0, by, W, by], [0, ty, W, ty],
    [cx0, cy0, cx1, cy0], [cx0, cy1, cx1, cy1], [cx0, cy0, cx0, cy1], [cx1, cy0, cx1, cy1],
  );
  const topCuts = [0, r2(W / 3 + rand.range(-0.6, 0.6)), r2((2 * W) / 3 + rand.range(-0.6, 0.6)), W];
  const botCuts = [0, r2(W / 3 + rand.range(-0.6, 0.6)), r2((2 * W) / 3 + rand.range(-0.6, 0.6)), W];
  for (let i = 0; i < 3; i++) {
    const room = { id: `north${i}`, kind: 'room', x0: topCuts[i], y0: ty, x1: topCuts[i + 1], y1: D };
    b.rooms.push(room);
    if (i > 0) b.wall_lines.push([topCuts[i], ty, topCuts[i], D]);
    b.doors.push(doorOnX(rand.range(room.x0 + 1.2, room.x1 - 1.2), ty, rand.range(0.9, 1.0), room.id, 's'));
  }
  for (let i = 0; i < 3; i++) {
    const room = { id: `south${i}`, kind: 'room', x0: botCuts[i], y0: 0, x1: botCuts[i + 1], y1: by };
    b.rooms.push(room);
    if (i > 0) b.wall_lines.push([botCuts[i], 0, botCuts[i], by]);
    b.doors.push(doorOnX(rand.range(room.x0 + 1.2, room.x1 - 1.2), by, rand.range(0.9, 1.0), room.id, 'n'));
  }
  const coreCut = r2((cx0 + cx1) / 2 + rand.range(-1.0, 1.0));
  b.wall_lines.push([coreCut, cy0, coreCut, cy1]);
  const coreA = { id: 'core0', kind: 'room', x0: cx0, y0: cy0, x1: coreCut, y1: cy1 };
  const coreB = { id: 'core1', kind: 'room', x0: coreCut, y0: cy0, x1: cx1, y1: cy1 };
  b.rooms.push(coreA, coreB);
  b.doors.push(doorOnX(rand.range(coreA.x0 + 1.2, coreA.x1 - 1.2), cy0, rand.range(0.9, 1.0), coreA.id, 's'));
  b.doors.push(doorOnX(rand.range(coreB.x0 + 1.2, coreB.x1 - 1.2), cy1, rand.range(0.9, 1.0), coreB.id, 'n'));
  b.corridor = {
    kind: 'ring',
    x0: legW / 2, x1: W - legW / 2,
    y0: by + legW / 2, y1: ty - legW / 2,
  };
  return finish(b, rand);
}

// Rectangles a camera cannot be inside or see through: walls and furniture.
function solids(b) {
  const half = b.wall_thickness / 2;
  const list = [];
  for (const [x1, y1, x2, y2] of b.walls) {
    list.push({ x0: Math.min(x1, x2) - half, y0: Math.min(y1, y2) - half, x1: Math.max(x1, x2) + half, y1: Math.max(y1, y2) + half });
  }
  for (const f of b.furniture) list.push({ x0: f.x0, y0: f.y0, x1: f.x1, y1: f.y1 });
  return list;
}

// Distance from point p to the nearest solid, 0 if inside one.
function clearance(b, x, y, list = solids(b)) {
  let best = Infinity;
  for (const s of list) {
    const dx = Math.max(s.x0 - x, 0, x - s.x1);
    const dy = Math.max(s.y0 - y, 0, y - s.y1);
    best = Math.min(best, Math.hypot(dx, dy));
  }
  return best;
}

// How far a ray from (x, y) along (dx, dy) travels before it hits a solid.
function rayDepth(b, x, y, dx, dy, list = solids(b)) {
  let best = Infinity;
  for (const s of list) {
    let t0 = 0;
    let t1 = Infinity;
    for (const [o, d, lo, hi] of [[x, dx, s.x0, s.x1], [y, dy, s.y0, s.y1]]) {
      if (Math.abs(d) < 1e-12) {
        if (o < lo || o > hi) { t0 = Infinity; break; }
      } else {
        const a = (lo - o) / d;
        const c = (hi - o) / d;
        t0 = Math.max(t0, Math.min(a, c));
        t1 = Math.min(t1, Math.max(a, c));
      }
    }
    if (t0 <= t1 && t0 < best) best = t0;
  }
  return best;
}

function roomAt(b, x, y) {
  for (const room of b.rooms) {
    if (room.kind === 'room' && x > room.x0 && x < room.x1 && y > room.y0 && y < room.y1) return room.id;
  }
  for (const room of b.rooms) {
    if (room.kind === 'hall' && x > room.x0 && x < room.x1 && y > room.y0 && y < room.y1) return 'corridor';
  }
  return null;
}

module.exports = { rng, house, office, loopRect, solids, clearance, rayDepth, roomAt, WALL_HEIGHT, WALL_THICKNESS, DOOR_HEIGHT };
