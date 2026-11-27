# FortIRL mobile

Expo / React Native client. The phone sits on a Nerf gun in landscape; the
camera shows the room, zombies are drawn over it, and the crosshair in the
middle of the screen is the gun sight.

## Run it on phones

The app is on **Expo SDK 58** (React Native 0.88). There are two ways to put
it on a phone, and they differ in one thing: **Bluetooth**.

| | Expo Go | Development build |
|---|---|---|
| Get it | App Store / Play Store | `eas build --profile development` once, then install it (see *Building for a phone*) |
| Start | `npx expo start --go` | `npx expo start` |
| Missions, camera, scanning, accounts | yes | yes |
| The blaster (Bluetooth) | **no**: the pairing control says Bluetooth is not available, and you fire with the on-screen button | yes |

Expo Go cannot contain the Bluetooth library, so anything involving the
blaster needs the development build.

**You need Node.js 22.13 or newer** (24.3+ and 26+ also work). On an older
Node the dev server stops at startup with `URL.parse is not a function`.
Check with `node --version`; get the LTS installer from nodejs.org.

1. **Server.** On a laptop, from `../backend`:
   ```sh
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
   Note the laptop's LAN IP (`ipconfig getifaddr en0` on macOS).
2. **App.** From this folder:
   ```sh
   npm install
   npx expo start --go      # Expo Go; leave out --go for a development build
   ```
   Scan the QR on each phone (same Wi-Fi).
3. On the menu, open **Settings → Advanced** and set the server address to
   `ws://<laptop-ip>:8000/ws`. It's remembered.
4. One phone **creates** a mission; the others **join** with the
   four-character code. Pick a class, pair a gun if you have one, ready up.
   The host picks the **mode** (Mission, or Endless: no helicopter, waves
   until nobody is standing) and the map, and starts once everyone is ready.
5. Each phone then walks through **deploy**: turn it sideways, mount it on
   the blaster, wait for a position, count in.

### On an iPhone hotspot

Other phones on an iPhone hotspot may get only an IPv6 address, so they
cannot reach the laptop at a `172.20.10.x` address: Expo Go says "the
Internet connection appears to be offline". Serve both by the laptop's
name instead, which works over IPv4 and IPv6 (the name is
`scutil --get LocalHostName` plus `.local`):

```sh
# backend: '' listens on IPv4 and IPv6; 0.0.0.0 is IPv4 only
.venv/bin/uvicorn app.main:app --host '' --port 8000
# app
REACT_NATIVE_PACKAGER_HOSTNAME=My-Mac.local \
EXPO_PUBLIC_SERVER_URL=ws://My-Mac.local:8000/ws npx expo start
```

A server named this way at start-up wins over the address a phone remembers
from Settings, so step 3 is not needed and an old address cannot linger.

Camera and motion sensors need Expo Go (or https). A phone browser on plain
http will not get them.

If the mission screen does not turn sideways on an iPhone, switch off
Portrait Orientation Lock in Control Centre. On iOS 27 the system can refuse
an app's request to lock the screen (it does so under iPhone Mirroring), and
the game then follows however the phone is held.

**No newer Node yet?** The web build still works on Node 20, for a quick
check in a phone browser without camera or compass:
```sh
npm run export:web && npx serve -s dist -l 8081
```

## How the phone knows where things are

There are two kinds of map, and they place the player differently.

**On a scanned map** (one made from a walk through the building, see
*Scanning a building*) nothing comes from GPS or the compass:

- About once a second the phone takes a small still from the camera and
  sends it to the positioning service (`src/loc/visual.ts`), which answers
  with where on the map the picture was taken and which way it faced.
- Between answers the position moves on each detected step and the heading
  on the motion sensor, exactly as below. An answer is applied to where the
  phone *was* when the picture was taken, then what it has walked and turned
  since is added back, so a slow answer does not drag the player backwards.
- A frame the service cannot place (a blank wall, the floor, a blur) gives
  no answer and nothing is guessed. The HUD says "Finding you" until the
  first answer, and marks the position as a guess if answers stop.

**On a built-in map** (the arena, the Schmeichel building):

- **Position** (`src/game/position.ts`). GPS is the source of truth. Between
  fixes, each detected step moves the estimate 0.7 m along the heading. Every
  fix pulls the estimate toward itself, weighted by its reported accuracy and
  never faster than 3 m/s. While you stand still GPS is trusted less, so
  indoor noise does not slide the zombies around.
- **Heading and pitch** (`src/game/orientation.ts`). Turning comes from the
  motion sensor (smooth); the compass slowly corrects its drift. Pitch comes
  from the same sensor.
- **Zombies** (`src/game/zombies.ts`). The server sends positions 10 times a
  second; the phone draws the world 100 ms in the past, sliding between
  snapshots. The same numbers place a zombie on screen and decide whether
  the crosshair is on it. The phone also works out which way each one is
  walking, so it is drawn from the side this player sees it from.
- **Shooting.** Fire sends the zombies under the crosshair (nearest first)
  and where the gun pointed. The server has the last word.
- **Revive.** When a knocked teammate is within reach, a Hold to revive
  button appears bottom-centre. The phone keeps telling the server while it
  is held.
- **Extraction.** In the final wave a Hold to extract button appears
  bottom-centre; holding it tells the server. Nothing to scan.

`src/game/tracking.ts` ties the sensors to those modules and reports the
phone's pose to the server 8 times a second.

## The blaster

The blaster talks to its player's phone over Bluetooth Low Energy, and to
nothing else (`src/gun/`, contract in `docs/protocols.md` section 1). In the
lobby or from the HUD menu, **Pair blaster** looks for blasters nearby,
connects to up to four, and the first one whose trigger is pulled within ten
seconds becomes yours; the others are let go. The phone remembers it and
reconnects by itself, including mid-mission. A trigger pull fires, the
magazine button reloads, and the phone tells the blaster to flash and buzz
on each shot.

## Squadmates on screen

Every player's name floats over them at their real distance
(`src/ui/SquadLayer.tsx`), faint when a wall is in the way. Every shot
anyone fires draws a tracer from that player's muzzle to what it hit, or to
the wall that stopped it.

## Accounts and scanning a building

An account is only for saved maps; nobody needs one to play. **My maps** on
the main menu signs in (a code by email or Sign in with Apple in production;
by call sign on a development server) and lists your maps.

**Scan a new map** (`src/scan/`, `src/screens/ScanScreen.tsx`): a short
briefing, then you film the building sideways as you walk it. The film is
cut into clips of up to 40 seconds, each with a log of your steps, and the
upload carries on from where it stopped if the connection drops. The server
hands the scan to the mapping pipeline (`../pipeline`); a few minutes later
the map appears in **My maps** with its floor plan, where you can rename it
or correct its size. The host of a mission then picks it in the lobby.

**Import a capture** (`src/scan/importCapture.ts`), from the same briefing:
instead of filming, choose a zip exported from a LiDAR scanning app
(Polycam's raw data, 3D Scanner App's all data). It is uploaded as it is
and the pipeline does the rest; a map made this way has its true size
without anyone measuring a doorway.

## Layout

```
App.tsx               font loading, then the phase router: menu · join · maps · scan · lobby · playing · summary
src/theme.ts          every design token: colour, type, spacing, radius, materials, motion, touch
src/fonts.ts          Barlow Condensed, IBM Plex Sans, IBM Plex Mono
src/brand/            the Formation insignia and the FORTIRL wordmark, as geometry and components
src/assets/brand/     the same marks as SVG files (generated: npm run brand)
src/store.ts          zustand store; handles every server message
src/net/              WebSocket with token resume; wire types
src/sensors/          native (expo-location, expo-sensors) · web · sim (tests)
src/gun/              the blaster over Bluetooth: packets, pairing, reconnecting (native, web, and a stub)
src/loc/              camera positioning on a scanned map: stills, the question, the answer
src/scan/             filming a building in clips with a motion log; the resumable upload
src/account/          sign-in and the HTTP calls for scans and maps
src/game/             position, orientation, steps, zombies, tracking; identity, permissions,
                      feedback (haptics + sound), format (how values are written on screen)
src/screens/          MainMenu, JoinMission, Maps, Scan, Lobby, Deploy, Match, Results, Gallery
src/overlays/         Knocked, RevivePrompt, Extraction, Dead, FullMap, HudMenu, Connection,
                      Permission, Settings, Account
src/ui/               shared pieces. Portrait: Button, TextField, MissionCodeInput, Panel, Sheet,
                      StatusChip, RosterRow, ClassCard, PairGunControl. HUD: HudPanel, Crosshair,
                      HitMarker, ThreatMarker, SquadPanel, AmmoReadout, HudControls,
                      ObjectiveBanner, Minimap, MapView, HoldAction. Both: Icon, T, ProgressBar,
                      ProgressRing
src/ui/SquadLayer     name tags over squadmates and a tracer for every shot
src/ui/ZombieLayer    places sprites over the camera, works out the aim, marks unseen zombies
src/ui/ZombieSprite   draws one frame of a zombie, plus its outline, hit flash and health
src/ui/spriteBox      which frame, from which angle, and where it goes (pure maths, tested)
src/ui/zombieSheets   where every frame is in the sheets (generated: npm run zombie-sprites)
assets/zombies/       the sheets themselves (generated, with their credit)
assets/sounds/        audio cues (shots and the knock are recordings: npm run sounds:import; the rest are generated: npm run sounds)
e2e/                  Playwright: logic tests + simulated phones
```

## The design system

**BLACKSITE**: industrial typography, operational amber, a geometric
insignia. Solid surfaces first; dark glass only on the HUD, where the camera
has to stay visible.

- **Tokens.** `src/theme.ts` is the only place a colour, a type size or a
  spacing value is written down. Components read semantic names
  (`colors.status.health`, `type.hudValue`, `space[4]`).
- **Colour means one thing each.** Amber is the brand, the primary action and
  the objective. Olive is health and readiness. Red is damage and danger.
  Player colours identify a player and nothing else, and every one of them
  comes with a shape and a slot number. Zombie types have their own cues.
- **Never colour alone.** Ready is a word and a tick as well as olive; a
  knocked teammate is a word and a cross as well as red; the selected class
  says "Selected".
- **Type.** Barlow Condensed for titles, banners and buttons; IBM Plex Sans
  for labels and instructions; IBM Plex Mono for codes, ammo, distance and
  timers. Nothing on the HUD is set below 12 pt.
- **Over the camera.** Critical text sits on a dark plate, never straight on
  the image. Plates are as light as contrast allows: the logic tests
  composite each one over a pure white scene and check the text on it still
  clears WCAG AA.
- **Small screens lose detail, not legibility.** On a narrow or short screen
  the HUD drops teammates' bars, then the wave label, then the minimap, and
  shortens the objective's wording. The crosshair, own health, ammo, the
  objective, threat cues and the hold actions never go, and the type is
  never shrunk to make room.
- **Motion** is short timed eases that say something changed. Nothing
  bounces, and with the system's reduced-motion setting on, things simply
  change.
- **Sound and haptics** have separate switches (Settings, or the mission
  menu), and neither is ever the only sign of an event.

**The gallery** shows the whole system on one screen: palette, type,
buttons, fields, progress, roster, class cards, pairing states, every icon,
the four zombie types on light and dark, player identities, materials. Open
it from Settings → Advanced → Design system, or `?gallery=1` on the web build.

**What is drawn in code** and can be regenerated:

```sh
npm run brand        # src/assets/brand/*.svg and the app icons, from src/brand/geometry.ts
npm run sounds       # assets/sounds/*.wav, synthesised placeholders
npm run sounds:import  # the recorded cues, from ../sounds (needs ffmpeg); see scripts/recorded-sounds.mts
```

## The zombies

The zombies are a 3D model: a block-built, Minecraft-style zombie exported
from Blockbench as glTF, kept in `assets/zombies/source/model.gltf` (six
boxes on pivots, with its 64×32 skin embedded). See
`assets/zombies/CREDITS.md` for what is and is not known about where it
came from.

The phone does not draw the model live. It is rendered ahead of time into
sprite sheets (`assets/zombies/*.webp`), and the game draws flat frames from
them, which a phone can do for a whole crowd. Each sheet is one animation of
one type, seen from five angles: front, front quarter, side, back quarter,
back. The other three sides are the same frames mirrored. `ZombieLayer`
picks the angle from where the zombie is walking and where the player stands.

The model file has no walk in it, so the movement is made by the render
script (`pose` in `scripts/make-zombie-sprites.mts`): legs swinging, arms
held out, clawing for the attack, and tipping over sideways when shot.

| Type | Build | Moves | Edge light |
|---|---|---|---|
| Walker | the model as made | upright, arms straight out, an even plod | pale stone |
| Runner | thin, long in the limb | pitched right forward at a sprint | rust |
| Brute | half as wide again, arms like beams, small head | a slow, heavy, rocking walk | violet-grey |
| Boss | tall and lopsided: one arm huge and dragging, one small and held out | the heavy walk | crimson |

There is one model, so the other three types are the same boxes resized,
posed and paced their own way. Every type has three sheets: move, attack,
and die. A dark edge is drawn round every frame so a figure reads on a white
wall; the lighting is set so it reads in a dark room. A test checks both
from the brightness the renderer measured.

To render them again (after changing a type's build or pose, the lighting,
the number of frames, or the model itself):

```sh
npm run zombie-sprites                       # every type, from assets/zombies/source/
npm run zombie-sprites -- --proof out.png    # also a page of sample frames over dark, mid and white
npm run zombie-sprites -- --only walker      # one type; the generated modules are left alone
npm run zombie-sprites -- <folder>           # a different model with the same part names
```

The script runs three.js in a headless browser, writes
`assets/zombies/*.webp`, and regenerates `src/ui/zombieSheets.ts` (where
every frame is) and `src/ui/zombieSources.ts` (the images). Nothing else in
the app knows the model: to change the art, change the script's `KINDS` and
`pose`, or point it at another model, and run it.

## Tests

```sh
npm run typecheck
npm run test:logic   # position, orientation, steps, projection, aiming (no browser)
npm run e2e          # builds the web app, boots a backend, plays with simulated phones
```

The e2e uses Google Chrome if it is installed, otherwise run
`npx playwright install chromium` once. It starts its own backend on port
8010 with fast pacing and serves the web build on 8082, so a dev server on
8000/8081 is left alone.

Sensors are driven through `window.__loonieSim` (web build with `?sim=1`):
tests put each player at a map position, turn them to face a zombie, walk
them with step and GPS events, and press and hold the real on-screen
buttons. One test plays a whole mission with
four phones: knocked, revived, arrive, hold two waves, two extract while
two defend.

`e2e/ui.spec.ts` covers the screens around the mission: the menu's errors,
the code field, the permission briefing (`?perm=ask` stands in for a phone
that has not been asked), pairing with a simulated Bluetooth blaster that
speaks the real packets (searching, the ten-second window, paired, dropped,
back by itself), the deploy sequence, and
the HUD at four device sizes and three HUD scales, where it checks that no
critical piece overlaps another or leaves the screen. Tests skip the deploy
sequence with `?deploy=skip` unless they are about it.

`e2e/maps.spec.ts` covers accounts and maps: signing in, a scan being
processed and then playable, renaming and resizing a map, the scan flow
itself (a real recording from the test camera, cut into clips, uploaded
through a dropped connection), importing a LiDAR capture (the wrong kind
of file refused, a dropped connection, the archive on the server byte for
byte), and a mission on a scanned map where walls hide zombies and stop
bullets.

`e2e/positioning.spec.ts` is camera positioning with nothing simulated
between the camera and the map. It needs the mapping pipeline set up and a
test building built (`../pipeline/README.md`); without that it is skipped.
Frames rendered from a walk through a generated building are shown to the
app's camera while the matching steps and turns are fed to its sensors; the
app sends its stills to the real positioning service, and the test measures
how far the app's idea of where it is strays from the truth. Two shorter
tests check that a view of nothing recognisable places nobody, that a pass
for one map opens no other, and that a map its owner has resized still puts
the player in the right place.

`e2e/system.spec.ts` (only with `E2E_SYSTEM=1`; about ten minutes) is the
whole loop with every real part in it: a scan is uploaded to a game server
of its own, which starts the real mapping pipeline on this machine; the map
appears in the app with its floor plan; a mission is played on it,
positioned by the camera.

The logic tests also check the design system itself: contrast for every
semantic pairing, HUD plates over a white scene, type and touch minimums,
and the brand geometry.

Screenshots of every screen and state land in `e2e/output/`. The "camera"
in those screenshots is a drawn corridor (`e2e/fakeCamera.ts`).

## Things that can only be checked on a real phone

- Which way zombies sit relative to the real world (compass + landscape
  offset). The offset is taken from gravity; if zombies appear exactly behind
  where they should be, the constant to flip is in `src/sensors/index.ts`
  (`offsetFromGravity`).
- Camera field of view (`CAMERA_HFOV_DEG` in `src/game/zombies.ts`, 66°). If
  zombies drift sideways against the room as you turn, adjust it.
- **The blaster over real Bluetooth.** Everything above the radio is tested
  against a simulated blaster that speaks the same packets; the radio
  itself, pairing on iOS and Android, and how quickly a dropped link comes
  back have never been run on hardware.
- **Camera positioning with a real camera.** Tested with rendered pictures
  of a generated building. On a phone, check: that a still once a second
  does not stutter the camera view or make a shutter sound
  (`src/loc/camera.tsx`); that stills come out the right way up in
  landscape; and how often real rooms are recognised.
- **Scanning with a real camera**: that clips record and end cleanly every
  40 seconds, and the upload of real-sized files.
- **Importing a capture on a phone**: choosing a zip from Files, and sending
  one of several hundred megabytes (`src/scan/importCapture.ts` reads the
  file as a blob; if a phone runs short of memory on a very large capture,
  a streaming upload from `expo-file-system` is the replacement).
- **Sign in with Apple**, and the email code, against a real Supabase project.
- Step detection thresholds (`src/game/steps.ts`) with the phone on the gun.
- How noisy GPS is in the building.
- Blur on the HUD's glass panels (iOS and web blur; Android uses the opaque
  fallback), and how the plates read over real rooms in daylight.
- The zombie sprites on a phone. On the web a frame is a box with the sheet
  as its background; on a phone it is an `expo-image` of the whole sheet
  behind a frame-sized window (`Cell` in `src/ui/ZombieSprite.tsx`). The web
  path is the one the tests see. Check that frames do not blink when a
  zombie first appears, starts biting or falls, and how a crowd of twenty
  runs on an older phone.
- Haptic patterns and the loudness of the audio cues against each other.
- The zombie groan: how loud it is at each distance, and whether the pitch
  shift as one closes in reads as intended (the maths is tested; ears are not).
- That "We're here" takes a touch on a real phone, beside or under the
  objective (the layout is tested in a browser, where touches are forgiving).

## Building for a phone

Bluetooth needs a build of the app itself (Expo Go cannot hold the library).
With an Expo account and the EAS CLI (`npm i -g eas-cli`, `eas login`):

```sh
eas build --profile development --platform ios       # or android; a build you can load code into
eas build --profile preview --platform ios           # a standalone build pointed at your server
eas build --profile production --platform all        # for the stores
```

Set the server the standalone builds talk to in `eas.json`
(`EXPO_PUBLIC_SERVER_URL`, for example `wss://your-server/ws`). iOS builds
need an Apple Developer account; the first `eas build` walks through the
signing. Sign in with Apple also needs the capability switched on for the
app's identifier (EAS does this when it manages the signing).

Or build on your own Mac / PC:

```sh
npx expo prebuild
npx expo run:ios      # or run:android
```

Camera, location, motion and Bluetooth permissions are declared in
`app.json`. There is no microphone permission: scans are filmed without sound.
