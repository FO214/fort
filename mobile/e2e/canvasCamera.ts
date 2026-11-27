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

export interface WalkFrame {
  /** Address the page can fetch the picture from. */
  url: string;
  /** Seconds from the start of the walk. */
  t: number;
  /** Where the camera really was, on the map, and which way it really faced. */
  x: number; y: number; heading: number; pitch: number;
  /** Steps taken so far. */
  steps: number;
}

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

/** Fetch and decode every frame ahead of time, so playback is not waiting on the network. */
export async function loadWalk(page: Page, frames: WalkFrame[]): Promise<void> {
  await page.evaluate(async (urls) => {
    const bitmaps: ImageBitmap[] = [];
    for (const url of urls) bitmaps.push(await createImageBitmap(await (await fetch(url)).blob()));
    window.__walk = { frames: bitmaps, log: [], done: false };
  }, frames.map((f) => f.url));
}

/** Show one frame and hold still on it (for the moments before a mission starts). */
export async function showFrame(page: Page, index: number): Promise<void> {
  await page.evaluate((i) => window.__canvasCamera!.show(window.__walk!.frames[i]), index);
}

/**
 * Play the walk in real time and return what the app believed at each moment.
 * `speed` 1 is the pace it was filmed at.
 */
export async function playWalk(page: Page, frames: WalkFrame[], speed = 1): Promise<WalkSample[]> {
  return page.evaluate(({ frames, speed }) => new Promise<WalkSample[]>((resolve) => {
    const walk = window.__walk!;
    const sim = window.__loonieSim as unknown as { emit: (e: Record<string, unknown>) => void; step: (n?: number) => void };
    const loc = (window as unknown as { __loonieLoc?: { placed: number } }).__loonieLoc;
    const rad = (d: number) => (d * Math.PI) / 180;
    const began = performance.now();
    let shown = -1, steps = frames[0].steps;
    walk.log = []; walk.done = false;
    const tick = () => {
      const t = ((performance.now() - began) / 1000) * speed;
      let i = shown < 0 ? 0 : shown;
      while (i + 1 < frames.length && frames[i + 1].t <= t) i++;
      const f = frames[i];
      if (i !== shown) {
        shown = i;
        window.__canvasCamera!.show(walk.frames[i]);
        // What the phone's motion sensor would report: yaw counter-clockwise (the iOS way round), and the camera's tilt.
        sim.emit({ k: 'attitude', alpha: -rad(f.heading), beta: Math.PI / 2 + rad(f.pitch), gamma: 0 });
        if (f.steps > steps) { sim.step(f.steps - steps); steps = f.steps; }
      }
      const p = window.__loonieTracking!.pose() as unknown as WalkSample['pose'];
      walk.log.push({ t, truth: { x: f.x, y: f.y, heading: f.heading }, pose: { x: p.x, y: p.y, heading: p.heading, hasFix: p.hasFix, acc: p.acc }, placed: loc?.placed ?? 0 });
      if (i === frames.length - 1 && t > f.t + 0.5) { clearInterval(timer); walk.done = true; resolve(walk.log); }
    };
    const timer = setInterval(tick, 50);
    tick();
  }), { frames: frames.map(({ t, x, y, heading, pitch, steps }) => ({ t, x, y, heading, pitch, steps })), speed });
}
