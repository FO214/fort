/**
 * Recording a scan: video in short clips, and a motion log for each.
 *
 * Clips are short so each file stays small: an upload that fails loses one
 * clip, not the whole walk, and no single file is too big for the storage
 * plan. Recording restarts by itself at the end of each clip; the half
 * second lost in between does not matter to the pipeline.
 *
 * See docs/protocols.md, section 2, for what is recorded and why.
 */
import { Platform } from 'react-native';
import type { CameraView } from 'expo-camera';
import { StepDetector } from '../game/steps';
import { clock } from '../game/tracking';
import { startSensors, type SensorEvent, type Stop } from '../sensors';

/** A test may shorten the waits with `?scanclip=` and `?scanmin=` on the simulated web build; a phone never does. */
function testSeconds(key: string): number | null {
  if (Platform.OS !== 'web' || typeof window === 'undefined') return null;
  const q = new URLSearchParams(window.location.search);
  const v = q.get('sim') === '1' ? Number(q.get(key)) : NaN;
  return v > 0 ? v : null;
}

/** The longest one clip runs, seconds. */
export const CLIP_S = testSeconds('scanclip') ?? 40;
/** A scan shorter than this has not covered a room. */
export const MIN_SCAN_S = testSeconds('scanmin') ?? 20;
/** The longest whole scan, seconds: twelve clips. */
export const MAX_SCAN_S = 480;
/** Turning faster than this blurs the picture, degrees per second. */
export const TOO_FAST_DEG_S = 75;
const LOG_HZ = 10;

export interface LogSample { t: number; steps: number; g?: [number, number, number] }
export interface ClipLog { fov_h_deg?: number; samples: LogSample[] }
export interface Clip {
  /** A file on the phone (native) or the recorded bytes (browser). */
  uri?: string; blob?: Blob;
  durationS: number;
  log: ClipLog;
}

export interface RecorderState {
  recording: boolean; elapsedS: number; clips: number; steps: number; turningFast: boolean;
  /** Recording stopped by itself (the camera refused to carry on). The clips filmed before that are kept. */
  stoppedEarly?: boolean;
}

/**
 * One scan in progress. `onChange` is called a few times a second with what
 * the screen needs to show.
 */
export class ScanRecorder {
  private clips: Clip[] = [];
  private wanted = false;
  private loop: Promise<void> | null = null;
  private stopSensors: Stop | null = null;
  private steps = 0;
  private detector = new StepDetector();
  private startedAt = 0;
  private clipStartedAt = 0;
  private samples: LogSample[] = [];
  private ticker: ReturnType<typeof setInterval> | null = null;
  private lastAlpha: number | null = null;
  private lastAlphaT = 0;
  private turnRate = 0;
  private webRecorder: MediaRecorder | null = null;
  /** The camera stopped recording by itself, part-way through. */
  private gaveUp = false;

  constructor(private camera: () => CameraView | null, private onChange: (s: RecorderState) => void) {}

  get recording(): boolean { return this.wanted; }

  start(): void {
    if (this.wanted) return;
    this.wanted = true;
    this.gaveUp = false;
    this.clips = [];
    this.steps = 0;
    this.startedAt = clock();
    this.stopSensors = startSensors((e) => this.onSensor(e));
    this.ticker = setInterval(() => this.tick(), 1000 / LOG_HZ);
    this.loop = this.run();
  }

  /** Stop and hand back every clip recorded. */
  async finish(): Promise<Clip[]> {
    await this.halt();
    return this.clips;
  }

  /** Stop and throw the recording away. */
  async cancel(): Promise<void> {
    await this.halt();
    this.clips = [];
  }

  // ---- inside -----------------------------------------------------------------

  private async halt(): Promise<void> {
    if (!this.wanted && !this.loop) return;
    this.wanted = false;
    if (Platform.OS === 'web') { if (this.webRecorder?.state === 'recording') this.webRecorder.stop(); } else this.camera()?.stopRecording();
    await this.loop?.catch(() => {});
    this.loop = null;
    this.stopSensors?.(); this.stopSensors = null;
    if (this.ticker) { clearInterval(this.ticker); this.ticker = null; }
    this.report();
  }

  private async run(): Promise<void> {
    while (this.wanted) {
      this.clipStartedAt = clock();
      this.samples = [];
      const began = this.clipStartedAt;
      const left = MAX_SCAN_S - (began - this.startedAt);
      if (left <= 1) { this.wanted = false; break; }
      let media: { uri?: string; blob?: Blob } | null = null;
      try {
        media = Platform.OS === 'web' ? await this.recordWeb(Math.min(CLIP_S, left)) : await this.recordNative(Math.min(CLIP_S, left));
      } catch {
        media = null;                                    // whatever went wrong inside the camera, it is "would not record"
      }
      const durationS = clock() - began;
      // A clip of a fraction of a second (Finish pressed just as a new one began) has nothing in it.
      if (media && durationS > 0.5) this.clips.push({ ...media, durationS, log: { ...webHints(), samples: this.samples } });
      // The camera would not record: stop rather than spin. What was filmed before is kept, and the screen says so.
      else if (!media && this.wanted) { this.wanted = false; this.gaveUp = true; break; }
    }
    this.report();
  }

  /**
   * One clip on a phone. A camera that has only just finished writing the
   * last clip can refuse to start the next for a moment, so a refusal that
   * comes back at once is tried again a couple of times before it counts.
   */
  private async recordNative(maxS: number): Promise<{ uri: string } | null> {
    for (let attempt = 0; attempt < 3 && this.wanted; attempt++) {
      const asked = clock();
      try {
        const r = await this.camera()?.recordAsync({ maxDuration: Math.round(maxS) });
        if (r?.uri) return { uri: r.uri };
      } catch { /* refused: see below */ }
      if (clock() - asked > 1) return null;              // it ran for a while and then failed: not a start-up hiccup
      await new Promise((r) => setTimeout(r, 400));
    }
    return null;
  }

  /** A browser records the same camera stream the page is already showing. */
  private recordWeb(maxS: number): Promise<{ blob: Blob } | null> {
    return new Promise((resolve) => {
      const video = typeof document !== 'undefined' ? document.querySelector('video') : null;
      const stream = video?.srcObject as MediaStream | null | undefined;
      if (!stream || typeof MediaRecorder === 'undefined') { resolve(null); return; }
      // VP8 first: every browser that records at all can encode it, which is not true of the others it may claim.
      const type = ['video/webm;codecs=vp8', 'video/webm', 'video/mp4'].find((t) => MediaRecorder.isTypeSupported(t));
      let rec: MediaRecorder;
      try { rec = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), videoBitsPerSecond: 3_000_000 }); } catch { resolve(null); return; }
      const chunks: Blob[] = [];
      const timer = setTimeout(() => { if (rec.state === 'recording') rec.stop(); }, maxS * 1000);
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.onstop = () => { clearTimeout(timer); this.webRecorder = null; resolve(chunks.length ? { blob: new Blob(chunks, { type: rec.mimeType || 'video/webm' }) } : null); };
      rec.onerror = () => { clearTimeout(timer); this.webRecorder = null; resolve(null); };
      this.webRecorder = rec;
      try { rec.start(); } catch { clearTimeout(timer); this.webRecorder = null; resolve(null); }
    });
  }

  private onSensor(e: SensorEvent): void {
    const t = clock();
    if (e.k === 'accel') { if (this.detector.onAccel(e.magnitude, t)) this.steps++; return; }
    if (e.k === 'step') { this.steps++; return; }
    if (e.k === 'attitude') {
      const a = (e.alpha * 180) / Math.PI;
      if (this.lastAlpha != null && t > this.lastAlphaT) {
        const turned = Math.abs((((a - this.lastAlpha) % 360) + 540) % 360 - 180);
        const rate = turned / (t - this.lastAlphaT);
        // Smoothed over about half a second, so one jolt is not a warning.
        this.turnRate += (rate - this.turnRate) * Math.min(1, (t - this.lastAlphaT) / 0.5);
      }
      this.lastAlpha = a; this.lastAlphaT = t;
    }
  }

  private tick(): void {
    if (!this.wanted) return;
    const t = clock();
    this.samples.push({ t: Math.round((t - this.clipStartedAt) * 100) / 100, steps: this.steps, ...webGravity() });
    // No attitude for a while means the phone is being held still (or has no sensor): no warning.
    if (t - this.lastAlphaT > 0.6) this.turnRate *= 0.7;
    this.report();
  }

  private report(): void {
    this.onChange({
      recording: this.wanted, elapsedS: this.startedAt ? clock() - this.startedAt : 0,
      clips: this.clips.length + (this.wanted ? 1 : 0), steps: this.steps, turningFast: this.turnRate > TOO_FAST_DEG_S,
      stoppedEarly: this.gaveUp && !this.wanted,
    });
  }
}

/**
 * What only the camera knows about itself. A phone does not tell the app its
 * field of view, and which way gravity pulls in the picture has not been
 * checked on real devices, so neither is written there; the pipeline works
 * both out from the video. A test's simulated camera supplies them.
 */
interface CameraHints { fov_h_deg?: number; g?: [number, number, number] }
const camHints = (): CameraHints => (typeof window !== 'undefined' ? (window as unknown as { __loonieCamera?: CameraHints }).__loonieCamera ?? {} : {});
const webHints = (): { fov_h_deg?: number } => { const h = camHints(); return h.fov_h_deg != null ? { fov_h_deg: h.fov_h_deg } : {}; };
const webGravity = (): { g?: [number, number, number] } => { const h = camHints(); return h.g ? { g: h.g } : {}; };
