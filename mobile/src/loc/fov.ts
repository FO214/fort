/**
 * Learning this camera's field of view.
 *
 * To turn a picture into a position the positioning service has to know how
 * wide the camera sees. Phones mostly cannot say, for stills. So the service
 * works it out from each picture and says what it found (`fov_h_deg` in its
 * answer, and `fov_sure` when the picture could really tell); one picture's
 * figure can be a few degrees out, the middle of several is good. This remembers the figures from confident answers and,
 * once there are enough, offers their middle value as a hint to send back,
 * which makes every later answer steadier and quicker.
 *
 * Every so often a question goes without the hint, so the figure keeps
 * being checked rather than believed for ever.
 */
export const FOV_NEEDED = 5;
export const FOV_KEPT = 15;
/** An answer backed by fewer matches than this does not get a vote. */
export const FOV_MIN_INLIERS = 40;
/** One question in this many goes without the hint. */
export const FOV_RECHECK_EVERY = 8;

export class FovMemory {
  private seen: number[] = [];
  private asked = 0;

  /** A figure the service worked out by itself (not one it was told). */
  add(fovDeg: number | undefined, inliers: number): void {
    if (fovDeg == null || !(fovDeg > 20 && fovDeg < 150) || inliers < FOV_MIN_INLIERS) return;
    this.seen.push(fovDeg);
    if (this.seen.length > FOV_KEPT) this.seen.shift();
  }

  /** The middle of what has been learnt, or undefined while there is too little to go on. */
  get learnt(): number | undefined {
    if (this.seen.length < FOV_NEEDED) return undefined;
    const s = [...this.seen].sort((a, b) => a - b);
    const mid = s.length >> 1;
    return Math.round((s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2) * 10) / 10;
  }

  /** What to send with the next question: the learnt figure, or nothing (while learning, and on a recheck). */
  next(): number | undefined {
    this.asked++;
    const known = this.learnt;
    return known != null && this.asked % FOV_RECHECK_EVERY !== 0 ? known : undefined;
  }

  reset(): void { this.seen = []; this.asked = 0; }
}
