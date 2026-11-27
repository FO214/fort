/**
 * Accounts and scanned maps, through the real app against a real server.
 * The mapping pipeline's part is played by the test (helpers.saveScannedMap),
 * which reports a finished floor plan the way the pipeline does.
 */
import { test, expect } from '@playwright/test';
import {
  API, LANDSCAPE, accountToken, createSquad, hud, intoMission, joinSquad, phone, place, saveScannedMap, shot, startMission, world,
} from './helpers';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { TWO_ROOMS } from './scanMap';

/** Sign in from the main menu's "My maps", on a server that signs people in by name. */
async function signIn(p: Awaited<ReturnType<typeof phone>>): Promise<string> {
  await p.page.getByTestId('maps-open').click();
  await expect(p.page.getByTestId('maps')).toContainText('Maps are saved to your account');
  await p.page.getByTestId('maps-sign-in').click();
  await expect(p.page.getByTestId('account')).toContainText('You do not need one to create or join a mission');
  await p.page.getByTestId('sign-in-dev').click();
  await expect(p.page.getByTestId('account-name')).toHaveText(p.name);
  const token = await accountToken(p.page);
  await p.page.getByTestId('sheet-close').click();
  return token;
}

test('an account and its maps: sign in, watch a scan become a map, rename it, resize it, delete it', async ({ browser }) => {
  const ada = await phone(browser, 'Ada');
  const token = await signIn(ada);
  await expect(ada.page.getByTestId('no-maps')).toBeVisible();
  await shot(ada.page, '06-maps-empty');

  // A scan that is still being worked on shows as in progress, with what the pipeline is doing.
  const pending = await saveScannedMap(token, 'Office', TWO_ROOMS, { stopAt: 'processing' });
  // And one that has finished is a map.
  const home = await saveScannedMap(token, 'Home', TWO_ROOMS);
  await ada.page.getByTestId('back-top').click();
  await ada.page.getByTestId('maps-open').click();
  await expect(ada.page.getByTestId('scan-Office')).toContainText('Building the map: camera path');
  await expect(ada.page.getByTestId('map-Home')).toContainText('200 m² · 60 m walked');
  await expect(ada.page.getByTestId('map-Home')).toContainText('The 3D model is still being made');
  await shot(ada.page, '06-maps-list');

  // The list keeps itself up to date: the Office scan finishes while it is on screen.
  const { createHmac } = await import('node:crypto');
  const { HOOK_SECRET } = await import('./playwright.config');
  const report = async (body: Record<string, unknown>) => {
    const raw = JSON.stringify(body);
    expect((await fetch(`${API}/hooks/pipeline`, { method: 'POST', body: raw, headers: { 'content-type': 'application/json', 'X-Fort-Signature': createHmac('sha256', HOOK_SECRET).update(raw).digest('hex') } })).ok).toBe(true);
  };
  await report({ scan_id: pending.scanId, status: 'playable', stage: 'floor plan', fraction: 0.8, map: TWO_ROOMS, files: {} });
  await expect(ada.page.getByTestId('map-Office')).toBeVisible({ timeout: 10_000 });
  await expect(ada.page.getByTestId('scan-Office')).toHaveCount(0);

  // The 3D model is made afterwards. The Office's arrives and can be opened; Home's could not be made, and the map says so
  // instead of promising it for ever.
  const me = (await (await fetch(`${API}/me`, { headers: { authorization: `Bearer ${token}` } })).json()).id as string;
  await report({ scan_id: pending.scanId, status: 'complete', stage: 'complete', fraction: 1, files: { splat: `maps/${me}/${pending.mapId}/splat.ply` } });
  await report({ scan_id: home.scanId, status: 'complete', stage: 'complete', fraction: 1, files: { splat: null }, error: 'splat not made' });
  await expect(ada.page.getByTestId('map-Home')).not.toContainText('still being made', { timeout: 10_000 });
  await ada.page.getByTestId('map-Office').click();
  await expect(ada.page.getByTestId('map-sheet').getByTestId('map-stats')).toContainText('3D model ready');
  await expect(ada.page.getByTestId('map-sheet').getByTestId('map-splat')).toBeVisible();
  await shot(ada.page, '06-map-detail-3d');
  await ada.page.getByTestId('sheet-close').click();

  // One map, opened: its floor plan and what can be changed.
  await ada.page.getByTestId('map-Home').click();
  const sheet = ada.page.getByTestId('map-sheet');
  await expect(sheet.getByTestId('map-plan')).toBeVisible();
  await expect(sheet.getByTestId('map-stats')).toContainText('200 m² · 60 m walked · 6 walls · no 3D model');
  await expect(sheet.getByTestId('map-splat')).toHaveCount(0);
  await shot(ada.page, '06-map-detail');
  await sheet.getByTestId('map-name').fill('Home, ground floor');
  await sheet.getByTestId('map-rename').click();
  await expect(sheet).toContainText('Home, ground floor');

  // "The map says this doorway is 2.0 m; I measured 2.2": everything grows by a tenth.
  await sheet.getByTestId('scale-shown').fill('2.0');
  await sheet.getByTestId('scale-real').fill('2.2');
  await expect(sheet.getByTestId('map-rescale')).toContainText('Resize by +10%');
  await sheet.getByTestId('map-rescale').click();
  await expect(sheet.getByTestId('map-stats')).toContainText('242 m² · 66 m walked');
  await expect(sheet).toContainText('You have set the size of this map by measuring');
  // Nonsense is not offered.
  await sheet.getByTestId('scale-shown').fill('1');
  await sheet.getByTestId('scale-real').fill('9');
  await expect(sheet.getByTestId('map-rescale')).toBeDisabled();

  // Deleting asks first.
  await sheet.getByTestId('map-delete').click();
  await expect(ada.page.getByTestId('map-delete-confirm')).toContainText('removed for good');
  await ada.page.getByTestId('delete-no').click();
  await ada.page.getByTestId('map-sheet').getByTestId('map-delete').click();
  await ada.page.getByTestId('delete-yes').click();
  await expect(ada.page.getByTestId('map-Home, ground floor')).toHaveCount(0);
  await expect(ada.page.getByTestId('map-Office')).toBeVisible();

  // Signing out, and the session surviving a reload until then.
  await ada.page.reload();
  await ada.page.getByTestId('maps-open').click();
  await expect(ada.page.getByTestId('map-Office')).toBeVisible();
  await ada.page.getByTestId('account-open').click();
  await ada.page.getByTestId('sign-out').click();
  await ada.page.getByTestId('sheet-close').click();
  await expect(ada.page.getByTestId('maps')).toContainText('Maps are saved to your account');
  await ada.ctx.close();
});

test('a mission on a scanned map: the host picks their own map, the camera places the squad, walls hide zombies and stop bullets', async ({ browser }) => {
  test.setTimeout(150_000);
  const ada = await phone(browser, 'Ada');
  const token = await signIn(ada);
  await saveScannedMap(token, 'Home', TWO_ROOMS);
  await ada.page.getByTestId('back-top').click();

  // The lobby offers the built-in maps and her own. Picking hers switches the lobby to camera positioning.
  const code = await createSquad(ada);
  const bo = await phone(browser, 'Bo');                     // not signed in at all: he plays on it all the same
  await joinSquad(bo, code);
  await expect(ada.page.getByTestId('gps')).toContainText('GPS');
  const mine = ada.page.getByRole('radio', { name: 'Home (your scan)' });
  await expect(mine).toBeVisible();
  await mine.click();
  // (This shared test server has no positioning service, and the lobby says so; the simulator stands in for the camera below.
  // positioning.spec.ts runs the same thing with the real service.)
  await expect(ada.page.getByTestId('gps')).toContainText('Camera positioning is not set up on this server');
  await expect(bo.page.getByTestId('gps')).toContainText('Camera positioning is not set up on this server');
  await expect(bo.page.getByTestId('map-name')).toHaveText('Home');
  await shot(ada.page, '06-lobby-scanned-map');

  await startMission([ada, bo]);
  for (const p of [ada, bo]) await intoMission(p);
  // Nobody has been placed yet: the HUD says what to do about it.
  await expect(ada.page.getByTestId('hint')).toContainText('camera positioning is not set up');
  expect((await world(ada.page)).me.hasFix).toBe(false);

  // The "camera" (the simulator standing in for it) finds them: Ada in the west room facing the doorway, Bo beyond it.
  await place(ada.page, 3, 5, 90);
  await place(bo.page, 15, 5, 270);
  await expect(ada.page.getByText('camera positioning is not set up')).toHaveCount(0);
  const me = (await world(ada.page)).me;
  expect([Math.round(me.x), Math.round(me.y), Math.round(me.heading!)]).toEqual([3, 5, 90]);
  expect(me.hasFix).toBe(true);

  // Through the doorway she sees Bo's tag at full strength; when he steps behind the dividing wall it goes faint.
  const tagOf = () => ada.page.evaluate(() => window.__loonieAR!.tags.find((t) => t.name === 'Bo'));
  await expect.poll(async () => (await tagOf())?.hidden).toBe(false);
  await expect(ada.page.getByTestId('tag-Bo')).toContainText('12 m');
  await place(bo.page, 13, 8.5, 270);
  await expect.poll(async () => (await tagOf())?.hidden).toBe(true);
  await shot(ada.page, '06-hud-scanned-map');

  // The first wave arrives. With Ada alone in the west room, a zombie in the east room that is not in line with the
  // doorway exists on the server but is not drawn on her screen, and her crosshair cannot find it.
  // Both stand in the far corner of the west room. From there the doorway shows only a slice of the east room's
  // south side; its north side, where zombies will now appear, is behind the dividing wall.
  await place(bo.page, 2, 9.2, 90);
  await place(ada.page, 2, 8.5, 90);
  const hiddenOne = async () => {
    const w = await world(ada.page);
    const drawn = new Set(await ada.page.evaluate(() => window.__loonieAR!.items.map((i) => i.id)));
    // East of the wall, and the straight line from Ada to it misses the doorway (x = 10, y 4..6) by a clear margin.
    return w.zombies.find((z) => z.x > 10.6 && (() => { const yAtWall = w.me.y + ((10 - w.me.x) * (z.y - w.me.y)) / (z.x - w.me.x); return yAtWall < 3.4 || yAtWall > 6.6; })() && !drawn.has(z.id)) ?? null;
  };
  await expect.poll(async () => (await hiddenOne()) !== null, { timeout: 40_000, intervals: [150] }).toBe(true);
  const z = (await hiddenOne())!;
  // Pointing the gun straight at where it is: nothing to hit, and the shot is spent on the wall.
  await ada.page.evaluate((b) => window.__loonieSim!.aim(b), z.bearing);
  await ada.page.waitForTimeout(250);
  const before = await hud.ammo(ada.page);
  const hpBefore = (await world(ada.page)).zombies.find((q) => q.id === z.id)?.hp;
  if (hpBefore !== undefined) {                              // still alive and still hidden: fire
    const stillHidden = (await hiddenOne())?.id === z.id || !(await ada.page.evaluate((id) => window.__loonieAR!.aim.includes(id), z.id));
    expect(stillHidden).toBe(true);
    await ada.page.getByTestId('fire').click();
    await expect.poll(() => hud.ammo(ada.page)).toBe(before - 1);
    const after = (await world(ada.page)).zombies.find((q) => q.id === z.id);
    if (after) expect(after.hp).toBe(hpBefore);
  }

  // Zombies never walk through the dividing wall: every one that changes rooms crosses at the doorway.
  const crossings: number[] = [];
  const lastX = new Map<number, { x: number; y: number }>();
  const deadline = Date.now() + 25_000;
  while (Date.now() < deadline && crossings.length < 2) {
    for (const q of (await world(ada.page)).zombies) {
      const was = lastX.get(q.id);
      if (was && (was.x - 10) * (q.x - 10) < 0) crossings.push(was.y + ((10 - was.x) * (q.y - was.y)) / (q.x - was.x));
      lastX.set(q.id, { x: q.x, y: q.y });
    }
    await ada.page.waitForTimeout(120);
  }
  expect(crossings.length).toBeGreaterThan(0);
  for (const y of crossings) { expect(y).toBeGreaterThan(3.5); expect(y).toBeLessThan(6.5); }

  for (const p of [ada, bo]) await p.ctx.close();
});

test('scanning a building: the briefing, filming in clips with a motion log, an upload that survives a failure', async ({ browser }) => {
  // Clips of two seconds and a three-second minimum, so the test does not film for a minute.
  const ada = await phone(browser, 'Ada', { query: 'scanclip=2&scanmin=3' });
  const token = await signIn(ada);
  await ada.page.getByTestId('new-scan').click();

  // The briefing: what makes a good scan, a name, and how high the phone is held (which sets the map's size).
  const brief = ada.page.getByTestId('scan-brief');
  await expect(brief).toContainText('Walk slowly');
  await expect(brief).toContainText('Finish back where you started');
  await expect(ada.page.getByTestId('scan-start')).toBeDisabled();
  await ada.page.getByTestId('scan-name').fill('Flat 4B');
  await ada.page.getByTestId('scan-height').fill('5');
  await expect(brief).toContainText('Between 0.6 and 2.0 metres');
  await expect(ada.page.getByTestId('scan-start')).toBeDisabled();
  await ada.page.getByTestId('scan-height').fill('1.4');
  await shot(ada.page, '07-scan-brief');
  await ada.page.getByTestId('scan-start').click();

  // Filmed sideways: upright, it only asks for the turn.
  await expect(ada.page.getByTestId('scan-capture')).toContainText('Turn your phone sideways');
  await ada.page.setViewportSize(LANDSCAPE);
  await expect(ada.page.getByTestId('scan-clips')).toHaveText('ready');
  // This simulated camera knows its own field of view and which way is down; a phone would leave both out.
  await ada.page.evaluate(() => { (window as unknown as { __loonieCamera: unknown }).__loonieCamera = { fov_h_deg: 68, g: [0, 1, 0] }; });
  await ada.page.getByTestId('scan-record').click();
  await expect(ada.page.getByTestId('scan-clips')).toHaveText('clip 1');
  await expect(ada.page.getByTestId('scan-finish')).toBeDisabled();           // too short to be a scan yet
  await expect(ada.page.getByTestId('scan-tip')).toContainText('Keep going');
  await ada.page.evaluate(() => window.__loonieSim!.step(4));                 // four steps while filming
  await shot(ada.page, '07-scan-capture');
  // Recording rolls over into a new clip by itself.
  await expect(ada.page.getByTestId('scan-clips')).toHaveText('clip 3', { timeout: 10_000 });
  await ada.page.waitForTimeout(700);                                        // a clip cut off after a split second is not kept
  await ada.page.evaluate(() => window.__loonieSim!.step(3));
  await ada.page.waitForTimeout(300);                                        // long enough for the log to note them
  await expect(ada.page.getByTestId('scan-finish')).toBeEnabled();

  // The first upload attempt fails part-way (the connection drops). The scan is kept and the retry carries on.
  let dropped = 0;
  await ada.page.route('**/files/**', (route) => (dropped++ < 3 ? route.abort() : route.continue()));
  await ada.page.getByTestId('scan-finish').click();
  await expect(ada.page.getByTestId('scan-upload')).toContainText('The upload stopped', { timeout: 15_000 });
  await expect(ada.page.getByTestId('scan-error')).toContainText('did not get through');
  await shot(ada.page, '07-scan-upload-failed');
  await ada.page.getByTestId('upload-retry').click();

  // Done: back on My maps, where it waits for the pipeline.
  await expect(ada.page.getByTestId('scan-Flat 4B')).toContainText('Waiting to start', { timeout: 15_000 });
  await shot(ada.page, '07-scan-queued');

  // One scan on the server, not two, and its files are what the pipeline expects.
  const mine = await (await fetch(`${API}/maps/mine`, { headers: { authorization: `Bearer ${token}` } })).json();
  expect(mine.scans).toHaveLength(1);
  expect(mine.scans[0].status).toBe('queued');
  const root = path.join(__dirname, 'output', 'storage', 'scans');
  const folder = fs.readdirSync(root).map((u) => path.join(root, u, mine.scans[0].id)).find((f) => fs.existsSync(f))!;
  const meta = JSON.parse(fs.readFileSync(path.join(folder, 'scan.json'), 'utf8'));
  expect(meta.name).toBe('Flat 4B'); expect(meta.phone_height_m).toBe(1.4); expect(meta.device.os).toBe('web');
  expect(meta.clips.length).toBeGreaterThanOrEqual(3);
  let steps = 0, seconds = 0;
  meta.clips.forEach((c: { file: string; log: string; duration_s: number }, i: number) => {
    expect(c.file).toBe(`clip-${String(i).padStart(3, '0')}.mp4`);
    const video = fs.readFileSync(path.join(folder, c.file));
    expect(video.length).toBeGreaterThan(2000);                               // real recorded video, not a stub
    const log = JSON.parse(fs.readFileSync(path.join(folder, c.log), 'utf8'));
    expect(log.fov_h_deg).toBe(68);
    expect(log.samples.length).toBeGreaterThan(c.duration_s * 6);             // about ten a second
    expect(log.samples[0].t).toBeLessThan(0.3);
    expect(log.samples[log.samples.length - 1].t).toBeGreaterThan(c.duration_s - 0.4);
    for (const s of log.samples) { expect(s.g).toEqual([0, 1, 0]); expect(s.steps).toBeGreaterThanOrEqual(steps); steps = s.steps; }
    seconds += c.duration_s;
  });
  expect(steps).toBe(7);                                                      // every step taken while filming is in the log
  expect(seconds).toBeGreaterThan(5);
  await ada.ctx.close();
});

test('importing a LiDAR capture: the wrong kind of file is refused, the upload survives a dropped connection, the archive arrives whole', async ({ browser }) => {
  const ada = await phone(browser, 'Ada');
  const token = await signIn(ada);
  await ada.page.getByTestId('new-scan').click();
  await expect(ada.page.getByTestId('scan-brief')).toContainText('Scanned it with LiDAR already?');
  await ada.page.getByTestId('scan-import').click();

  // What to export, from which apps, and why a bare 3D model will not do.
  const screen = ada.page.getByTestId('scan-import-screen');
  await expect(screen).toContainText('Polycam: export "Raw data"');
  await expect(screen).toContainText('3D Scanner App: export "All data"');
  await expect(screen).toContainText('A 3D model on its own');
  await expect(ada.page.getByTestId('capture-send')).toBeDisabled();
  await ada.page.getByTestId('scan-name').fill('Garage');
  await expect(ada.page.getByTestId('capture-send')).toBeDisabled();            // a name alone is not enough

  const choose = async (file: { name: string; mimeType: string; buffer: Buffer }) => {
    const chooser = ada.page.waitForEvent('filechooser');
    await ada.page.getByTestId('capture-pick').click();
    await (await chooser).setFiles(file);
  };
  // A 3D model is not a capture: refused in words, and it cannot be sent.
  await choose({ name: 'garage.obj', mimeType: 'application/octet-stream', buffer: Buffer.from('v 0 0 0\n') });
  await expect(ada.page.getByTestId('capture-problem')).toContainText('not a zip');
  await expect(ada.page.getByTestId('capture-send')).toBeDisabled();

  // The capture itself. (An empty archive padded out; what is in it is the pipeline's business, tested there.)
  const archive = Buffer.concat([Buffer.from('PK\x05\x06'), Buffer.alloc(18), Buffer.alloc(700 * 1024, 7)]);
  await choose({ name: 'Garage-poly.zip', mimeType: 'application/zip', buffer: archive });
  await expect(ada.page.getByTestId('capture-picked')).toContainText('Garage-poly.zip');
  await expect(ada.page.getByTestId('capture-picked')).toContainText('700 KB');
  await expect(ada.page.getByTestId('capture-problem')).toHaveCount(0);
  await shot(ada.page, '07-import-chosen');

  // The connection drops during the upload: it says so, and trying again does not make a second scan.
  let dropped = 0;
  await ada.page.route('**/files/**', (route) => (dropped++ < 1 ? route.abort() : route.continue()));
  await ada.page.getByTestId('capture-send').click();
  await expect(ada.page.getByTestId('scan-importing')).toContainText('The upload stopped', { timeout: 15_000 });
  await expect(ada.page.getByTestId('scan-error')).toContainText('did not get through');
  await shot(ada.page, '07-import-failed');
  await ada.page.getByTestId('upload-retry').click();
  await expect(ada.page.getByTestId('scan-Garage')).toContainText('Waiting to start', { timeout: 15_000 });

  const mine = await (await fetch(`${API}/maps/mine`, { headers: { authorization: `Bearer ${token}` } })).json();
  expect(mine.scans).toHaveLength(1);
  expect(mine.scans[0].kind).toBe('import');
  expect(mine.scans[0].status).toBe('queued');
  const root = path.join(__dirname, 'output', 'storage', 'scans');
  const folder = fs.readdirSync(root).map((u) => path.join(root, u, mine.scans[0].id)).find((f) => fs.existsSync(f))!;
  expect(fs.readdirSync(folder).sort()).toEqual(['capture.zip', 'scan.json']);
  expect(fs.readFileSync(path.join(folder, 'capture.zip')).equals(archive)).toBe(true);       // byte for byte
  const meta = JSON.parse(fs.readFileSync(path.join(folder, 'scan.json'), 'utf8'));
  expect(meta.kind).toBe('import');
  expect(meta.capture).toEqual({ file: 'capture.zip', bytes: archive.length });
  expect(meta.device.imported).toBe('Garage-poly.zip');
  await ada.ctx.close();
});

test('a camera that stops recording part-way through a scan does not lose what was filmed', async ({ browser }) => {
  const ada = await phone(browser, 'Ada', { query: 'scanclip=2&scanmin=3' });
  const token = await signIn(ada);
  await ada.page.getByTestId('new-scan').click();
  await ada.page.getByTestId('scan-name').fill('Cellar');
  await ada.page.getByTestId('scan-start').click();
  await ada.page.setViewportSize(LANDSCAPE);
  await ada.page.getByTestId('scan-record').click();
  await expect(ada.page.getByTestId('scan-clips')).toHaveText('clip 2', { timeout: 10_000 });

  // The camera refuses to start another clip (on a phone: another app took it, or it ran out of space).
  await ada.page.evaluate(() => {
    (window as unknown as { MediaRecorder: unknown }).MediaRecorder = class { static isTypeSupported() { return true; } constructor() { throw new Error('the camera is gone'); } };
  });
  // The clip being filmed finishes; the next cannot start. The screen says so and offers what there is.
  await expect(ada.page.getByTestId('scan-tip')).toContainText('The camera stopped recording', { timeout: 10_000 });
  await expect(ada.page.getByTestId('scan-clips')).toHaveText('ready');
  await shot(ada.page, '07-scan-stopped-early');
  await ada.page.getByTestId('scan-finish').click();
  await expect(ada.page.getByTestId('scan-Cellar')).toContainText('Waiting to start', { timeout: 15_000 });

  // Both clips that were filmed before it stopped are on the server.
  const mine = await (await fetch(`${API}/maps/mine`, { headers: { authorization: `Bearer ${token}` } })).json();
  const root = path.join(__dirname, 'output', 'storage', 'scans');
  const folder = fs.readdirSync(root).map((u) => path.join(root, u, mine.scans[0].id)).find((f) => fs.existsSync(f))!;
  const meta = JSON.parse(fs.readFileSync(path.join(folder, 'scan.json'), 'utf8'));
  expect(meta.clips).toHaveLength(2);
  for (const c of meta.clips) expect(fs.statSync(path.join(folder, c.file)).size).toBeGreaterThan(2000);
  await ada.ctx.close();
});
