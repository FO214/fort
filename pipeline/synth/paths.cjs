// Camera paths through a building: the scan walk, a second "play" walk, and
// scattered held-out viewpoints for testing localisation.
//
// A pose is { t, x, y, z, heading_deg, pitch_deg, roll_deg, steps } in the
// game's convention: metres, x right, y up the page, z height above the floor,
// heading 0 = +y and growing clockwise, pitch positive when looking up.
'use strict';

const { rng, loopRect, solids, clearance, rayDepth, roomAt } = require('./building.cjs');

const STEP_M = 0.7;

function doorCentre(d) {
  return [(d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2];
}

// Waypoints for going into a room from the corridor, round it, and back out.
// The walker goes round a loop that keeps `inset` from the walls: far enough
// that the camera is never pressed up against one (a wall half a metre away
// fills the picture with blur), and with enough sideways movement that
// everything in the room is seen from more than one place. In a shallow
// room the loop is thin, at the room's mid-line.
function visit(b, room, door, corridorY, opts) {
  const [dx, dy] = doorCentre(door);
  const up = door.side === 's';          // the room lies above its door
  const shallow = room.y1 - room.y0 < 3.2;
  const lp = loopRect(room, dx, shallow ? opts.shallowInset : opts.inset, shallow ? opts.shallowLong : opts.maxLong);
  const nearY = up ? lp.y0 : lp.y1;
  const farY = up ? lp.y1 : lp.y0;
  const enter = [Math.min(Math.max(dx, lp.x0), lp.x1), nearY];
  let corners = [[lp.x1, nearY], [lp.x1, farY], [lp.x0, farY], [lp.x0, nearY]];
  if (opts.reverse) corners = corners.reverse();
  const pts = [[dx, corridorY], [dx, dy], enter, ...corners, enter, [dx, dy], [dx, corridorY]];
  // Drop repeats (a loop corner can coincide with the entry point).
  return pts.filter((p, i) => i === 0 || Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 0.05);
}

function roomOf(b, door) {
  return b.rooms.find((r) => r.id === door.room);
}

// The scan: every room once, and part of the corridor twice so the path
// closes on itself.
function scanWaypoints(b) {
  const opts = { inset: 0.8, maxLong: b.loop_max_m, shallowInset: 0.95, shallowLong: 1.6 };
  const pts = [];
  const c = b.corridor;
  if (c.kind === 'line') {
    pts.push([c.x0, c.y]);
    const doors = [...b.doors].sort((p, q) => doorCentre(p)[0] - doorCentre(q)[0]);
    for (const d of doors) pts.push(...visit(b, roomOf(b, d), d, c.y, opts));
    pts.push([c.x1, c.y], [c.x1, c.y + 0.22], [c.x0 + 0.3, c.y + 0.22]);
  } else {
    const south = b.doors.filter((d) => Math.abs(doorCentre(d)[1] - c.y0) < 1.0).sort((p, q) => doorCentre(p)[0] - doorCentre(q)[0]);
    const north = b.doors.filter((d) => Math.abs(doorCentre(d)[1] - c.y1) < 1.0).sort((p, q) => doorCentre(q)[0] - doorCentre(p)[0]);
    pts.push([c.x0, c.y0]);
    for (const d of south) pts.push(...visit(b, roomOf(b, d), d, c.y0, opts));
    pts.push([c.x1, c.y0], [c.x1, c.y1]);
    for (const d of north) pts.push(...visit(b, roomOf(b, d), d, c.y1, opts));
    pts.push([c.x0, c.y1], [c.x0 + 0.15, c.y0 + 0.15], [c.x0 + 5.0, c.y0 + 0.15]);
  }
  return pts;
}

// The play walk: a different route. It starts somewhere else, visits only
// some rooms, goes round them the other way and nearer the walls, and keeps
// to the other side of the corridor.
function walkWaypoints(b) {
  const opts = { inset: 0.68, maxLong: b.loop_max_m + 0.24, shallowInset: 0.85, shallowLong: 2.2, reverse: true };
  const pts = [];
  const c = b.corridor;
  if (c.kind === 'line') {
    const y = c.y - 0.25;
    pts.push([c.x1 - 0.4, y]);
    const doors = [...b.doors].sort((p, q) => doorCentre(q)[0] - doorCentre(p)[0]);
    for (const d of doors.filter((_, i) => i % 2 === 0)) pts.push(...visit(b, roomOf(b, d), d, y, opts));
    pts.push([c.x0 + 0.4, y], [c.x0 + 0.4, c.y + 0.3], [c.x0 + 5.0, c.y + 0.3]);
  } else {
    const yN = c.y1 + 0.2;
    const yS = c.y0 - 0.2;
    const north = b.doors.filter((d) => Math.abs(doorCentre(d)[1] - c.y1) < 1.0).sort((p, q) => doorCentre(p)[0] - doorCentre(q)[0]);
    const south = b.doors.filter((d) => Math.abs(doorCentre(d)[1] - c.y0) < 1.0).sort((p, q) => doorCentre(q)[0] - doorCentre(p)[0]);
    pts.push([c.x0 + 2.0, yN]);
    for (const d of north.filter((_, i) => i % 2 === 0)) pts.push(...visit(b, roomOf(b, d), d, yN, opts));
    pts.push([c.x1 + 0.15, yN], [c.x1 + 0.15, yS]);
    for (const d of south.filter((_, i) => i % 2 === 1)) pts.push(...visit(b, roomOf(b, d), d, yS, opts));
    pts.push([c.x0 + 3.0, yS]);
  }
  return pts;
}

// Round each corner with a short curve so the walker does not turn on the spot.
function roundCorners(pts, cut) {
  const out = [pts[0]];
  for (let i = 1; i < pts.length - 1; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const [cx, cy] = pts[i + 1];
    const la = Math.hypot(ax - bx, ay - by);
    const lc = Math.hypot(cx - bx, cy - by);
    const da = Math.min(cut, la / 2);
    const dc = Math.min(cut, lc / 2);
    const p1 = [bx + ((ax - bx) / la) * da, by + ((ay - by) / la) * da];
    const p2 = [bx + ((cx - bx) / lc) * dc, by + ((cy - by) / lc) * dc];
    for (let k = 0; k <= 6; k++) {
      const u = k / 6;
      out.push([
        (1 - u) * (1 - u) * p1[0] + 2 * u * (1 - u) * bx + u * u * p2[0],
        (1 - u) * (1 - u) * p1[1] + 2 * u * (1 - u) * by + u * u * p2[1],
      ]);
    }
  }
  out.push(pts[pts.length - 1]);
  return out;
}

function cumulative(pts) {
  const s = [0];
  for (let i = 1; i < pts.length; i++) s.push(s[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return s;
}

function pointAt(pts, s, dist) {
  const d = Math.min(Math.max(dist, 0), s[s.length - 1]);
  let lo = 0;
  let hi = s.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (s[mid] <= d) lo = mid; else hi = mid;
  }
  const span = s[hi] - s[lo] || 1;
  const u = (d - s[lo]) / span;
  return [pts[lo][0] + (pts[hi][0] - pts[lo][0]) * u, pts[lo][1] + (pts[hi][1] - pts[lo][1]) * u];
}

function wrap180(a) {
  return ((a + 180) % 360 + 360) % 360 - 180;
}

// Turn waypoints into timed poses at `rate` per second. The walker looks
// roughly where they are going, sweeps their gaze from side to side, bobs
// with each step, never holds the phone perfectly level, and slows down to
// turn (the turn rate is capped, as it is for a person filming a room).
function walkPoses(b, waypoints, opts) {
  const rand = rng(opts.seed);
  const curve = roundCorners(waypoints, 0.35);
  const s = cumulative(curve);
  const length = s[s.length - 1];
  const ds = 0.02;
  const m = Math.floor(length / ds);
  // Direction of travel at each small step, smoothed over about a metre.
  const travel = [];
  let prev = null;
  for (let i = 0; i <= m; i++) {
    const a = pointAt(curve, s, i * ds - 0.45);
    const c = pointAt(curve, s, i * ds + 0.45);
    let h = (Math.atan2(c[0] - a[0], c[1] - a[1]) * 180) / Math.PI;
    if (prev !== null) h = prev + wrap180(h - prev);
    travel.push(h);
    prev = h;
  }
  // Time to reach each small step: walking pace, or slower where turning.
  const time = [0];
  for (let i = 1; i <= m; i++) {
    const turn = Math.abs(travel[i] - travel[i - 1]);
    time.push(time[i - 1] + Math.max(ds / opts.speed, turn / opts.turn_rate_deg));
  }
  const duration = time[m];
  const n = Math.floor(duration * opts.rate);
  const phase = [rand.range(0, 6.28), rand.range(0, 6.28), rand.range(0, 6.28), rand.range(0, 6.28)];
  const poses = [];
  let k = 0;
  for (let i = 0; i <= n; i++) {
    const t = i / opts.rate;
    while (k < m - 1 && time[k + 1] <= t) k++;
    const u = Math.min(Math.max((t - time[k]) / (time[k + 1] - time[k] || 1), 0), 1);
    const d = (k + u) * ds;
    const [x, y] = pointAt(curve, s, d);
    const heading = travel[k] + (travel[k + 1] - travel[k]) * u;
    const sweep = opts.sweep_deg * Math.sin((2 * Math.PI * t) / opts.sweep_period + phase[0])
      + 0.3 * opts.sweep_deg * Math.sin((2 * Math.PI * t) / (opts.sweep_period * 0.37) + phase[1]);
    const stepPhase = (d / STEP_M) * 2 * Math.PI;
    poses.push({
      t: Math.round(t * 1000) / 1000,
      x, y,
      z: opts.height + 0.025 * Math.sin(stepPhase),
      heading_deg: ((heading + sweep) % 360 + 360) % 360,
      pitch_deg: opts.pitch_deg + 6 * Math.sin((2 * Math.PI * t) / 7.3 + phase[2]),
      roll_deg: 2.5 * Math.sin((2 * Math.PI * t) / 5.1 + phase[3]) + 1.0 * Math.sin(stepPhase / 2),
      steps: Math.floor(d / STEP_M),
    });
  }
  return { poses, length, duration };
}

// Held-out viewpoints: anywhere a person could stand, at other heights and
// headings, and never a near copy of a scan frame.
function queryPoses(b, scanPoses, count, seed) {
  const rand = rng(seed);
  const list = solids(b);
  const out = [];
  let guard = 0;
  while (out.length < count && guard++ < 200000) {
    const x = rand.range(0.3, b.width - 0.3);
    const y = rand.range(0.3, b.depth - 0.3);
    if (clearance(b, x, y, list) < 0.45) continue;
    const heading = rand.range(0, 360);
    const hr = (heading * Math.PI) / 180;
    if (rayDepth(b, x, y, Math.sin(hr), Math.cos(hr), list) < 1.6) continue;
    const near = scanPoses.some((p) => Math.hypot(p.x - x, p.y - y) < 0.3 && Math.abs(wrap180(p.heading_deg - heading)) < 20);
    if (near) continue;
    out.push({
      x, y, z: rand.range(1.2, 1.6),
      heading_deg: heading,
      pitch_deg: rand.range(-10, 5),
      roll_deg: rand.range(-3, 3),
      room: roomAt(b, x, y),
    });
  }
  return out;
}

module.exports = { scanWaypoints, walkWaypoints, walkPoses, queryPoses, STEP_M };
