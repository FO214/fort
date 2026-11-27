/**
 * Accounts and scanned maps, through the real app against a real server.
 * The mapping pipeline's part is played by the test (helpers.saveScannedMap),
 * which reports a finished floor plan the way the pipeline does.
 */
import { test, expect } from '@playwright/test';
import {
  accountToken, createSquad, hud, intoMission, joinSquad, phone, place, saveScannedMap, shot, startMission, world,
} from './helpers';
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
  await saveScannedMap(token, 'Home', TWO_ROOMS);
  await ada.page.getByTestId('back-top').click();
  await ada.page.getByTestId('maps-open').click();
  await expect(ada.page.getByTestId('scan-Office')).toContainText('Building the map: camera path');
  await expect(ada.page.getByTestId('map-Home')).toContainText('200 m² · 60 m walked');
  await expect(ada.page.getByTestId('map-Home')).toContainText('The 3D view is still being made');
  await shot(ada.page, '06-maps-list');

  // The list keeps itself up to date: the Office scan finishes while it is on screen.
  const raw = JSON.stringify({ scan_id: pending.scanId, status: 'playable', stage: 'floor plan', fraction: 0.8, map: TWO_ROOMS, files: {} });
  const { createHmac } = await import('node:crypto');
  const { HOOK_SECRET } = await import('./playwright.config');
  const { API } = await import('./helpers');
  expect((await fetch(`${API}/hooks/pipeline`, { method: 'POST', body: raw, headers: { 'content-type': 'application/json', 'X-Fort-Signature': createHmac('sha256', HOOK_SECRET).update(raw).digest('hex') } })).ok).toBe(true);
  await expect(ada.page.getByTestId('map-Office')).toBeVisible({ timeout: 10_000 });
  await expect(ada.page.getByTestId('scan-Office')).toHaveCount(0);

  // One map, opened: its floor plan and what can be changed.
  await ada.page.getByTestId('map-Home').click();
  const sheet = ada.page.getByTestId('map-sheet');
  await expect(sheet.getByTestId('map-plan')).toBeVisible();
  await expect(sheet.getByTestId('map-stats')).toContainText('200 m² · 60 m walked · 6 walls');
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
  await expect(ada.page.getByTestId('gps')).toContainText('Camera positioning');
  await expect(bo.page.getByTestId('gps')).toContainText('Camera positioning');
  await expect(bo.page.getByTestId('map-name')).toHaveText('Home');
  await shot(ada.page, '06-lobby-scanned-map');

  await startMission([ada, bo]);
  for (const p of [ada, bo]) await intoMission(p);
  // Nobody has been placed yet: the HUD says what to do about it.
  await expect(ada.page.getByTestId('hint')).toContainText('Finding you');
  expect((await world(ada.page)).me.hasFix).toBe(false);

  // The "camera" (the simulator standing in for it) finds them: Ada in the west room facing the doorway, Bo beyond it.
  await place(ada.page, 3, 5, 90);
  await place(bo.page, 15, 5, 270);
  await expect(ada.page.getByText('Finding you')).toHaveCount(0);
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
