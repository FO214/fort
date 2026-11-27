# FortIRL

**Survive together.** A 1–4 player co-op zombie game played on phones mounted
on Nerf guns, inside one building. The server owns the zombies; each phone
draws them over its camera from its own position and heading, and the
crosshair is the gun sight. The blaster's trigger and magazine reach the phone
over Bluetooth, and a squad can play in any building one of them has scanned.

The build spec is [docs/pve-plan.md](docs/pve-plan.md). The interface follows
the BLACKSITE design system: see [mobile/README.md](mobile/README.md#the-design-system).

(The project started life as LOONIE. The name survives in a few identifiers
that are not worth breaking: the `LOONIE_TUNING` and `LOONIE_DEFAULT_MAP`
server settings, the `LOONIE:HELI` text on the printed helicopter sign, and
the test hooks.)

```
backend/    FastAPI + WebSocket server: world, waves, mission, rules,
            accounts, scans and saved maps                              → backend/README.md
mobile/     Expo / React Native app: sensors, AR view, HUD, the blaster
            over Bluetooth, scanning a building, camera positioning     → mobile/README.md
pipeline/   turns a scan into a map and a positioning database; the
            positioning service; the Modal deployment                   → pipeline/README.md
firmware/   ESP32 blaster: trigger and magazine switches over Bluetooth → firmware/gun/README.md
hardware/   the printable blaster: CAD source, STLs, wiring, parts list → hardware/blaster/README.md
supabase/   database tables and storage rules
docs/       the build spec, the contracts between the parts, and setup
```

**Two documents to read first:**

- [docs/protocols.md](docs/protocols.md): exactly what the blaster, the app,
  the server and the pipeline say to each other. One page, kept true.
- [docs/SETUP.md](docs/SETUP.md): what to do, in order, to run all of this
  for real (Supabase, Modal, the server, phone builds, blasters), and the
  honest list of what has never been run on real hardware or accounts.

## Where the build is

| Step | What | State |
|---|---|---|
| 1 | Server core: world, waves, shot validation | done |
| 2 | Phone AR + shooting | done |
| 3 | Full mission: knock, revive, helicopter, holdout, extraction | done |
| 4 | Blaster | **rebuilt for v2.** Printable shell with a hinged magazine and two magnetic switches (`hardware/blaster/`). Firmware talks Bluetooth Low Energy straight to its player's phone; the server no longer relays it. Logic tested on a PC; the app side tested against a simulated blaster. Not yet run on a board. |
| 5 | Maps | The Schmeichel ground floor (GPS), an open arena (GPS), and **any building you scan** (v2): film a walk through it, and a few minutes later it is a map with walls, doors and zombie routes. |
| 6 | Variety and feel | part done: four gun classes (as plain stat tables), sound and haptic cues, keep-awake. The phone can draw walkers, runners, brutes and a boss; the server still only spawns walkers |
| 7 | Zombie art | done: a block-built zombie model rendered into sprite sheets → `mobile/README.md` |
| UI | BLACKSITE design system | done: every screen, the HUD and all overlays → `mobile/README.md` |
| Modes | Mission and Endless | done → `backend/README.md` |
| v2 | Squad on screen | done: every player's name over them at their real distance, and a tracer for every shot anyone fires |
| v2 | Accounts and saved maps | done on the server and in the app, against a development sign-in; Supabase itself not yet connected → `docs/SETUP.md` |
| v2 | Mapping pipeline | done and tested on rendered scans of two generated buildings; no real phone video yet → `pipeline/README.md` |
| v2 | Camera-only positioning | done: on a scanned map no GPS or compass is used. Tested end to end with rendered pictures through the app's camera path; no real phone yet |
| v2 | Gaussian splat of the scan | written; needs a GPU, never run |

## The building map

`backend/maps/schmeichel.json` is the ground floor of the Ronald D. Schmeichel
Building at Western University.

- **Outline and position are real.** They come from OpenStreetMap (way
  1300081894), so a phone's GPS lands in the right place on it.
- **The interior comes from a walkthrough video, not a floor plan.** Expect
  walls to be right to a few metres. It covers what the video shows: the
  atrium at the building's elbow, the long concourse up the north wing, the
  side corridor to the exit doors, and the Founders Café at the north end.
  The rooms east of the concourse and the whole south wing are closed.
- **The squad starts in the café. The helicopter is in the atrium**, about
  15 m in from the main (courtyard) entrance, on the line of the concourse.
  That is 59 m away, straight down the concourse.

`docs/schmeichel-map.svg` is a picture of it (walls, zombie routes, spawn
points, start, helicopter) to check against the real place. To change the
map, edit the numbers at the top of `backend/tools/build_schmeichel.py` and
run it; that rewrites both the JSON and the picture. The host picks the map in the lobby,
or start the server with `LOONIE_DEFAULT_MAP=schmeichel` to make it the default.

There is nothing to print or hang up: extraction is a hold button on the
screen, not a code to scan.

## Run everything

```sh
# server
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# app (another terminal), then open in Expo Go on each phone. Needs Node 22.13 or newer.
cd mobile && npm install && npx expo start --go
```

That is a development server and Expo Go: enough for missions on the
built-in maps, with the on-screen fire button. The blaster needs a build of
the app (Bluetooth is not in Expo Go), and scanned maps need the pipeline
and the positioning service: `docs/SETUP.md`.

## Test everything

```sh
cd backend && .venv/bin/python -m pytest                 # server (add TEST_DATABASE_URL for the Postgres tests)
cd mobile && npm run typecheck && npm run e2e            # app: logic tests, then simulated phones against a real server
sh firmware/gun/test/run_host_tests.sh                   # blaster logic, on a PC
cd pipeline && ./synth/make_data.sh && .venv/bin/python -m pytest    # mapping pipeline, on generated buildings (slow the first time)
```

The app's positioning and whole-system tests run only when the pipeline is
set up beside it; `mobile/README.md` and `pipeline/README.md` say how.

## Decisions made while building

Version 2 (blaster over Bluetooth, scanned maps, camera positioning):

- **The blaster talks to the phone, not the server.** One hop instead of
  three, no Wi-Fi password in the firmware, and it works wherever the phone
  does. Pairing is "pull the trigger of the one you are holding".
- **On a scanned map nothing comes from GPS or the compass.** The camera
  says where the phone is about once a second; steps and the motion sensor
  carry it in between. The blaster's magnets make a compass useless anyway.
- **A map is playable before its 3D model exists.** The floor plan and the
  positioning database take minutes on a CPU; the Gaussian splat needs a GPU
  and only decorates the map's page. If it cannot be made the map says so.
- **Accounts are only for saved maps.** Nobody needs one to play, and a
  guest can join a mission on someone else's scanned map.
- **A scan's real-world size comes from how high the phone was held**, which
  the app asks for. Plain video has no scale of its own. The owner can then
  correct it by measuring one thing ("this doorway is really 0.9 m").
- **Walls stop bullets and hide zombies**, on every map that has walls. A
  shot at a zombie behind a wall is spent on the wall.
- **Zombies prefer to appear out of sight** on a scanned map: spawn points
  no player has a line to are used first.
- **Features are SIFT, not a learned model.** It runs on any CPU, needs no
  model download, and its patent has expired; the code has one seam where a
  stronger extractor can be swapped in later.

Earlier:

These go beyond the spec, or settle something it left open.

- **Endless mode ends only in a wipe.** There is no helicopter, so nothing to
  reach or extract on; the host's abort still returns everyone to the lobby.
  Each wave is bigger and its zombies 6% tougher than the last, so a run
  always ends. Each phone remembers the furthest wave it has reached.
- **Four gun classes: pistol, SMG, shotgun, rifle.** The lobby's class cards
  come straight from the server's table. Pistol, SMG and rifle carry the
  numbers the original regular, light and heavy classes had; the shotgun is
  new (hard-hitting, forgiving aim, 12 m reach). They differ only in their
  numbers so far.
- **The host can only start once everyone connected is ready.** The phone
  enforces this and says who it is waiting for; the server would still accept
  a start, so an older client is not locked out.
- **A deploy step sits between the lobby and the mission**: turn the phone,
  mount it, wait for a position, count in. The mission clock is the server's
  and is already running, so the step is short and a phone that rejoins
  mid-mission skips it.

- **The arena has no place in the real world.** The host's GPS fix at the
  moment they press Start becomes map (0, 0) for everyone, and the helicopter
  sits 30 m north of it. Nothing in the real world marks that spot; the
  host's "We're here" button covers the gap.
- **A phone with no GPS fix yet** is treated as standing at the map's start
  point until its first fix arrives.
- **GPS is trusted less while you stand still** (no steps detected), so
  indoor noise does not slide the zombies around; if fixes keep disagreeing
  in one direction it is trusted more again.
- **Extraction needs 2 holders, or 1 if only one player is not dead.** The
  spec says "1 if playing solo"; without the second half a squad whose
  teammates died could never leave.
- **Revive range adds both phones' GPS accuracy** (up to 25 m of slack),
  because two people standing together can read as metres apart indoors.
- **A dropped phone** stops being chased, and stops counting toward "is
  anyone standing", after 20 s.
- **The landscape compass correction follows gravity** rather than a fixed
  +90°, so it is right whichever way round the phone sits on the gun.
