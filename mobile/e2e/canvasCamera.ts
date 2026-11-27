/**
 * A camera the test can point.
 *
 * The page's camera is replaced by a canvas, so a test can show the app any
 * picture it likes. `playWalk` then plays a recorded walk through a building:
 * each frame is shown to the camera at the moment it was "filmed", while the
 * motion the phone would have felt (steps, turning, tilt) is fed to the
 * sensors. Nothing tells the app where it is; it has to work that out from
 * the pictures, the way a phone does.
 */
import type { BrowserContext, Page } from '@playwright/test';

/** One moment of the walk: where the camera really was, which way it faced, and the steps taken so far. Ten a second. */
export interface WalkPose { t: number; x: number; y: number; heading: number; pitch: number; steps: number }
/** One picture of the walk and when it was "filmed". */
export interface WalkPicture { t: number; url: string }

export interface WalkSample {
  t: number;
  truth: { x: number; y: number; heading: number };
  /** What the app believed at that moment. */
  pose: { x: number; y: number; heading: number | null; hasFix: boolean; acc: number };
  /** Camera fixes received so far. */
  placed: number;
}

interface CanvasCamera { show: (img: CanvasImageSource | null) => void; shown: number }
declare global {
  interface Window {
    __canvasCamera?: CanvasCamera;
    __walk?: { frames: ImageBitmap[]; log: WalkSample[]; done: boolean };
  }
}

/** Install before the page loads. `width` × `height` is the camera's picture size. */
export async function installCanvasCamera(ctx: BrowserContext, width = 960, height = 540): Promise<void> {
  await ctx.addInitScript(({ w, h }) => {
    let canvas: HTMLCanvasElement | null = null;
    let g: CanvasRenderingContext2D | null = null;
    let current: CanvasImageSource | null = null;
    let stream: MediaStream | null = null;
    const paint = () => {
      if (!g) return;
      if (current) g.drawImage(current, 0, 0, w, h);
      else { g.fillStyle = '#20242a'; g.fillRect(0, 0, w, h); }
    };
    const cam: CanvasCamera = { show(img) { current = img; cam.shown++; paint(); }, shown: 0 };
    window.__canvasCamera = cam;
    navigator.mediaDevices.getUserMedia = async () => {
      if (!stream) {
        canvas = document.createElement('canvas');
        canvas.width = w; canvas.height = h;
        g = canvas.getContext('2d');
        paint();
        // A canvas stream carries a frame only when the canvas is painted, so keep painting.
        setInterval(paint, 40);
        stream = canvas.captureStream(25);
      }
      return stream;
    };
  }, { w: width, h: height });
}

/** Fetch and decode every picture ahead of time, so playback is not waiting on the network. */
export async function loadWalk(page: Page, pictures: WalkPicture[]): Promise<void> {
  await page.evaluate(async (urls) => {
    const bitmaps: ImageBitmap[] = [];
    for (const url of urls) bitmaps.push(await createImageBitmap(await (await fetch(url)).blob()));
    window.__walk = { frames: bitmaps, log: [], done: false };
  }, pictures.map((f) => f.url));
}

/** Show one picture and hold still on it (for the moments before the walk starts). */
export async function showFrame(page: Page, index: number): Promise<void> {
  await page.evaluate((i) => window.__canvasCamera!.show(window.__walk!.frames[i]), index);
}

/** Tell the motion sensor which way the phone is turned and tilted, without moving. */
export async function holdPose(page: Page, pose: WalkPose): Promise<void> {
  await page.evaluate((p) => {
    const sim = window.__loonieSim as unknown as { emit: (e: Record<string, unknown>) => void };
    const rad = (d: number) => (d * Math.PI) / 180;
    sim.emit({ k: 'attitude', alpha: -rad(p.heading), beta: Math.PI / 2 + rad(p.pitch), gamma: 0 });
  }, pose);
}

/**
 * Play the walk in real time and return what the app believed, twenty times
 * a second. Pictures appear at the moments they were filmed; the motion the
 * phone would have felt (turning, tilt, steps) arrives ten times a second.
 * `speed` 1 is the pace it was walked at.
 */
export async function playWalk(page: Page, poses: WalkPose[], pictures: WalkPicture[], speed = 1): Promise<WalkSample[]> {
  return page.evaluate(({ poses, times, speed }) => new Promise<WalkSample[]>((resolve) => {
    const walk = window.__walk!;
    const sim = window.__loonieSim as unknown as { emit: (e: Record<string, unknown>) => void; step: (n?: number) => void };
    const loc = (window as unknown as { __loonieLoc?: { placed: number } }).__loonieLoc;
    const rad = (d: number) => (d * Math.PI) / 180;
    const began = performance.now();
    const end = poses[poses.length - 1].t;
    let pi = -1, fi = -1, steps = poses[0].steps;
    walk.log = []; walk.done = false;
    const tick = () => {
      const t = Math.min(end, ((performance.now() - began) / 1000) * speed);
      let i = Math.max(0, pi);
      while (i + 1 < poses.length && poses[i + 1].t <= t) i++;
      if (i !== pi) {
        pi = i;
        const p = poses[i];
        // What the phone's motion sensor would report: yaw counter-clockwise (the iOS way round), and the camera's tilt.
        sim.emit({ k: 'attitude', alpha: -rad(p.heading), beta: Math.PI / 2 + rad(p.pitch), gamma: 0 });
        if (p.steps > steps) { sim.step(p.steps - steps); steps = p.steps; }
      }
      let f = Math.max(0, fi);
      while (f + 1 < times.length && times[f + 1] <= t) f++;
      if (f !== fi) { fi = f; window.__canvasCamera!.show(walk.frames[f]); }

      // Where the walker really is right now: between this pose and the next.
      const a = poses[pi], b = poses[Math.min(pi + 1, poses.length - 1)];
      const u = b.t > a.t ? Math.max(0, Math.min(1, (t - a.t) / (b.t - a.t))) : 0;
      const turn = ((b.heading - a.heading + 540) % 360) - 180;
      const truth = { x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u, heading: (a.heading + turn * u + 360) % 360 };
      const p = window.__loonieTracking!.pose() as unknown as WalkSample['pose'];
      walk.log.push({ t, truth, pose: { x: p.x, y: p.y, heading: p.heading, hasFix: p.hasFix, acc: p.acc }, placed: loc?.placed ?? 0 });
      if (t >= end) { clearInterval(timer); walk.done = true; resolve(walk.log); }
    };
    const timer = setInterval(tick, 50);
    tick();
  }), { poses, times: pictures.map((f) => f.t), speed });
}
