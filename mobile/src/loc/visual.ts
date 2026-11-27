/**
 * Camera positioning on a scanned map (docs/protocols.md, section 4).
 *
 * About once a second: take a small still, send it to the positioning
 * service with a guess of where we are, and hand the answer to the tracker
 * together with the moment the still was taken. The tracker does the rest:
 * it adds back what was walked and turned while the answer was on its way,
 * and carries the position on steps and the motion sensor in between.
 *
 * A frame the service cannot place (a blank wall, the floor, motion blur)
 * simply produces no fix. Nothing here guesses.
 */
import { useEffect } from 'react';
import { clock, tracking } from '../game/tracking';
import { useStore } from '../store';
import { grabFrame } from './camera';
import { FovMemory } from './fov';
import { priorFor, toMap } from './scale';

/** Between fixes once placed. */
const PERIOD_MS = 1000;
/** Before the first fix: ask more often, the player is waiting to start. */
const SEEK_MS = 450;
const TIMEOUT_MS = 5000;

/** What the loop has been doing, for tests and on-device debugging. */
export const locDebug = {
  sent: 0, placed: 0, refused: 0, errors: 0, lastReason: '' as string, lastSigma: 0, lastInliers: 0, fov: 0,
  /** Milliseconds: taking the last still, the service's own time on it, and the whole round trip. */
  lastGrabMs: 0, lastTookMs: 0, lastRoundMs: 0,
  /** Every round trip so far, for a test to summarise. */
  roundMs: [] as number[],
};
/** This camera's field of view, as far as the service has worked it out (see fov.ts). */
const fov = new FovMemory();
if (typeof window !== 'undefined') (window as unknown as { __loonieLoc?: unknown }).__loonieLoc = locDebug;

interface Answer {
  ok: boolean; reason?: string;
  x?: number; y?: number; z?: number; heading_deg?: number; pitch_deg?: number; inliers?: number; sigma_m?: number; took_ms?: number;
  fov_h_deg?: number;
  /** Whether the picture could tell its field of view (a flat wall seen square-on cannot). */
  fov_sure?: boolean;
}

/** Things only the phone knows about its camera, if it knows them. A test sets these for its simulated camera. */
interface CameraHints { fov_h_deg?: number; g?: [number, number, number] }
const hints = (): CameraHints => (typeof window !== 'undefined' ? (window as unknown as { __loonieCamera?: CameraHints }).__loonieCamera ?? {} : {});

async function post(url: string, token: string, path: string, body: unknown): Promise<Answer | null> {
  const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = setTimeout(() => ctl?.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${url}${path}`, {
      method: 'POST', signal: ctl?.signal,
      headers: { 'content-type': 'application/json', ...(token ? { authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body),
    });
    return res.ok ? ((await res.json()) as Answer) : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** One round: still, question, answer, fix. Returns whether it placed the player. */
export async function localiseOnce(): Promise<boolean> {
  const st = useStore.getState();
  if (!st.loc || !st.map || st.map.kind !== 'scan') return false;
  const began = clock();
  const frame = await grabFrame(clock);
  if (!frame) return false;
  const takenAt = frame.at;
  locDebug.lastGrabMs = Math.round((clock() - began) * 1000);
  const pose = tracking.pose();
  // The service answers in the scan's own metres; the map may have been resized since.
  const k = st.loc.scale && st.loc.scale > 0 ? st.loc.scale : 1;
  // The camera's field of view: what the phone says if it knows, else what has been learnt from earlier answers.
  const known = hints();
  const guess = known.fov_h_deg == null ? fov.next() : undefined;
  locDebug.sent++;
  const answer = await post(st.loc.url, st.loc.token, '/localize', {
    map_id: st.map.id,
    image_b64: frame.b64,
    t_capture_ms: Date.now(),
    ...(guess != null ? { fov_h_deg: guess } : {}),
    ...known,
    // Where we already think we are narrows the search; before the first fix there is nothing to offer.
    ...(pose.hasFix ? { prior: priorFor(pose.x, pose.y, pose.acc, k) } : {}),
  });
  locDebug.lastRoundMs = Math.round((clock() - began) * 1000);
  if (locDebug.roundMs.push(locDebug.lastRoundMs) > 600) locDebug.roundMs.shift();
  if (!answer) { locDebug.errors++; locDebug.lastReason = 'unreachable'; return false; }
  locDebug.lastTookMs = answer.took_ms ?? 0;
  if (!answer.ok || answer.x == null || answer.y == null) { locDebug.refused++; locDebug.lastReason = answer.reason ?? 'refused'; return false; }
  // The map may have changed under us while the answer was on its way (the mission ended, the host went back to the lobby).
  if (useStore.getState().map?.id !== st.map.id) return false;
  locDebug.placed++; locDebug.lastReason = ''; locDebug.lastSigma = answer.sigma_m ?? 0; locDebug.lastInliers = answer.inliers ?? 0;
  // A figure the service worked out by itself is one more vote; one we told it is not news.
  if (known.fov_h_deg == null && guess == null && answer.fov_sure !== false) fov.add(answer.fov_h_deg, answer.inliers ?? 0);
  locDebug.fov = fov.learnt ?? 0;
  const fix = toMap(answer.x, answer.y, answer.sigma_m ?? 0.3, k);
  tracking.onVisual({ k: 'visual', x: fix.x, y: fix.y, sigma: fix.sigma, heading: answer.heading_deg, at: takenAt });
  return true;
}

/** Runs the loop while `active`. One request at a time: a slow answer delays the next still rather than piling up. */
export function useVisualPositioning(active: boolean): void {
  const mapId = useStore((s) => s.map?.id);
  const url = useStore((s) => s.loc?.url);
  useEffect(() => {
    if (!active || !mapId || !url) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const loc = useStore.getState().loc;
    // Have the service load this map now, so the first real question is not the slow one.
    if (loc) void post(loc.url, loc.token, '/warm', { map_id: mapId });
    const round = async () => {
      if (stopped) return;
      const began = Date.now();
      await localiseOnce();
      if (stopped) return;
      const every = useStore.getState().visualFixAt > 0 ? PERIOD_MS : SEEK_MS;
      timer = setTimeout(round, Math.max(100, every - (Date.now() - began)));
    };
    void round();
    return () => { stopped = true; if (timer) clearTimeout(timer); };
  }, [active, mapId, url]);
}
