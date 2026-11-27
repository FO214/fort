/**
 * Which way the gun points: compass heading and up/down pitch.
 *
 * The compass knows where north is but is slow and jittery. The motion
 * sensor's attitude is fast and smooth but drifts and has no idea where
 * north is. So turning is taken from the attitude and the compass slowly
 * corrects the drift.
 *
 * Pure logic with an injected clock (seconds).
 */
import { angleDiffDeg, deg, norm360 } from './geo';

const COMPASS_TAU_S = 3;          // how quickly the compass corrects attitude drift
const VISUAL_GAIN = 0.6;          // how much of a camera fix's correction is taken at once
const VISUAL_SNAP_DEG = 20;       // a camera fix further off than this replaces the heading outright
const TURN_HISTORY_S = 4;
const SNAP_DEG = 45;              // further off than this is a jump (calibration), not drift
const ATTITUDE_STALE_S = 0.5;     // no attitude for this long: fall back to the bare compass
const PITCH_TAU_S = 0.06;

/**
 * Camera elevation in degrees from the attitude angles (radians): 0 looking
 * at the horizon, positive looking up.
 *
 * With the usual Z-X-Y Euler order the back camera's direction has a vertical
 * component of -cos(beta)·cos(gamma). Lying flat on a table (beta = gamma = 0)
 * that is -1: the camera looks straight down. Because only cosines are
 * involved, this does not depend on which way round the phone is held in
 * landscape, or on which sign convention the platform uses for the angles.
 */
export function pitchFromAttitude(beta: number, gamma: number): number {
  const v = -Math.cos(beta) * Math.cos(gamma);
  return deg(Math.asin(Math.max(-1, Math.min(1, v))));
}

export interface Pose { heading: number | null; pitch: number }

export class OrientationTracker {
  private heading: number | null = null;
  private pitch = 0;
  private pitchT = 0;
  private lastAlpha: number | null = null;
  private lastAttitudeT = -Infinity;
  private lastCompass: number | null = null;
  private lastCompassT = 0;
  // Platforms disagree on whether yaw grows clockwise. Start from the iOS
  // convention (counter-clockwise) and learn the truth from the compass.
  private yawVote = -2;
  private turnedYaw = 0;
  private turnedCompass = 0;
  /** On a scanned map the camera says which way is which, and the compass (which the gun's magnets upset) is ignored. */
  private visual = false;
  /** Heading turned through so far, by the motion sensor: `[t, total degrees]`. */
  private turns: [number, number][] = [];
  private turnTotal = 0;
  private lastVisual: number | null = null;
  private turnAtLastVisual = 0;

  reset(): void {
    this.heading = null; this.pitch = 0; this.lastAlpha = null; this.lastAttitudeT = -Infinity;
    this.lastCompass = null; this.yawVote = -2; this.turnedYaw = this.turnedCompass = 0;
    this.turns = []; this.turnTotal = 0; this.lastVisual = null;
  }

  /** Switch between compass (GPS maps) and camera (scanned maps) as the source of "which way is north on the map". */
  setVisual(on: boolean): void {
    if (on === this.visual) return;
    this.visual = on;
    this.heading = null; this.lastCompass = null; this.lastVisual = null;
  }

  /**
   * A camera fix: the map heading the camera faced when the frame was taken
   * (`capturedAt`, same clock as `t`). Whatever the phone has turned since is
   * added back on. Two fixes in a row also settle which way round this
   * phone's motion sensor counts.
   */
  onVisual(heading: number, t: number, capturedAt = t, snap = false): void {
    if (!this.visual) return;
    if (snap) { this.heading = norm360(heading); this.lastVisual = this.heading; this.turnAtLastVisual = this.turnTotal; return; }
    const turnThen = this.turnAt(capturedAt);
    const sign = this.yawVote < 0 ? -1 : 1;
    if (this.lastVisual != null) {
      const byCamera = angleDiffDeg(heading, this.lastVisual), bySensor = turnThen - this.turnAtLastVisual;
      if (Math.abs(byCamera) > 15 && Math.abs(bySensor) > 15) {
        this.yawVote = Math.max(-6, Math.min(6, this.yawVote + (byCamera * bySensor > 0 ? 1 : -1)));
      }
    }
    this.lastVisual = norm360(heading);
    this.turnAtLastVisual = turnThen;
    const now = norm360(heading + (this.turnTotal - turnThen) * sign);
    if (this.heading == null) { this.heading = now; return; }
    const err = angleDiffDeg(now, this.heading);
    this.heading = Math.abs(err) > VISUAL_SNAP_DEG ? now : norm360(this.heading + err * VISUAL_GAIN);
  }

  /** Compass bearing the camera faces, in degrees. */
  onCompass(bearing: number, t: number): void {
    if (this.visual) return;
    const b = norm360(bearing);
    if (this.lastCompass != null) this.turnedCompass += angleDiffDeg(b, this.lastCompass);
    const dt = Math.min(Math.max(t - this.lastCompassT, 0), 1);
    this.lastCompass = b;
    this.lastCompassT = t;
    this.learnYawSign();

    const attitudeLive = t - this.lastAttitudeT < ATTITUDE_STALE_S;
    if (this.heading == null || !attitudeLive) { this.heading = b; return; }
    const err = angleDiffDeg(b, this.heading);
    if (Math.abs(err) > SNAP_DEG) { this.heading = b; return; }
    this.heading = norm360(this.heading + err * (1 - Math.exp(-dt / COMPASS_TAU_S)));
  }

  /** Device attitude in radians (alpha about vertical, beta, gamma). */
  onAttitude(alpha: number, beta: number, gamma: number, t: number): void {
    const p = pitchFromAttitude(beta, gamma);
    const dt = Math.max(0, t - this.pitchT);
    this.pitchT = t;
    this.pitch += (p - this.pitch) * (dt > 1 ? 1 : 1 - Math.exp(-dt / PITCH_TAU_S));

    const a = deg(alpha);
    if (this.lastAlpha != null && t - this.lastAttitudeT < ATTITUDE_STALE_S) {
      const turned = angleDiffDeg(a, this.lastAlpha);
      this.turnedYaw += turned;
      this.turnTotal += turned;
      if (this.heading != null) this.heading = norm360(this.heading + turned * (this.yawVote < 0 ? -1 : 1));
    }
    // Every sample is remembered, turn or no turn, so "how far had it turned at time t" always has an answer.
    this.turns.push([t, this.turnTotal]);
    while (this.turns.length > 1 && t - this.turns[0][0] > TURN_HISTORY_S) this.turns.shift();
    this.lastAlpha = a;
    this.lastAttitudeT = t;
  }

  /** How far the motion sensor had turned in total at time `t`. */
  private turnAt(t: number): number {
    let best = this.turnTotal;
    for (let i = this.turns.length - 1; i >= 0; i--) {
      best = this.turns[i][1];
      if (this.turns[i][0] <= t) break;
    }
    return best;
  }

  /** Tests and the simulator set pitch directly. */
  setPitch(pitch: number): void { this.pitch = pitch; }

  get(): Pose { return { heading: this.heading, pitch: this.pitch }; }

  /** Whether the attitude's yaw runs clockwise (+1) or counter-clockwise (-1). */
  get yawSign(): number { return this.yawVote < 0 ? -1 : 1; }

  private learnYawSign(): void {
    // Once both sensors agree the phone really turned, see whether they
    // moved the same way round.
    if (Math.abs(this.turnedYaw) < 20 || Math.abs(this.turnedCompass) < 10) {
      if (Math.abs(this.turnedYaw) > 90 || Math.abs(this.turnedCompass) > 90) this.turnedYaw = this.turnedCompass = 0;
      return;
    }
    const same = this.turnedYaw * this.turnedCompass > 0;
    this.yawVote = Math.max(-6, Math.min(6, this.yawVote + (same ? 1 : -1)));
    this.turnedYaw = this.turnedCompass = 0;
  }
}
