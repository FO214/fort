# FortIRL server

The server owns the game world. It spawns zombies, walks them toward players,
decides when they bite and whether a shot counts, and sends every phone the
same snapshots. It also keeps accounts' scans and saved maps, and hands scans
to the mapping pipeline. FastAPI + WebSockets; rooms in memory, accounts and
maps in Postgres.

How the pieces talk to each other (gun, app, server, pipeline) is written
down in one place: [`docs/protocols.md`](../docs/protocols.md).

## Run locally

Needs Python 3.10 or newer.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
.venv/bin/python -m pytest      # about 50 s (most of it is the live socket tests)
```

Phones on the same Wi-Fi reach it at `ws://<your-laptop-ip>:8000/ws`.
The blaster does not talk to the server at all: it talks to its player's
phone over Bluetooth (`docs/protocols.md`, section 1).

With nothing set in the environment this is a development server: it signs
people in by name with no password, keeps accounts and maps in memory, and
keeps uploaded files under `var/storage`. See *Settings* below for the real
thing.

The Postgres tests are skipped unless they are given a database:

```sh
createdb fort_test && psql fort_test -f ../supabase/migrations/20261127000001_init.sql
TEST_DATABASE_URL=postgresql://localhost/fort_test .venv/bin/python -m pytest
```

## Layout

```
app/main.py      sockets, room codes, token resume, the 20 Hz tick loop
app/room.py      lobby, players, ammo/reload, shot validation, bites
app/world.py     zombies: spawn, chase, attack, un-stack
app/mission.py   wave pacing and every tuning number (class Tuning)
app/mapdata.py   map files, scanned maps, spawn placement, lat/lon <-> map metres
app/nav.py       walls: line of sight and corridor routes for zombies
app/models.py    wire protocol and gun classes
app/geo.py       geometry helpers
app/config.py    every setting, read once from the environment
app/auth.py      who a token belongs to (Supabase's tokens, or this server's own in development)
app/api.py       the HTTP side: account, scans, saved maps, the pipeline's reports
app/store.py     accounts, scans and maps: Postgres, or memory in development
app/storage.py   uploaded scans and built maps: Supabase Storage, or a local folder
app/pipeline.py  starting the mapping pipeline (Modal, or a local command) and checking its reports
maps/arena.json       built-in open test map
maps/schmeichel.json  the building's ground floor (real outline, interior from a walkthrough video)
tools/build_schmeichel.py  generates that file; edit the numbers there
```

## How it works

- **Map.** A flat plane in metres, x right and y up. `rotation_deg` is the
  compass bearing of +y, so with 0 the map is x east / y north. The arena has
  no fixed real-world origin: the host's GPS fix at `start` becomes (0, 0).
- **Buildings.** A map can carry an outline, walls, a corridor graph and
  fixed spawn points (the file format is described at the top of
  `app/mapdata.py`). Zombies then walk straight when nothing is in the way and
  otherwise follow the corridor graph round the walls; they spawn at the
  map's spawn points, preferring the ones nearest by corridor. A corridor
  edge drawn through a wall is refused when the map loads. The host picks
  the map in the lobby with `set_map`.
- **Tick.** The world steps every 50 ms. Every second tick each phone gets a
  `snap`: mission phase, wave, zombies as `[id, type, x, y, hp, state, target]`
  and one small object per player.
- **Position.** Each phone reports its own `pos {x, y, acc, heading, pitch}` in
  map metres. The server trusts it; this is co-op.
- **Shooting.** The phone decides which zombie is under its crosshair and
  sends `fire {seq, hits, heading}`. The server checks ammo, fire rate and
  reload, then that the claimed zombie exists, is in range, and lies within a
  small angle of where the gun points. One bullet hits one zombie.
- **Zombies** chase the nearest player who is not dead, knocked or not, and
  bite within 1.5 m after a short wind-up.
- **Mission.** `journey` (waves on the way to the helicopter) → `holdout`
  (survive 2 waves there, each must be cleared) → `final` (a last wave that is
  topped up until the squad is out) → `extracted`, or `wiped` when nobody is
  left standing.
- **Arrival.** Any standing player inside the helicopter radius, which grows
  by half that phone's GPS accuracy (up to 10 m). The host can also send
  `arrived` when GPS will not admit it.
- **Knocked and revive.** Health 0 is knocked: no shooting, and each bite
  drains the bleed-out bar (8 bites) until dead. A standing teammate within
  4 m plus both phones' GPS accuracy (slack capped at 25 m) holds `revive` for
  3 s. It does not progress while a zombie is within 4 m of the knocked
  player, and a bite on the reviver cancels it. Revived at 50 %, then 30 %,
  then 20 % health.
- **Extraction.** In the final wave a phone sends `extract {on: true}` while
  the player is holding the extract button. The bar fills only while at least 2 players are holding (1 when
  only one player is not dead). Letting go pauses it. Holders cannot fire.

## Protocol (JSON, `t` is the type)

First message on a socket: `create {name}`, `join {code, name}` or
`resume {code, player_id, token}`. The server answers `welcome` (with the gun
classes and the map), then `lobby` on every roster change.

| phone → server | server → phone |
|---|---|
| `ready` `set_class` `set_map` (host) `set_mode {mode}` (host) `start {lat?, lon?}` | `welcome` (classes, map, maps) `lobby` (map, settings incl. `mode`) `started` (`mode`, `at`) |
| `pos {x, y, acc, heading, pitch}` ~8 Hz | `snap` 10 Hz |
| `fire {seq, hits, heading}` `reload` | `fired` `zhit` `zkill` `reload` `reloaded` |
| `revive {target, on}` | `hurt {dir}` `knocked` `revived` `dead` |
| `extract {on}` `arrived` (host) | `phase` `wave` `extract {progress, holders, need}` |
| `reset` (host) `leave` `ping` | `shot {by, x, y, h, pitch, range, hit}` `ended {outcome, results}` `error` |

`create` and `join` may carry `auth`, the player's sign-in token. A signed-in
host is offered their own scanned maps in `welcome.maps` next to the built-in
ones. Nobody needs an account to play, and a guest can join a mission on
someone else's scanned map.

`shot` goes to everyone for every round that leaves a gun, so each phone can
draw its squadmates' tracers. A shot whose line to the zombie is cut by a
wall is refused (`fired` with reason `blocked`).

## Accounts, scans and saved maps

The HTTP API is listed in `docs/protocols.md`, section 6. In short:

1. The app signs in (Supabase in production) and sends the token as
   `Authorization: Bearer`.
2. `POST /scans` describes a scan and gets back one upload link per file.
   The files go straight to storage, not through this server. A scan is
   either clips filmed in the app, or one `capture.zip` exported from a
   LiDAR scanning app (up to 2 GB).
3. `POST /scans/{id}/done` starts the mapping pipeline.
4. The pipeline reports to `POST /hooks/pipeline`, signed with
   `PIPELINE_HOOK_SECRET`. When it says `playable` the map is saved (after
   the same checks a built-in map gets: no corridor through a wall, every
   spawn point reachable) and appears under `GET /maps/mine`.
5. The owner can rename a map, correct its size (`PATCH /maps/{id}` with
   `scale`) or delete it.

**On a scanned map** nobody's GPS is used. `started` carries `loc`
(`{url, token, scale}`): where each phone sends camera frames to be placed
on the map, a short-lived pass that names that map only, and how much the
map has been resized since its positioning database was built. Zombies
prefer spawn points no player can see. The allowances made for GPS error
shrink to suit a building: the helicopter's radius grows by at most 1 m
(not 10), and the revive range by at most 2 m (not 25); and a phone the
camera has not found yet reports no position at all.

## Settings

Everything is an environment variable, read once at start-up
(`app/config.py`). A server in Supabase mode checks them and refuses to
start if something is missing, naming it.

| Variable | For | Notes |
|---|---|---|
| `SUPABASE_URL` | sign-in, storage | Setting it switches sign-in to Supabase. `https://<project>.supabase.co` |
| `SUPABASE_ANON_KEY` | sign-in | The project's public key. The app is handed it by `GET /auth/config`. |
| `SUPABASE_SERVICE_KEY` | storage | Secret. Setting it switches storage to Supabase. |
| `SUPABASE_BUCKET` | storage | Default `fortirl` (created by the second migration). |
| `SUPABASE_JWT_SECRET` | sign-in | Only for projects still on the legacy shared secret. Newer projects are checked against the project's published keys. |
| `DATABASE_URL` | accounts, maps | The Supabase Postgres connection string (use the pooler's *session* one). |
| `PIPELINE` | mapping | `modal`, `local` or `none` (scans are accepted and wait). |
| `PIPELINE_HOOK_SECRET` | mapping | Long random string, the same one given to the pipeline. |
| `LOCAL_PIPELINE_CMD` | mapping | With `PIPELINE=local`: the command to run; the scan is appended as one JSON argument. |
| `LOC_URL` | positioning | Where the positioning service is. Without it scanned maps load but nobody can be placed on them. |
| `LOC_TOKEN_SECRET` | positioning | Long random string, the same one given to the positioning service. |
| `PUBLIC_URL` | local storage | How phones reach this server, when files are kept locally. |
| `AUTH_MODE`, `STORAGE`, `STORAGE_ROOT`, `DEV_AUTH_SECRET` | development | Force a mode, move the local folder. |

With `PIPELINE=modal` the server also needs Modal's own `MODAL_TOKEN_ID` and
`MODAL_TOKEN_SECRET`, so it can start the job.

## Modes

The host picks one in the lobby with `set_mode`; it is part of `settings` in
every `lobby` message and locks when the run starts.

- **`mission`** (the default): journey to the helicopter, hold it, final wave,
  extract.
- **`endless`**: one phase, `endless`, that never changes. There is no
  helicopter to reach and nothing to extract on (`arrived` and `extract` do
  nothing). Waves spawn around the squad wherever it stands, each bigger than
  the last, and each wave's zombies have `endless_hp_growth` more health than
  the wave before. The run ends only as `wiped`. `started` carries `at`, the
  server time the run began, so a phone can show how long the squad has lasted.

## Tuning

Every pacing and balance number lives in `Tuning` (`app/mission.py`). Override
any of them for one server with a JSON object in the environment:

```sh
LOONIE_TUNING='{"grace_s": 2, "zombie_speed": 1.5}' .venv/bin/uvicorn app.main:app
```

`LOONIE_DEFAULT_MAP=schmeichel` makes new squads start on the building map
instead of the open arena (the host can still switch in the lobby).

## Deploy on AWS free tier

EC2 **t3.micro** is the cheapest thing that runs a persistent WebSocket.

1. Launch Amazon Linux 2023, t3.micro, security group inbound **80, 443**.
2. Paste `deploy/ec2-user-data.sh` into *User data*. It installs Docker,
   clones the repo, and brings up the server behind Caddy with a real TLS
   cert on `<ip-with-dashes>.sslip.io`.
3. Put the production settings in `deploy/.env` on the box (start from
   `deploy/env.example`; the file is never committed) and run
   `docker-compose up -d` again. Without them it runs as a development
   server, which is fine for a game on built-in maps and nothing else.
4. Point the app at `wss://<ip-with-dashes>.sslip.io/ws`.

For play inside one building, a laptop on the same Wi-Fi is simpler and has
less lag than a cloud box.
