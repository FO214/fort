/**
 * Where teammates and bullets appear on the camera view.
 *
 * Pure geometry, the same pinhole camera as the zombies (game/zombies.ts):
 * the map is flat, x right and y up, headings are compass-style, and heights
 * are metres above the floor.
 */
import { rad } from './geo';
import { CAMERA_HFOV_DEG, EYE_M, type Camera } from './zombies';

/** Nearer than this to the camera plane, a point is not drawn. */
const NEAR_M = 0.3;
/** A name tag floats this high: just over a standing person's head. */
export const TAG_HEIGHT_M = 2.0;
/** A gun is held about this high. */
export const MUZZLE_M = 1.25;
/** How long a tracer stays on screen, seconds. */
export const TRACER_S = 0.16;
/** The lit part of a tracer is this long, and runs from the gun to the hit in TRACER_S. */
const STREAK_M = 9;

interface CamSpace { right: number; up: number; depth: number }

function toCamera(x: number, y: number, heightM: number, cam: Camera): CamSpace {
  const dx = x - cam.x, dy = y - cam.y, h = rad(cam.heading);
  return { right: dx * Math.cos(h) - dy * Math.sin(h), up: heightM - EYE_M, depth: dx * Math.sin(h) + dy * Math.cos(h) };
}

function toScreen(p: CamSpace, cam: Camera): { sx: number; sy: number } {
  const focal = (cam.width / 2) / Math.tan(rad((cam.hfov ?? CAMERA_HFOV_DEG) / 2));
  const horizon = cam.height / 2 + focal * Math.tan(rad(cam.pitch));
  return { sx: cam.width / 2 + (focal * p.right) / p.depth, sy: horizon - (focal * p.up) / p.depth };
}

/** A point in the world on screen, or null when it is behind the camera. */
export function screenPoint(x: number, y: number, heightM: number, cam: Camera): { sx: number; sy: number; dist: number } | null {
  const p = toCamera(x, y, heightM, cam);
  if (p.depth < NEAR_M) return null;
  return { ...toScreen(p, cam), dist: Math.hypot(x - cam.x, y - cam.y) };
}

// ---- walls ------------------------------------------------------------------

export type Wall = readonly [number, number, number, number];

const orient = (ax: number, ay: number, bx: number, by: number, cx: number, cy: number) => (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);

/**
 * True if a wall stands between the two points. The same strict rule as the
 * server's Nav.clear: touching the end of a wall, or running along it, does
 * not count.
 */
export function wallBetween(walls: readonly Wall[], ax: number, ay: number, bx: number, by: number): boolean {
  const loX = Math.min(ax, bx), hiX = Math.max(ax, bx), loY = Math.min(ay, by), hiY = Math.max(ay, by);
  for (const [x1, y1, x2, y2] of walls) {
    if ((x1 < loX && x2 < loX) || (x1 > hiX && x2 > hiX) || (y1 < loY && y2 < loY) || (y1 > hiY && y2 > hiY)) continue;
    const d1 = orient(x1, y1, x2, y2, ax, ay), d2 = orient(x1, y1, x2, y2, bx, by);
    const d3 = orient(ax, ay, bx, by, x1, y1), d4 = orient(ax, ay, bx, by, x2, y2);
    if ((d1 > 0) !== (d2 > 0) && (d3 > 0) !== (d4 > 0) && d1 !== 0 && d2 !== 0 && d3 !== 0 && d4 !== 0) return true;
  }
  return false;
}

/**
 * True when a figure standing at (zx, zy) cannot be seen from (cx, cy): a wall
 * blocks the line to its middle and to both of its shoulders. One clear line
 * is enough to see it, so a zombie stepping through a doorway shows as soon
 * as part of it does.
 */
export function hiddenByWalls(walls: readonly Wall[], cx: number, cy: number, zx: number, zy: number, halfWidth = 0.3): boolean {
  if (walls.length === 0 || !wallBetween(walls, cx, cy, zx, zy)) return false;
  const dx = zx - cx, dy = zy - cy, d = Math.hypot(dx, dy) || 1;
  const sx = (-dy / d) * halfWidth, sy = (dx / d) * halfWidth;
  return wallBetween(walls, cx, cy, zx + sx, zy + sy) && wallBetween(walls, cx, cy, zx - sx, zy - sy);
}

/** How far a shot from (x, y) along `heading` flies before a wall stops it, up to `maxRange`. */
export function rayReach(walls: readonly Wall[], x: number, y: number, heading: number, maxRange: number): number {
  const h = rad(heading), dx = Math.sin(h) * maxRange, dy = Math.cos(h) * maxRange;
  let best = 1;
  for (const [x1, y1, x2, y2] of walls) {
    const wx = x2 - x1, wy = y2 - y1, denom = dx * wy - dy * wx;
    if (denom === 0) continue;
    const t = ((x1 - x) * wy - (y1 - y) * wx) / denom;        // along the shot
    const u = ((x1 - x) * dy - (y1 - y) * dx) / denom;        // along the wall
    if (t > 0 && t < best && u > 0 && u < 1) best = t;
  }
  return best * maxRange;
}

// ---- name tags --------------------------------------------------------------

export interface TagPlace { sx: number; sy: number; dist: number; /** 1 near, falling to 0.35 far away. */ weight: number }

/** Where a teammate's name tag goes, or null when they are behind the camera or off the sides. */
export function tagPlace(x: number, y: number, cam: Camera): TagPlace | null {
  const p = screenPoint(x, y, TAG_HEIGHT_M, cam);
  if (!p || p.sx < -60 || p.sx > cam.width + 60) return null;
  return { sx: p.sx, sy: p.sy, dist: p.dist, weight: Math.max(0.35, Math.min(1, 1.15 - p.dist / 60)) };
}

// ---- tracers ----------------------------------------------------------------

/** One shot, as the server tells it to the whole squad. */
export interface Shot { by: string; x: number; y: number; h: number; pitch: number; range: number; hit: number | null }
export interface LiveTracer extends Shot { key: number; /** 0 just fired, 1 about to vanish. */ age: number; mine: boolean }

/** Shots that are still glowing. Lives outside React state: it is read every frame. */
export class TracerBuffer {
  private items: (Shot & { key: number; at: number; mine: boolean })[] = [];
  private n = 0;

  add(shot: Shot, at: number, mine: boolean): void {
    this.items.push({ ...shot, key: ++this.n, at, mine });
    if (this.items.length > 48) this.items.shift();
  }

  live(now: number): LiveTracer[] {
    this.items = this.items.filter((t) => now - t.at < TRACER_S);
    return this.items.map(({ at, ...t }) => ({ ...t, age: Math.max(0, (now - at) / TRACER_S) }));
  }

  clear(): void { this.items = []; }
}

export interface ScreenLine { x1: number; y1: number; x2: number; y2: number }

/**
 * The lit streak of a tracer on screen, or null when none of it is in front
 * of the camera. The streak starts at the gun and reaches the end of the
 * shot as `age` goes from 0 to 1.
 *
 * A player's own shot starts just below and ahead of the camera, so it reads
 * as leaving their own gun rather than their forehead.
 */
export function tracerLine(t: Pick<LiveTracer, 'x' | 'y' | 'h' | 'pitch' | 'range' | 'age' | 'mine'>, cam: Camera): ScreenLine | null {
  const h = rad(t.h), climb = Math.tan(rad(t.pitch));
  const head = Math.min(t.range, Math.max(0.6, t.age * (t.range + STREAK_M)));
  const tail = Math.max(t.mine ? 0.5 : 0, head - STREAK_M);
  if (head - tail < 0.05) return null;
  const startH = t.mine ? EYE_M - 0.22 : MUZZLE_M;
  const at = (d: number) => toCamera(t.x + Math.sin(h) * d, t.y + Math.cos(h) * d, startH + climb * d, cam);
  let a = at(tail), b = at(head);
  if (a.depth < NEAR_M && b.depth < NEAR_M) return null;
  // Cut off whatever is behind the camera, so the line never wraps round.
  const clip = (inFront: CamSpace, behind: CamSpace): CamSpace => {
    const k = (NEAR_M - behind.depth) / (inFront.depth - behind.depth);
    return { right: behind.right + (inFront.right - behind.right) * k, up: behind.up + (inFront.up - behind.up) * k, depth: NEAR_M };
  };
  if (a.depth < NEAR_M) a = clip(b, a);
  if (b.depth < NEAR_M) b = clip(a, b);
  const p = toScreen(a, cam), q = toScreen(b, cam);
  // Entirely off one side: nothing to draw.
  if ((p.sx < 0 && q.sx < 0) || (p.sx > cam.width && q.sx > cam.width) || (p.sy < 0 && q.sy < 0) || (p.sy > cam.height && q.sy > cam.height)) return null;
  return { x1: p.sx, y1: p.sy, x2: q.sx, y2: q.sy };
}

// ---- smoothing ----------------------------------------------------------------

/**
 * Teammates' positions arrive ten times a second and are drawn thirty times a
 * second. This slides each one toward its newest position so a tag glides
 * instead of ticking.
 */
export class Glide {
  private at = new Map<string, { x: number; y: number }>();

  /** `dt` in seconds since the last call for this id. */
  move(id: string, x: number, y: number, dt: number): { x: number; y: number } {
    const p = this.at.get(id);
    if (!p || Math.hypot(x - p.x, y - p.y) > 6) { const fresh = { x, y }; this.at.set(id, fresh); return fresh; }
    const k = 1 - Math.exp(-dt / 0.12);
    p.x += (x - p.x) * k; p.y += (y - p.y) * k;
    return p;
  }

  keep(ids: Set<string>): void { for (const id of [...this.at.keys()]) if (!ids.has(id)) this.at.delete(id); }
}
