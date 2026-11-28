# Handoff

For whoever picks this up next. Two pieces of work are described here, the
newest first.

# Version 2: Bluetooth blaster, scanned maps, camera positioning

Written at the end of the session that built it. It was built as the local
branch `fortirl-v2` and never pushed to the repository it started in, on the
owner's instruction; it was handed over as a git bundle to be moved into a
new repository. `docs/SETUP.md` says how to run every part for real.

## What exists

```
hardware/blaster/     the printable blaster, version 0.6 (CadQuery source, 15 STLs, pictures, wiring, parts list).
                      Includes a folding stand: two legs on a head that slides onto a rail under the barrel
firmware/gun/         ESP32 firmware: two switches -> Bluetooth Low Energy. Logic in include/gun_core.h
mobile/src/gun/       the app's side of the blaster: packets, pairing, reconnecting
mobile/src/scan/      filming a building in clips with a motion log; resumable upload
mobile/src/loc/       camera positioning during a match: stills, the service, field of view, map scale
mobile/src/account/   sign-in (Supabase, or by name on a development server) and the scans/maps API
mobile/src/ui/SquadLayer.tsx   name tags over squadmates, a tracer for every shot
backend/app/api.py    HTTP: account, scans, saved maps, the pipeline's reports
backend/app/{auth,store,storage,pipeline,config}.py   who is signed in; Postgres; files; starting the pipeline; settings
pipeline/fortmap/     scan (filmed clips, or an imported LiDAR capture) -> map.json + loc.npz (+ splat on a GPU);
                      the positioning service; storage; the per-scan job; the local worker
pipeline/modal_app.py the Modal deployment (never deployed)
pipeline/synth/       generates two test buildings with scans and ground truth
supabase/migrations/  tables, row security, the storage bucket
docs/protocols.md     THE CONTRACT between all of the above. Change it first, then the code.
docs/SETUP.md         what the owner does next
```

## How to convince yourself it works

```sh
cd backend && TEST_DATABASE_URL=postgresql://... .venv/bin/python -m pytest -q
sh firmware/gun/test/run_host_tests.sh
cd pipeline && ./synth/make_data.sh && node synth/dense_walk.cjs && .venv/bin/python -m pytest -q
cd pipeline && .venv/bin/python -m tools.app_fixture          # prepares the app's positioning test
cd mobile && npm run typecheck && npm run test:logic
cd mobile && npx expo export --platform web --output-dir dist && npx playwright test -c e2e/playwright.config.ts --trace off
E2E_SYSTEM=1 npx playwright test -c e2e/playwright.config.ts --trace off system.spec.ts     # the whole loop; about ten minutes
cd hardware/blaster && python blaster.py && NODE_PATH=../../mobile/node_modules node render.cjs   # needs cadquery and trimesh
```

The last line rebuilds the blaster: the print files, `report.json` and the
pictures. In `report.json` every check whose name says "hit" should be 0,
except `stand_sliding_off_legs_folded_hits_muzzle_mm3`, which is meant not
to be: a folded stand cannot slide off the rail.

The two tests worth reading before changing anything near them:

- `mobile/e2e/positioning.spec.ts`: a walk through a generated building is
  played into the app's camera; the app has to find and follow itself using
  the real positioning service and a map the real pipeline built. It prints
  and saves the error it measured (`e2e/output/positioning-report.json`).
- `mobile/e2e/system.spec.ts`: a scan is uploaded to a real game server,
  which runs the real pipeline, which reports back; the map appears in the
  app; a mission is played on it with camera positioning.

## What is not verified

`docs/SETUP.md` ends with the full table. The short version: no real
blaster, no real phone camera, no Supabase project, no Modal account and no
GPU were available. Everything was tested one layer in from each of those.

## Things a successor should know

- **`g` and `fov_h_deg` are not sent by real phones** (`mobile/src/scan/recorder.ts`,
  `mobile/src/loc/visual.ts`). How a phone's motion axes map to its camera
  picture is unverified, so the app does not claim it. The pipeline and the
  service work without both. Sending a correct `g` would let the service
  reject more wrong answers; do it only after checking on a device.
- **Stills are taken with `takePictureAsync` once a second** (`mobile/src/loc/camera.tsx`).
  If that stutters or clicks on a phone, the fix is a frame-grabbing camera
  library, behind the same `grabFrame()`.
- **What limits positioning is the walking between fixes, not the fixes.**
  The service's answers are within centimetres on the test building; the
  app's median error over a walk is about 0.3 m. Measured on that walk, it
  splits into two parts of similar size (`mobile/src/game/position.ts`):
  the estimate trails the walker by about 0.16 m, because a step is only
  counted once it has been taken; and it wanders about 0.13 m to either
  side, because each step is laid along the way the blaster points, and the
  walker sweeps the camera 20 degrees either side as they go. Moving
  smoothly at the pace of the steps instead of in strides, and working the
  direction of travel out from successive fixes, would shrink both.
- **The reconstruction does not come out the same twice.** COLMAP on several
  threads is not deterministic, and a cached build hides it: three faults in
  this work were only found by generating the test data afresh and building
  from nothing. If a pipeline test fails after a rebuild, look at the map
  (`python -m tools.compare`) before the bar. `pipeline/README.md`, "Known
  limits", says what each safeguard is for and what it costs.
- **Frames beside a weak place in the reconstruction are thrown away on
  purpose** (`pipeline/fortmap/sfm.py`, `drop_strays`). The office scan loses
  57 of 323 frames that way, and a phone looking into the affected room gets
  no answer. Before the rule it got a confident answer a metre out.
- **A LiDAR import has never seen a real export.** `pipeline/fortmap/importers.py`
  reads Polycam's raw data and 3D Scanner App's all-data layouts as publicly
  described, and is tested with captures its own tests write. The first real
  zip is the real test; keep it.
- **A resized map is not rebuilt.** The positioning database stays in the
  scan's own metres; the server tells phones the factor (`loc.scale`) and
  they convert. See protocols section 4, "Whose metres".
- **The pipeline imports the server's map code** (`pipeline/fortmap/server_rules.py`)
  rather than copying it, so a map the pipeline accepts is one the server
  accepts. The Modal image copies `backend/app` in for that reason.
- **Each real wall comes out as two lines**, one per face. Zombies and
  bullets treat both as walls, which is right; the plan looks double-lined.
- **Low furniture is floor, tall furniture is wall.** See `pipeline/README.md`.
- **The blaster has never been printed.** Its fits and spring clicks (the
  trigger, the magazine, the stand's rail, the stand's legs) are checked
  for collisions in the model and nothing more. `hardware/blaster/README.md`,
  "Things to check on the first print", names the number to change for
  each one.
- `npm run test:logic` in `mobile/` clears `e2e/output/`, screenshots
  included. Copy anything you want to keep first.
- The old Wi-Fi blaster path (`/device`, UDP discovery, `pair_gun`) is gone
  from the server and the app. `git show 4b389e7` has it if it is ever wanted.

# Earlier: zombie sprites from a 3D model

Written at the end of the session that made the branch
`claude/sleepy-newton-1x9xfw`. That work is merged into `main`.

## What that branch did

The game draws zombies as flat images over the camera. Those images now come
from a 3D model, rendered ahead of time. Nothing draws 3D on the phone.

```
assets/zombies/source/model.gltf     the model (Blockbench glTF, skin embedded)
scripts/make-zombie-sprites.mts      renders it: three.js in headless Chromium
assets/zombies/<type>-<clip>.webp    12 sheets: walker|runner|brute|boss x move|attack|die
src/ui/zombieSheets.ts               GENERATED: frame size, grid, scale, offsets, timing, brightness
src/ui/zombieSources.ts              GENERATED: the require() of each sheet
src/ui/spriteBox.ts                  pure maths: which angle, which frame, where it goes
src/ui/ZombieSprite.tsx              draws one frame + shadow, aim outline, hit flash, health bar
src/ui/ZombieLayer.tsx               per camera frame: project, pick facing and frame, cull, edge markers
src/game/zombies.ts                  ZombieBuffer now tracks each zombie's heading; corpses keep it
```

How a frame is chosen:

1. `ZombieBuffer.push` works out each zombie's heading from how it moved
   between server snapshots (only while it is chasing; smoothed).
2. `turnOf` gives how far it is turned from facing this player; `facing`
   picks the nearest of five drawn angles (0, 45, 90, 135, 180) and whether
   to mirror, with hysteresis so it does not flicker between two.
3. `frameAt` picks the frame from the clock (move and attack loop; die plays
   once over `DEATH_FX_S`, 0.75 s, then fades).
4. `cellPlace` puts the frame so its floor line is at the feet. Frames are
   not centred on the body: each sheet says where its frames are centred
   (`forward`, `side`), because arms reach ahead and a fallen body lies to
   one side.

The model file has **no walk animation**, only a pose. The render script
makes the movement itself, in `pose()`: leg swing, arms out, alternating claw
for the attack, tipping over sideways for the death. The four types are the
same six boxes resized and posed differently; see `KINDS` in the script.

To change the art, edit `KINDS` / `pose()` / the lights in the script and run:

```sh
cd mobile
npm run zombie-sprites -- --proof /tmp/proof.png     # look at the proof image
```

Do not edit the two generated modules by hand. A different model works if it
has the same part names (`waist`, `body`, `head`, `rightArm`, `leftArm`,
`rightLeg`, `leftLeg`); otherwise `setUp()` and `pose()` need adapting.

## Running and testing

```sh
# backend
cd backend && .venv/bin/python -m pytest -q

# app
cd mobile
npm ci
npm run typecheck
npm run test:logic                                     # pure-logic tests, about 2 s
npx expo export --platform web --output-dir dist      # the e2e tests run against this build
npx playwright test -c e2e/playwright.config.ts --trace off    # everything; about 4 minutes
```

In the cloud container used for this session, Playwright needs
`CHROMIUM_PATH=/opt/pw-browsers/chromium`, and `E2E_BACKEND_PORT` /
`E2E_WEB_PORT` pick free ports. The e2e tests serve `dist/`, so **rebuild
`dist` after any app change** or you are testing the old code.

Tests that cover this work:

- `e2e/logic.spec.ts`: frame placement for every sheet, facing and
  mirroring, frame timing, heading tracking, and that every type is bright
  enough against the darkest scene and dark enough against white (from the
  `luminance` the renderer measured).
- `e2e/mission.spec.ts` "zombies are the 3D model…": a real match. A zombie is
  seen from the front, then side-on from both sides, then biting, then shot
  and falling. It steers the zombie by moving the second player, so it does
  not depend on luck.
- `e2e/ui.spec.ts` gallery test: all twelve sheets load.

Test hooks on the web build: `?sim=1` (simulated sensors), `?gallery=1`
(design gallery, includes every zombie type and state), `window.__loonieAR`
(what the last frame drew: per zombie `clip`, `row`, `mirror`, `frame`),
`window.__loonieSim`, `__loonieStore`, `__loonieZombies`, `__loonieTracking`.

## Verified, and not

Verified here, on the **web build** in headless Chromium: all of the above
tests, and by eye in the gallery and in matches (mission and endless).

**Not verified: a real phone.** This is the main risk.

- `Cell` in `ZombieSprite.tsx` has two paths. The web path (a `div` with the
  sheet as its background, CSS mask for the hit flash, `drop-shadow` filter
  for the aim outline) is what the tests see. The native path (an
  `expo-image` of the whole sheet behind a frame-sized clipping view,
  `tintColor` copies for flash and outline) has only been type-checked.
- Things to look at on a device: frames blinking when a zombie first
  appears, starts biting or falls (`ZombiePreload` is meant to prevent it);
  memory and frame rate with twenty zombies (three sheets per type, each up
  to 2048 px a side, about 15 MB decoded); the mirrored frames; WebP with
  alpha on older Android.
- `expo-image` is a new native dependency (`~58.0.18`). Fine in Expo Go;
  a development build needs rebuilding.

Two things were tuned for speed and should not be undone without measuring:

- `MAX_TALL` in `ZombieLayer.tsx` caps how big a point-blank zombie is drawn.
  Without it sprites reach thousands of pixels and slow everything down
  (it made a timing-sensitive e2e test fail).
- `OUTLINE_MAX_PX` in `ZombieSprite.tsx` skips the web outline filter on very
  large sprites, for the same reason.

## Open items

1. **Model licence and credit.** Who made `model.gltf` and under what licence
   is not recorded (`assets/zombies/CREDITS.md` says so). The design is
   Minecraft's, which belongs to Mojang / Microsoft. The owner should confirm
   both before the app is published. There is no credit line in the app.
2. **The owner's sounds are not wired in.** `sounds/*.mp3` at the repo root
   (hitmarker, knocked, pistol_shot, rifle_shot, shotgun_shot, sniper_shot,
   revive, zombie, peterloading) are not used by the app. The app plays
   synthesised placeholders from `mobile/assets/sounds/*.wav`, mapped in
   `mobile/src/game/sound.ts` (`FILES`, `VOLUME`). Wiring them in means
   copying them under `mobile/assets/sounds/`, pointing `FILES` at them and
   checking levels. There is no cue yet for a zombie groan or for loading.
   Nobody asked for this yet; ask before doing it.
3. **The server only spawns walkers** (`backend/app/world.py`, `TYPES`). The
   runner, brute and boss sprites exist and show in the gallery, but never
   appear in play until the server sends type codes 1 to 3.
4. **The walkthrough video is out of date.** It was recorded before endless
   mode and shows the old code-drawn zombies.
5. **Idle zombies** (no player left to chase) reuse the walk at 30% speed.
   There is no idle animation.
6. **A zombie shot from behind** still falls the same way. One fall per type.
7. Stride speed is set by eye (`seconds` per clip in `KINDS`), not matched to
   the server's walking speed, so feet slide a little.

## History of this piece of work, briefly

The first version of this used a different, realistic model ("Zombie" by
pxltiger, from Sketchfab) with its own skeletal animations. The owner then
asked to switch to the Minecraft zombie and drop the old one. Nothing of the
first model is in the repository. The pipeline is the same; what changed is
the loader (glTF instead of FBX) and that animation is now made in `pose()`
instead of read from files.
