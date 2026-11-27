# Setting FortIRL up for real

What you do, in order, to go from this repository to squads playing on
scanned maps with Bluetooth blasters. Each part says what it needs from the
parts before it.

Everything in the repository was built and tested without any of the
accounts below, so each part ends with **Check**: the first real run of
that piece, and what to look for. The list of what has never been run on
real hardware or a real account is at the bottom.

```
 blaster ──Bluetooth──▶ phone app ──WebSocket──▶ game server ──▶ Postgres (Supabase)
                           │  ▲                     │  ▲
                 scan clips│  │map, positions       │  │signed progress reports
                           ▼  │                     ▼  │
                    Supabase Storage ◀──────▶ Modal: mapping pipeline
                                              Modal: positioning service ◀── camera stills from phones
```

## 0. Get the code where you want it

Nothing has been pushed. The work is the local branch `fortirl-v2`, handed
over as a bundle file. To put it in a new repository:

```sh
git clone https://github.com/YOU/NEW-REPO && cd NEW-REPO        # an empty repo is fine
git fetch /path/to/fortirl-v2.bundle fortirl-v2:fortirl-v2
git checkout fortirl-v2
git push -u origin fortirl-v2            # or merge into main first
```

Then fix the one place the old repository's address is written down:
`backend/deploy/ec2-user-data.sh` (the `git clone` line).

## 1. Supabase: accounts, database, file storage

1. Create a project at supabase.com. Note its **project URL**.
2. **Database tables.** SQL Editor → run the two files in
   `supabase/migrations/` in order (`…000001_init.sql`, then
   `…000002_supabase_security.sql`). Or with the Supabase CLI:
   `supabase link --project-ref YOUR-REF && supabase db push`.
   The second file also creates the private storage bucket `fortirl`.
   (Both files were checked on a plain Postgres with stand-ins for
   Supabase's own schemas: `supabase/tests/security_check.sql`.)
3. **Sign-in by emailed code.** Authentication → Providers → Email: on.
   Authentication → Email Templates: put the code in both the *Magic Link*
   and the *Confirm signup* emails, for example
   `Your FortIRL code is {{ .Token }}`. (By default Supabase emails a link,
   and the app asks for a code; a first-time sign-in can use either
   template, depending on the project's settings.) The built-in mail
   sender is limited to a few emails an hour; add your own SMTP under
   Authentication → Settings before letting many people in.
4. **Sign in with Apple** (iPhone). Authentication → Providers → Apple: on,
   and add the app's bundle identifier (`app.loonie.mobile` unless you
   change it in `mobile/app.json`) under *Client IDs*. Nothing else is
   needed for sign-in from inside the app.
5. **File size.** Storage → Settings → *Upload file size limit*. A filmed
   scan's clips are about 25 MB each, under the free plan's 50 MB. An
   imported LiDAR capture is one zip of every picture, often several hundred
   megabytes: to allow those, raise the limit (a paid plan is needed above
   50 MB), up to the 2 GB the server accepts.
6. Collect, from Project Settings:
   - API → **Project URL**, the **anon / publishable key**, the
     **service_role / secret key** (keep this one out of the app and out of git);
   - Database → **Connection string**, the *Session pooler* one.

**Check:** after part 3, `GET https://YOUR-SERVER/auth/config` shows
`"mode": "supabase"`. In the app, My maps → sign in with your email → a
code arrives → you are signed in, and a row appears in the `profiles` table.

## 2. Modal: the mapping pipeline and the positioning service

Needs: part 1's URL and service key, and the address your game server will
have (part 3); you can deploy now and update `SERVER_URL` later.

```sh
pip install modal
modal setup                                   # log in once
openssl rand -hex 32                          # make two of these: a hook secret and a positioning secret
modal secret create fortirl \
    SUPABASE_URL=https://YOUR-PROJECT.supabase.co \
    SUPABASE_SERVICE_KEY=the-service-role-key \
    SUPABASE_BUCKET=fortirl \
    PIPELINE_HOOK_SECRET=the-hook-secret \
    LOC_TOKEN_SECRET=the-positioning-secret \
    SERVER_URL=https://your-game-server
modal deploy pipeline/modal_app.py            # from the repository root
```

Modal prints a web address for the `localize` function. That is the
positioning service; the game server needs it as `LOC_URL`.

For the game server to start jobs, make a token for it: Modal dashboard →
Settings → API Tokens → new token. Its two halves are `MODAL_TOKEN_ID` and
`MODAL_TOKEN_SECRET` in part 3.

**Check:** `curl https://…localize….modal.run/health` answers
`{"ok": true, …}`. The first scan (part 6) shows up under the app
`fortirl-maps` in the Modal dashboard as a running `process_scan`; its log
prints each stage and how long it took. The Gaussian splat job
(`train_splat`, on a GPU) starts after it. It has never been run: if it
fails, the map is still playable and says "no 3D model", and the job's log
says why.

Costs to expect: the mapping job is CPU only, a few minutes per scan. The
splat is a T4 GPU for up to some tens of minutes per scan. The positioning
service keeps one small container warm for ten minutes after the last
question.

## 3. The game server

Needs: parts 1 and 2. Any machine that runs Docker and can be reached over
HTTPS; `backend/README.md` has the EC2 recipe.

1. Bring it up as that README says (`backend/deploy/`).
2. Copy `backend/deploy/env.example` to `backend/deploy/.env` on the
   machine and fill in every line: the Supabase values, the same
   `PIPELINE_HOOK_SECRET` and `LOC_TOKEN_SECRET` you gave Modal,
   `LOC_URL` (the address Modal printed), the Modal token.
3. `docker-compose up -d` again.

The server checks its settings at start-up. If something is missing it
stops and its log names what (`docker-compose logs loonie`).

**Check:** `https://your-server/health` answers. `…/auth/config` says
`supabase`. Then set `SERVER_URL` in the Modal secret to this address if you
had not yet (`modal secret create fortirl … --force`, then deploy again).

## 4. The app on phones

Needs: part 3's address. An Expo account; for iPhones, an Apple Developer
account.

1. In `mobile/eas.json`, replace `wss://YOUR-SERVER/ws` (twice) with your
   server, for example `wss://your-server/ws`.
2. ```sh
   cd mobile && npm install
   npm i -g eas-cli && eas login
   eas build --profile preview --platform ios        # and/or android
   ```
   Install the build on each phone from the link EAS gives.

Expo Go is still fine for everything except the blaster: it cannot contain
the Bluetooth library (`mobile/README.md`, *Run it on phones*).

**Check:** the app opens, creates a mission, and two phones can join each
other on the built-in arena map.

## 5. The blasters

Per blaster: the printed parts and the bill of materials in
`hardware/blaster/README.md`, and the firmware in `firmware/gun/`
(`firmware/gun/README.md` has the build and flash steps with PlatformIO).

**Check, on the bench before closing the shell:** with the board on USB,
the serial monitor prints a line when a magnet passes each sensor. In the
app (a build, not Expo Go): Pair blaster → pull the trigger within ten
seconds → the control shows the blaster's name. Trigger fires, the magazine
button reloads, the LED and the motor answer each shot.

## 6. The first scanned map

1. In the app: My maps → sign in → Scan a new map. Follow the briefing:
   lights on, doors open, phone sideways at chest height, walk slowly, end
   where you started. Two minutes covers a flat.
2. The upload runs, then the map shows as being built, with the stage it is
   on. A few minutes later it is a map with a floor plan.
3. Look at the plan. If a doorway you measure is not the width the map
   says, type both numbers under *Is the size right?*.
4. Create a mission, pick the map in the lobby, start. Each phone says
   "Finding you" until its camera recognises where it is.

**Or import a LiDAR capture.** On a LiDAR iPhone, scan the place with
Polycam or 3D Scanner App, export it as a zip with its pictures and camera
positions (Polycam: *Raw data*; 3D Scanner App: *All data*), then in
FortIRL: Scan a new map → Import a capture. Such a map has its true size
from the start. This path has only ever been fed captures written by its
own tests, never a real export, so treat the first one as an experiment
and keep the zip.

**Check, and what to do when it is off:**

- *The map fails to build, saying the scan came apart or asking for a
  slower scan.* Scan again more slowly, pointing at furniture and doorways
  rather than blank walls, and overlap the start at the end.
- *The plan is mirrored, or doors are missing.* Not seen in testing, which
  was on rendered buildings only. Keep the scan (it stays in the `fortirl`
  bucket under `scans/…`) for whoever looks into it.
- *"Finding you" never clears.* See the positioning notes in
  `mobile/README.md` (*Things that can only be checked on a real phone*).
  `GET LOC_URL/health` should list the map after the first question.

## What has never been run for real

Tested here means: automated tests against the real code, with a stand-in
only for the thing named.

| Piece | Tested here with | Never run with |
|---|---|---|
| Blaster firmware | its logic on a PC; compiled for the board | a board, switches, a phone's Bluetooth |
| App ↔ blaster | a simulated blaster speaking the real packets | a real Bluetooth radio |
| Sign-in | the server checking real signed tokens | a Supabase project, Apple, real email |
| Storage | a local folder | a Supabase bucket (the adapters are thin, and untested) |
| Mapping pipeline | rendered scans of two generated buildings | video from a phone |
| LiDAR import | captures the tests write in the two apps' formats | a real export from Polycam or 3D Scanner App |
| Positioning | rendered pictures, through the app's camera path | a phone camera in a real room |
| Modal | the code it calls | Modal itself: image build, volume, secret, endpoints |
| Gaussian splat | its inputs and file writer | a GPU: the training loop has never executed |
| Phone build | generating the iOS and Android projects | compiling them, or a phone |

So expect the first real run of each to need attention. The places most
likely to need a change are named in `mobile/README.md` and
`pipeline/README.md` under "not verified".
