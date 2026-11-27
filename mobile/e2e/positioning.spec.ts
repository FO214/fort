/**
 * Camera positioning, with nothing simulated between the camera and the map.
 *
 * A player walks through a generated building. The pictures a phone's camera
 * would have seen on that walk are shown to the app's camera, in real time,
 * while the steps and turns the phone would have felt are fed to its motion
 * sensors. Nothing tells the app where it is. It takes stills from its
 * camera, sends them to the real positioning service, which answers from
 * the positioning database the real pipeline built from a scan of that
 * building, and the test compares where the app thinks it is with where the
 * walker really was.
 *
 * The app is told nothing about its camera either (no field of view, no
 * gravity), as on a real phone: the service has to work the lens out.
 *
 * Needs the mapping pipeline set up and the test building prepared:
 *   cd ../pipeline && ./synth/make_data.sh && node synth/dense_walk.cjs
 *   .venv/bin/python -m tools.app_fixture
 * Skipped otherwise.
 */
import { test, expect, type BrowserContext } from '@playwright/test';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { installCanvasCamera, holdPose, loadWalk, playWalk, showFrame, type WalkPicture, type WalkPose, type WalkSample } from './canvasCamera';
import { OUT, createSquad, intoMission, phone, saveScannedMap, shot, signInFromMenu, startMission, type Phone } from './helpers';
import { HAS_POSITIONING, POSITIONING_FIXTURE } from './playwright.config';
import { startStack, type Stack } from './stack';

interface Fixture {
  building: string;
  map: Record<string, unknown> & { walls: number[][] };
  walk: { poses: WalkPose[]; frames: { t: number; file: string }[] };
  map_error_m: { median: number; p95: number };
}

test.skip(!HAS_POSITIONING, 'needs the mapping pipeline and its test building: see the top of this file');

let stack: Stack;
let fx: Fixture;
let pictures: WalkPicture[];

test.beforeAll(async () => {
  fx = JSON.parse(fs.readFileSync(path.join(POSITIONING_FIXTURE, 'fixture.json'), 'utf8')) as Fixture;
  pictures = fx.walk.frames.map((f) => ({ t: f.t, url: `/__walk/${f.file}` }));
  // A mission that leaves a lone walker in peace: the first wave is a quarter of an hour away, and so is the one that
  // would come when she walks past the helicopter.
  stack = await startStack({ backendPort: 8012, locPort: 8112, dir: path.join(OUT, 'stack-positioning'), tuning: { grace_s: 900, hold_grace_s: 900 } });
});
test.afterAll(async () => { await stack?.stop(); });

/** The camera is a canvas, and the walk's pictures are served to the page from disk. */
async function wire(ctx: BrowserContext): Promise<void> {
  await installCanvasCamera(ctx, 640, 360);
  await ctx.route('**/__walk/*', (route) => route.fulfill({ path: path.join(POSITIONING_FIXTURE, 'frames', path.basename(new URL(route.request().url()).pathname)), contentType: 'image/jpeg' }));
}

/** Put what the pipeline built where the pipeline would have put it: the game server's storage, under this map. */
async function publishBuiltMap(token: string, mapId: string): Promise<void> {
  const me = (await (await fetch(`${stack.api}/me`, { headers: { authorization: `Bearer ${token}` } })).json()).id as string;
  const dir = path.join(stack.storage, 'maps', me, mapId);
  fs.mkdirSync(dir, { recursive: true });
  for (const f of ['map.json', 'loc.npz']) fs.copyFileSync(path.join(POSITIONING_FIXTURE, 'map', f), path.join(dir, f));
}

const dist = (a: { x: number; y: number }, b: { x: number; y: number }) => Math.hypot(a.x - b.x, a.y - b.y);
const turn = (a: number, b: number) => Math.abs(((a - b + 540) % 360) - 180);
const pct = (v: number[], p: number) => { const s = [...v].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))]; };

/** Ada, signed in, hosting a mission on the scanned building, standing at the start of the walk. */
async function onTheMap(p: Phone): Promise<void> {
  const token = await signInFromMenu(p);
  const { mapId } = await saveScannedMap(token, 'House', fx.map, { api: stack.api });
  await publishBuiltMap(token, mapId);
  await p.page.getByTestId('back-top').click();
  await createSquad(p);
  await p.page.getByRole('radio', { name: 'House (your scan)' }).click();
  await expect(p.page.getByTestId('gps')).toContainText('Camera positioning');
  await expect(p.page.getByTestId('gps')).not.toContainText('not set up');
  await loadWalk(p.page, pictures);
  await showFrame(p.page, 0);
  await startMission([p]);
  await intoMission(p);
  await holdPose(p.page, fx.walk.poses[0]);
}

test('a player is found from the camera alone, and followed through the building', async ({ browser }) => {
  test.setTimeout(240_000);
  // E2E_VIDEO=1 films the phone's screen during the walk (output/positioning-walk.webm). Off by default: filming takes
  // processor time, and this test measures something that depends on timing.
  const ada = await phone(browser, 'Ada', { server: stack.ws, before: wire, video: !!process.env.E2E_VIDEO });
  await onTheMap(ada);
  const start = fx.walk.poses[0];

  // Standing still at the start: "Finding you", then the first answer places her.
  const began = Date.now();
  await expect.poll(() => ada.page.evaluate(() => window.__loonieTracking!.pose().hasFix), { timeout: 30_000, intervals: [100] }).toBe(true);
  const foundAfterS = (Date.now() - began) / 1000;
  await expect(ada.page.getByText('Finding you')).toHaveCount(0);
  await ada.page.waitForTimeout(2500);                       // a couple more answers, to settle
  const first = await ada.page.evaluate(() => window.__loonieTracking!.pose());
  expect(dist(first, start)).toBeLessThan(0.3);
  expect(turn(first.heading!, start.heading)).toBeLessThan(6);
  // She is four metres from the helicopter, in a house smaller than the allowance a GPS map gives for arriving.
  // Neither the wait to be found nor being found there counts as reaching it.
  expect(await ada.page.evaluate(() => window.__loonieStore!.getState().mission.phase)).toBe('journey');
  await expect(ada.page.getByTestId('objective')).not.toContainText(/hold the zone/i);
  await shot(ada.page, '08-positioning-found');

  // The walk: 65 seconds through the hall and rooms at walking pace.
  const log: WalkSample[] = await playWalk(ada.page, fx.walk.poses, pictures);
  await expect(ada.page.getByTestId('hp')).toBeVisible();        // still in the mission, standing
  await shot(ada.page, '08-positioning-after-walk');

  const loc = await ada.page.evaluate(() => ({ ...(window as unknown as { __loonieLoc: Record<string, number | string> }).__loonieLoc }));
  const rounds = await ada.page.evaluate(() => [...(window as unknown as { __loonieLoc: { roundMs: number[] } }).__loonieLoc.roundMs]);
  const err = log.map((s) => dist(s.pose, s.truth));
  const headErr = log.filter((s) => s.pose.heading != null).map((s) => turn(s.pose.heading!, s.truth.heading));
  const report = {
    building: fx.building,
    walk_s: Math.round(fx.walk.poses[fx.walk.poses.length - 1].t),
    found_after_s: +foundAfterS.toFixed(1),
    stills_sent: loc.sent, placed: loc.placed, refused: loc.refused, unreachable: loc.errors,
    round_trip_ms: { median: pct(rounds, 50), p90: pct(rounds, 90) },
    field_of_view_learnt_deg: loc.fov,
    position_error_m: { median: +pct(err, 50).toFixed(3), p90: +pct(err, 90).toFixed(3), p99: +pct(err, 99).toFixed(3), worst: +Math.max(...err).toFixed(3) },
    heading_error_deg: { median: +pct(headErr, 50).toFixed(2), p90: +pct(headErr, 90).toFixed(2), worst: +Math.max(...headErr).toFixed(2) },
    map_error_m: fx.map_error_m,
    samples: log.length,
  };
  fs.writeFileSync(path.join(OUT, 'positioning-report.json'), JSON.stringify(report, null, 2));
  fs.writeFileSync(path.join(OUT, 'positioning-log.json'), JSON.stringify({ walls: fx.map.walls, log: log.map((s) => [+s.t.toFixed(2), +s.truth.x.toFixed(3), +s.truth.y.toFixed(3), +s.pose.x.toFixed(3), +s.pose.y.toFixed(3), s.placed]) }));
  console.log('positioning:', JSON.stringify(report));

  // She was followed the whole way. Measured over four runs on a quiet four-core machine: median 0.28 to 0.30 m, 90%
  // under 0.48 to 0.54 m, heading within 0.3 to 2.6 degrees (median). On a machine busy with other work the answers
  // come back later and the median reads 0.34 m. The bars sit above both, so a failure here means something broke,
  // not that the machine was busy.
  expect(Number(loc.errors)).toBe(0);                                  // the pass was accepted every time
  expect(Number(loc.placed)).toBeGreaterThan(0.6 * Number(loc.sent));  // most stills are recognised
  expect(log.every((s) => s.pose.hasFix)).toBe(true);
  expect(pct(err, 50)).toBeLessThan(0.45);
  expect(pct(err, 90)).toBeLessThan(0.85);
  expect(Math.max(...err)).toBeLessThan(1.6);
  expect(pct(headErr, 50)).toBeLessThan(5);
  expect(pct(headErr, 90)).toBeLessThan(15);
  // The camera's field of view was never given; by now the app has learnt it from the service (the pictures are 68 degrees).
  expect(Number(loc.fov)).toBeGreaterThan(64);
  expect(Number(loc.fov)).toBeLessThan(72);
  const film = ada.page.video();
  await ada.ctx.close();
  if (film) await film.saveAs(path.join(OUT, 'positioning-walk.webm'));
});

test('a still of somewhere else places nobody, and a pass for one map opens no other', async ({ browser }) => {
  test.setTimeout(120_000);
  const ada = await phone(browser, 'Ada', { server: stack.ws, before: wire });
  const token = await signInFromMenu(ada);
  const { mapId } = await saveScannedMap(token, 'House', fx.map, { api: stack.api });
  await publishBuiltMap(token, mapId);
  await ada.page.getByTestId('back-top').click();
  await createSquad(ada);
  await ada.page.getByRole('radio', { name: 'House (your scan)' }).click();
  await startMission([ada]);
  await intoMission(ada);

  // The camera shows a blank grey wall (the canvas before any picture): stills go out, none is placed, nothing is guessed.
  await expect.poll(() => ada.page.evaluate(() => (window as unknown as { __loonieLoc: { refused: number } }).__loonieLoc.refused), { timeout: 20_000 }).toBeGreaterThan(2);
  const state = await ada.page.evaluate(() => ({ loc: { ...(window as unknown as { __loonieLoc: Record<string, number | string> }).__loonieLoc }, pose: window.__loonieTracking!.pose() }));
  expect(state.loc.placed).toBe(0);
  expect(state.loc.errors).toBe(0);
  expect(state.loc.lastReason).toBe('few_matches');
  expect(state.pose.hasFix).toBe(false);
  await expect(ada.page.getByTestId('hint')).toContainText('Finding you');
  // Not found yet is not "arrived": the mission is still the walk to the helicopter.
  expect(await ada.page.evaluate(() => window.__loonieStore!.getState().mission.phase)).toBe('journey');
  await shot(ada.page, '08-positioning-finding-you');

  // The pass the game server gave her names this map. Asked about another map with it, the service says no.
  const grant = await ada.page.evaluate(() => window.__loonieStore!.getState().loc as { url: string; token: string; scale: number });
  expect(grant.url).toBe(stack.loc);
  expect(grant.token.split('.')).toHaveLength(3);
  const ask = (map: string, auth?: string) => fetch(`${stack.loc}/warm`, { method: 'POST', headers: { 'content-type': 'application/json', ...(auth ? { authorization: `Bearer ${auth}` } : {}) }, body: JSON.stringify({ map_id: map }) });
  expect((await ask(mapId, grant.token)).status).toBe(200);
  expect((await ask('m_somebody_elses', grant.token)).status).toBe(401);
  expect((await ask(mapId)).status).toBe(401);
  await ada.ctx.close();
});

test('a map its owner has resized still puts the player in the right place', async ({ browser }) => {
  test.setTimeout(120_000);
  // "This doorway is 0.9 m on the map but I measured 1.0": every distance on the map grows by a ninth. The positioning
  // database is not rebuilt for that, so the phone has to convert what the service tells it.
  const k = 1.0 / 0.9;
  const ada = await phone(browser, 'Ada', { server: stack.ws, before: wire });
  const token = await signInFromMenu(ada);
  const { mapId } = await saveScannedMap(token, 'House', fx.map, { api: stack.api });
  await publishBuiltMap(token, mapId);
  const resized = await fetch(`${stack.api}/maps/${mapId}`, { method: 'PATCH', headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' }, body: JSON.stringify({ scale: k }) });
  expect(resized.ok).toBe(true);
  await ada.page.getByTestId('back-top').click();
  await createSquad(ada);
  await ada.page.getByRole('radio', { name: 'House (your scan)' }).click();
  await loadWalk(ada.page, pictures);
  await showFrame(ada.page, 0);
  await startMission([ada]);
  await intoMission(ada);
  await holdPose(ada.page, fx.walk.poses[0]);

  const grant = await ada.page.evaluate(() => window.__loonieStore!.getState().loc as { scale: number });
  expect(grant.scale).toBeCloseTo(k, 4);
  await expect.poll(() => ada.page.evaluate(() => window.__loonieTracking!.pose().hasFix), { timeout: 30_000, intervals: [100] }).toBe(true);

  // The first twelve seconds of the walk, on the bigger map: everything is a ninth further from the corner it is measured from.
  const bigger = fx.walk.poses.filter((p) => p.t <= 12).map((p) => ({ ...p, x: p.x * k, y: p.y * k }));
  const log = await playWalk(ada.page, bigger, pictures.filter((f) => f.t <= 12));
  const err = log.map((s) => dist(s.pose, s.truth));
  fs.writeFileSync(path.join(OUT, 'positioning-resized-log.json'), JSON.stringify(log.map((s) => [+s.t.toFixed(2), +s.truth.x.toFixed(3), +s.truth.y.toFixed(3), +s.pose.x.toFixed(3), +s.pose.y.toFixed(3), s.placed])));
  console.log('positioning on a resized map:', JSON.stringify({ scale: +k.toFixed(4), median_m: +pct(err, 50).toFixed(3), p90_m: +pct(err, 90).toFixed(3), worst_m: +Math.max(...err).toFixed(3) }));
  expect(pct(err, 50)).toBeLessThan(0.5);
  expect(pct(err, 90)).toBeLessThan(0.95);
  // Had the phone not converted, it would sit about a ninth of the way back toward the map's corner: well over half a metre out here.
  const start = bigger[0];
  expect(Math.hypot(start.x - start.x / k, start.y - start.y / k)).toBeGreaterThan(0.5);
  await ada.ctx.close();
});
