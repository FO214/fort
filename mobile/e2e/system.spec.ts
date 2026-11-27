/**
 * The whole loop, with every real part in it:
 *
 *   a scan (mp4 clips with motion logs, the format a phone uploads)
 *     → the game server (accounts, upload links, storage)
 *     → the mapping pipeline, started by the server on this machine
 *     → signed progress reports back to the server
 *     → the map appearing in the app, with its floor plan
 *     → a mission on it, positioned by the camera through the positioning service
 *
 * The only stand-ins are the ones a test has to have: the building is a
 * generated one (so there is a truth to measure against), its scan was
 * rendered rather than filmed, and the "camera" is fed that building's
 * pictures. Signing in is the development kind, storage is a folder, and
 * the pipeline runs here instead of on Modal.
 *
 * Slow (the pipeline builds a map from scratch: about ten minutes on four
 * cores), so it runs only when asked for:
 *
 *   E2E_SYSTEM=1 npx playwright test -c e2e/playwright.config.ts --trace off system.spec.ts
 *
 * Needs the mapping pipeline set up and its test data generated
 * (../pipeline: ./synth/make_data.sh && node synth/dense_walk.cjs).
 */
import { test, expect, type BrowserContext } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { installCanvasCamera, holdPose, loadWalk, playWalk, showFrame, type WalkPicture, type WalkPose } from './canvasCamera';
import { OUT, createSquad, intoMission, phone, shot, signInFromMenu, startMission } from './helpers';
import { PIPELINE_DIR, PIPELINE_PYTHON } from './playwright.config';
import { startStack, type Stack } from './stack';

const SCAN = path.join(PIPELINE_DIR, 'data', 'house', 'scan_clips');
const READY = !!process.env.E2E_SYSTEM && fs.existsSync(PIPELINE_PYTHON) && fs.existsSync(path.join(SCAN, 'scan.json'));
test.skip(!READY, 'the whole-system test runs with E2E_SYSTEM=1 and the pipeline set up: see the top of this file');

let stack: Stack;
test.beforeAll(async () => {
  stack = await startStack({ backendPort: 8013, locPort: 8113, dir: path.join(OUT, 'stack-system'), tuning: { grace_s: 900, hold_grace_s: 900 }, pipeline: 'local' });
});
test.afterAll(async () => { await stack?.stop(); });

const dist = (a: { x: number; y: number }, b: { x: number; y: number }) => Math.hypot(a.x - b.x, a.y - b.y);
const pct = (v: number[], p: number) => { const s = [...v].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))]; };

test('a scan becomes a map through the real pipeline, and a mission on it is positioned by the camera', async ({ browser }) => {
  test.setTimeout(30 * 60_000);
  const fixtureDir = path.join(OUT, 'system-fixture');
  const wire = async (ctx: BrowserContext) => {
    await installCanvasCamera(ctx, 640, 360);
    await ctx.route('**/__walk/*', (route) => route.fulfill({ path: path.join(fixtureDir, 'frames', path.basename(new URL(route.request().url()).pathname)), contentType: 'image/jpeg' }));
  };
  const ada = await phone(browser, 'Ada', { server: stack.ws, before: wire });
  const token = await signInFromMenu(ada);
  const auth = { authorization: `Bearer ${token}`, 'content-type': 'application/json' };
  const json = async (r: Response) => { if (!r.ok) throw new Error(`${r.url}: ${r.status} ${await r.text()}`); return r.json(); };
  await expect(ada.page.getByTestId('no-maps')).toBeVisible();

  // ---- the scan goes up exactly as the app sends one: described, then each file to its own link, then "done"
  const meta = JSON.parse(fs.readFileSync(path.join(SCAN, 'scan.json'), 'utf8')) as { clips: { file: string; log: string; duration_s: number }[] };
  const made = await json(await fetch(`${stack.api}/scans`, { method: 'POST', headers: auth, body: JSON.stringify({
    name: 'House', phone_height_m: 1.35, device: { model: 'rendered', lidar: false }, clips: meta.clips.map((c) => ({ duration_s: c.duration_s })),
  }) }));
  const scanId = made.scan.id as string, mapId = made.scan.map_id as string;
  for (const u of made.uploads as { file: string; url: string; headers: Record<string, string> }[]) {
    await json(await fetch(u.url, { method: 'PUT', headers: u.headers, body: fs.readFileSync(path.join(SCAN, u.file)) }));
  }
  const started = Date.now();
  expect((await json(await fetch(`${stack.api}/scans/${scanId}/done`, { method: 'POST', headers: auth }))).scan.status).toBe('queued');

  // ---- the app shows it being built, stage by stage, with no help from the test
  // (My maps was opened before the scan existed and had nothing to watch; opening it again is what the app does
  // itself when a scan or an import finishes uploading.)
  await ada.page.getByTestId('back-top').click();
  await ada.page.getByTestId('maps-open').click();
  const row = ada.page.getByTestId('scan-House');
  await expect(row).toContainText('Building the map', { timeout: 60_000 });
  const stages = new Set<string>();
  let shotTaken = false;
  for (;;) {
    const s = (await json(await fetch(`${stack.api}/scans/${scanId}`, { headers: auth }))).scan as { status: string; stage: string; fraction: number; error?: string };
    stages.add(s.stage);
    if (s.status === 'failed') throw new Error(`the pipeline gave up: ${s.error}\n${stack.log()}`);
    if (!shotTaken && s.status === 'processing' && s.fraction > 0.2) { await shot(ada.page, '09-system-building'); shotTaken = true; }
    if (s.status === 'playable' || s.status === 'complete') break;
    if (Date.now() - started > 25 * 60_000) throw new Error(`still ${s.status} (${s.stage}) after 25 minutes\n${stack.log()}`);
    await ada.page.waitForTimeout(3000);
  }
  const buildS = Math.round((Date.now() - started) / 1000);
  for (const stage of ['features', 'matching', 'sfm', 'floorplan']) expect([...stages]).toContain(stage);

  // ---- and then as a map, with the plan the pipeline drew
  const card = ada.page.getByTestId('map-House');
  await expect(card).toBeVisible({ timeout: 20_000 });
  await expect(ada.page.getByTestId('scan-House')).toHaveCount(0);
  const detail = await json(await fetch(`${stack.api}/maps/${mapId}`, { headers: auth })) as { map: { walls: number[][]; doors: number[][]; graph: { nodes: Record<string, number[]> }; stats: { area_m2: number; path_m: number } }; links: { preview?: string } };
  expect(detail.map.walls.length).toBeGreaterThan(20);
  expect(detail.map.doors.length).toBeGreaterThanOrEqual(4);                 // the house has five doorways
  expect(Object.keys(detail.map.graph.nodes).length).toBeGreaterThan(8);
  expect(detail.map.stats.area_m2).toBeGreaterThan(60);                       // the house is 12 m by 9 m
  expect(detail.map.stats.area_m2).toBeLessThan(110);
  expect(detail.map.stats.path_m).toBeGreaterThan(60);
  const png = await fetch(detail.links.preview!);
  expect(png.ok).toBe(true);
  expect(Buffer.from(await png.arrayBuffer()).subarray(1, 4).toString()).toBe('PNG');
  await shot(ada.page, '09-system-map-listed');
  await card.click();
  await expect(ada.page.getByTestId('map-sheet').getByTestId('map-plan')).toBeVisible();
  await shot(ada.page, '09-system-map-detail');
  await ada.page.getByTestId('sheet-close').click();

  // There is no GPU here, so the 3D model cannot be made: the pipeline says so and the map says so, and stays playable.
  await expect.poll(async () => (await json(await fetch(`${stack.api}/maps/${mapId}`, { headers: auth }))).status, { timeout: 120_000, intervals: [2000] }).toBe('complete');
  expect((await json(await fetch(`${stack.api}/maps/${mapId}`, { headers: auth }))).has_splat).toBe(false);

  // ---- where is the generated building's walk on the map this run built? (The pipeline turns and shifts it as it likes.)
  const me = (await json(await fetch(`${stack.api}/me`, { headers: auth }))).id as string;
  execFileSync(PIPELINE_PYTHON, ['-m', 'tools.app_fixture', '--building', 'house', '--layout', 'scan_clips',
    '--work', path.join(stack.work, scanId, 'work'), '--map', path.join(stack.storage, 'maps', me, mapId, 'map.json'), '--out', fixtureDir], { cwd: PIPELINE_DIR, stdio: 'pipe' });
  const fx = JSON.parse(fs.readFileSync(path.join(fixtureDir, 'fixture.json'), 'utf8')) as { walk: { poses: WalkPose[]; frames: { t: number; file: string }[] }; map_error_m: { median: number } };
  const pictures: WalkPicture[] = fx.walk.frames.map((f) => ({ t: f.t, url: `/__walk/${f.file}` }));
  expect(fx.map_error_m.median).toBeLessThan(0.05);                           // the map's camera path matches the generator's

  // ---- a mission on it, placed by the camera
  await ada.page.getByTestId('back-top').click();
  await createSquad(ada);
  await ada.page.getByRole('radio', { name: 'House (your scan)' }).click();
  await loadWalk(ada.page, pictures);
  await showFrame(ada.page, 0);
  await startMission([ada]);
  await intoMission(ada);
  await holdPose(ada.page, fx.walk.poses[0]);
  await expect.poll(() => ada.page.evaluate(() => window.__loonieTracking!.pose().hasFix), { timeout: 40_000, intervals: [100] }).toBe(true);
  const log = await playWalk(ada.page, fx.walk.poses, pictures);
  await shot(ada.page, '09-system-mission');
  const err = log.map((s) => dist(s.pose, s.truth));
  const loc = await ada.page.evaluate(() => ({ ...(window as unknown as { __loonieLoc: Record<string, number | string> }).__loonieLoc }));
  const report = {
    build_s: buildS, stages: [...stages], walls: detail.map.walls.length, doors: detail.map.doors.length, area_m2: detail.map.stats.area_m2,
    map_error_m: fx.map_error_m, stills_sent: loc.sent, placed: loc.placed,
    position_error_m: { median: +pct(err, 50).toFixed(3), p90: +pct(err, 90).toFixed(3), worst: +Math.max(...err).toFixed(3) },
  };
  fs.writeFileSync(path.join(OUT, 'system-report.json'), JSON.stringify(report, null, 2));
  console.log('system:', JSON.stringify(report));
  expect(Number(loc.errors)).toBe(0);
  expect(Number(loc.placed)).toBeGreaterThan(0.6 * Number(loc.sent));
  expect(pct(err, 50)).toBeLessThan(0.45);
  expect(pct(err, 90)).toBeLessThan(0.85);
  await ada.ctx.close();
});
