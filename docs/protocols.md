# FortIRL v2: the contracts between the parts

Four things have to agree with each other: the gun, the app, the game server
and the mapping pipeline. This file is where they agree. If code and this file
differ, one of them is wrong; fix it rather than work round it.

```
gun  --Bluetooth-->  app  --WebSocket-->  game server
                      |                        |
                      |-- scan upload -------> storage --> mapping pipeline (Modal)
                      |-- camera frame ------> localisation service  --> pose
```

Conventions used everywhere:

- A map is a flat plane in metres, x right and y up, seen from above.
- Headings are compass-style: 0 points along +y, angles grow clockwise, degrees.
- Heights are metres above the floor.
- Times on the wire are milliseconds unless a field name says otherwise.

## 1. Gun to app: Bluetooth Low Energy

The gun is a peripheral. It is powered from the phone's USB-C port and talks
only over Bluetooth. It has two magnetic (Hall) switches, both active low:
the trigger, and the magazine being slapped up (reload).

Pins on the ESP32-S3 Super Mini: trigger GPIO 4, reload GPIO 5, and two
optional feedback outputs, an LED on GPIO 6 and a rumble motor (through a
transistor) on GPIO 7. All can be overridden in `firmware/gun/include/config.h`.

Advertising: name `FortIRL-XXXX`, where XXXX is the last two bytes of the
board's address in upper-case hex. The advertisement carries the gun service
UUID so the app can filter for it.

| What | UUID |
|---|---|
| Gun service | `7e1a0001-5c0f-4b6e-9a3d-f0271b1c0de0` |
| Events characteristic (notify, read) | `7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0` |
| Command characteristic (write, write without response) | `7e1a0003-5c0f-4b6e-9a3d-f0271b1c0de0` |

The standard Device Information service (0x180A) carries the model number
(0x2A24, `FortIRL blaster`) and firmware revision (0x2A26, for example `2.0.0`).

### Event packet (8 bytes, little-endian)

| Byte | Meaning |
|---|---|
| 0 | Protocol version, 1 |
| 1 | State now. bit 0: trigger pulled. bit 1: magazine up. |
| 2 | Which of those bits changed to cause this packet. 0 for a plain state report. |
| 3 | Sequence number, counts up by one per packet, wraps at 256 |
| 4 to 7 | Milliseconds since the gun booted, at the moment of the change (uint32) |

Rules for the gun:

- A change is sent the instant the input first moves. The input is then
  ignored for the debounce time (25 ms by default), which is what swallows
  the bounce. Waiting first would put that wait between the trigger and the shot.
- After the debounce time the gun compares the input with the state it
  reported. If they differ (the change did not stick) it sends another packet.
- When a phone subscribes, the gun sends one state report (changed = 0).
- Reading the characteristic returns the latest packet.

Rules for the app:

- Trigger: bit 0 rising is "trigger down", falling is "trigger up".
- Reload: bit 1 rising is one reload. Its fall is ignored.
- A jump in the sequence number means packets were missed. Take the state
  byte as the truth and act on the difference from the last known state.

### Command packet (2 bytes)

| Byte 0 | Byte 1 | Meaning |
|---|---|---|
| 0x01 | duration in units of 10 ms | Pulse both feedback outputs |
| 0x02 | milliseconds, 5 to 100 | Set the debounce time until power-off |
| 0x03 | ignored | Identify: blink the LED output for two seconds |

Unknown commands are ignored.

### Pairing

There is no server in this. The app scans for the gun service, connects to
the guns it finds (the four strongest), and binds to the first one that
reports a trigger pull inside ten seconds. It remembers that gun's id and
reconnects to it by itself afterwards.

## 2. A scan: what the app uploads

A scan is one walk through a building, recorded as short clips so each file
stays small and an upload can resume.

```
scans/{user_id}/{scan_id}/
  scan.json
  clip-000.mp4      H.264 or HEVC, landscape, at most 45 s
  clip-000.json     motion log for that clip
  clip-001.mp4
  ...
```

`scan.json`:

```json
{
  "version": 1,
  "name": "Home, ground floor",
  "device": { "model": "iPhone 15", "os": "iOS 19.1", "lidar": false },
  "phone_height_m": 1.35,
  "created_at": "2026-11-27T10:00:00Z",
  "clips": [ { "file": "clip-000.mp4", "log": "clip-000.json", "duration_s": 41.2 } ]
}
```

`phone_height_m` is how high the phone was held above the floor. It is what
gives a plain video its real-world scale, so the app asks for it (or works it
out from the player's height).

`clip-NNN.json`:

```json
{
  "fov_h_deg": 68.0,
  "samples": [ { "t": 0.00, "g": [0.02, 0.98, 0.17], "steps": 0 } ]
}
```

- `t` is seconds from the start of the clip, about ten samples a second.
- `steps` is the running step count.
- `g` (optional) is the direction of gravity as a unit vector in the camera's
  own frame: x to the right of the picture, y down the picture, z into the
  scene. A phone held level in landscape reads close to `[0, 1, 0]`.
- `fov_h_deg` (optional) is the camera's horizontal field of view.

`g` and `fov_h_deg` are left out when the phone cannot vouch for them, and
today's app leaves both out on real phones: how a phone's motion axes map
onto its camera picture differs between models and has not been checked on
hardware, and phones do not report a field of view for video. The pipeline
does without (it finds "up" from the plane the camera moved in and works
the field of view out from the pictures). The test scans carry both.

For tests, a scan may instead carry `frames/000000.jpg ...` plus
`frames.json` (`{ "fps": 3, "fov_h_deg": 68, "frames": [ { "file", "t", "g", "steps" } ] }`).
A frame may also carry `"pos": [x, y, z]`, the camera's position in metres
in the capturing device's own tracking frame; `frames.json` may then carry
`"up"` (a unit vector, default `[0, 1, 0]`) and `"source"`. That is the
form an imported capture is turned into.

### An imported capture

The third form is a capture made with a LiDAR scanning app and exported from
it, uploaded as it is:

```
scans/{user_id}/{scan_id}/
  scan.json         "kind": "import", "capture": { "file": "capture.zip", "bytes": 482113024 }, "clips": []
  capture.zip       at most 2 GB
```

`capture.file` must be a plain file name in the scan folder (default
`capture.zip`); `phone_height_m` may be left out. The pipeline unpacks the
archive, reading only its `.jpg` and `.json` entries, works out which app
it came from, and turns it into frames with positions. An archive over
2 GB, or one holding absolute paths, `..` or symbolic links, is refused.

- Polycam's "raw data" export: `keyframes/images/*.jpg` with
  `keyframes/cameras/*.json` (the `corrected_` folders when present).
- 3D Scanner App's "all data" export: `frame_NNNNN.jpg` with
  `frame_NNNNN.json`.
- Anything else is refused with a message naming those two.

What an import adds is where the camera was for each picture, in real
metres, in a frame that knows which way is up. In `frames.json` that is
`"pos": [x, y, z]` on each frame and `"up": [0, 1, 0]` at the top. The
pipeline still reconstructs the building from the pictures, then fits its
reconstruction onto those positions, which gives the map its true size and
level (`stats.scale_source` is then `device_tracking`) with no guess from
how high the phone was held. If the positions do not fit, it falls back to
the guess and says so.

No real export from either app has been through this code: the formats are
implemented from their public descriptions and tested with captures written
by the tests themselves.

## 3. A map: what the pipeline produces

`map.json` is the game server's existing map format (`backend/app/mapdata.py`)
with a few keys added. Everything the server already understands keeps its
meaning.

```json
{
  "id": "m_8f3a2c",
  "name": "Home, ground floor",
  "kind": "scan",
  "version": 2,
  "origin": null,
  "rotation_deg": 0,
  "start": [1.2, 0.4],
  "helicopter": { "x": 14.0, "y": 6.5, "radius_m": 2.5, "qr": "LOONIE:HELI" },
  "outline": [[0, 0], [18, 0], [18, 9], [0, 9]],
  "walls": [[0, 0, 18, 0], [6, 0, 6, 3.1]],
  "doors": [[6, 3.1, 6, 4.0]],
  "labels": [],
  "graph": { "nodes": { "n0": [1.2, 0.4] }, "edges": [["n0", "n1"]] },
  "spawn": { "mode": "points", "min_m": 6, "max_m": 14, "hidden": true },
  "spawn_points": [[9.5, 2.0]],
  "loc": { "db": "loc.npz", "scale": 1.0, "cam_height_m": 1.35 },
  "stats": { "area_m2": 120.5, "path_m": 96.0, "frames": 210, "points": 48211,
             "scale_source": "phone_height", "scale_confidence": 0.8 }
}
```

Rules the pipeline must meet, because the server refuses a map that breaks them:

- `walls` are straight segments `[x1, y1, x2, y2]`. Zombies, shots and sight
  lines cannot cross one.
- Every `graph` edge is a straight walkable line: it crosses no wall.
- The graph is connected, and has at most 160 nodes.
- `start`, the helicopter and every spawn point are in walkable space, and
  from each of them at least one graph node can be reached in a straight line.
- `origin` is null: a scanned map is not pinned to latitude and longitude.
  Positions come from the camera, not from GPS.
- `spawn.hidden` true asks the server to prefer spawn points no player can see.
- `doors` are openings, for drawing. They are not walls.
- `stats.scale_source` says where the map's real-world size came from:
  `device_tracking` (an imported capture's own camera positions),
  `phone_height` (how high the phone was held), `steps` or `lowest_points`
  (fallbacks), or `measured by the player` once the owner has corrected it.
  With `device_tracking`, `loc.cam_height_m` is the camera height that was
  measured, not one that was asked for.

Other files next to it:

- `loc.npz`: the positioning database (section 4).
- `preview.png`: the floor plan as a picture.
- `splat.ply` (later, optional): the Gaussian splat, for the map preview only.
  The game never waits for it.

## 4. Camera frame to position: the localisation service

One frame in, one pose out. The app calls it about once a second during a
match on a scanned map and feeds the answers to the same tracker that used to
take GPS fixes.

`POST /localize`, JSON:

```json
{
  "map_id": "m_8f3a2c",
  "image_b64": "<JPEG, longest side 640 px>",
  "fov_h_deg": 68.0,
  "g": [0.02, 0.98, 0.17],
  "prior": { "x": 3.1, "y": 2.0, "radius_m": 8.0 },
  "t_capture_ms": 1732701234567
}
```

Only `map_id` and `image_b64` are required. `g` is gravity in the camera frame
as in section 2. `prior` is where the app already thinks it is; the service
may use it to narrow the search and must not trust it blindly.

`fov_h_deg`, if sent, is used as given. If it is not, the service assumes the
picture is framed like the scan was and tries wider and narrower as well:
the right one makes the most matches agree. Its answer says which field of
view it used, and `fov_sure` says whether the picture could tell (facing one
flat wall, a longer lens and standing further back look alike, and the
scan's framing is then kept). The app collects the sure figures and, once it
has a handful, sends their middle value back as `fov_h_deg`.

Answer when it worked:

```json
{
  "ok": true,
  "x": 3.42, "y": 2.11, "z": 1.33,
  "heading_deg": 87.5, "pitch_deg": -4.0,
  "inliers": 96, "sigma_m": 0.15, "fov_h_deg": 68.0, "fov_sure": true,
  "t_capture_ms": 1732701234567, "took_ms": 180
}
```

`heading_deg` is the map heading the camera faces. `z` is the camera's height
above the floor. `sigma_m` is the service's own estimate of its error.
`fov_h_deg` is the field of view the answer was worked out with.

**Whose metres.** The service answers in the metres of the `map.json` the
pipeline wrote, and never hears about later changes. If the owner has
resized the map since (`PATCH /maps/{id}` with `scale`), the game server
tells each phone by how much (`loc.scale` in `started`, below), and the
phone converts: answers are multiplied by it, and the `prior` it sends is
divided by it.

Answer when it did not: `{ "ok": false, "reason": "few_matches" }`. Reasons:
`no_map`, `bad_image`, `few_matches`, `implausible` (the pose failed a sanity
check: under the floor, upside down against `g`, and so on).

Also: `GET /health` and `POST /warm { "map_id": ... }` to load a map ahead of a match.

**Who may ask.** When a mission starts on a scanned map, the game server
sends every phone `loc: { url, token, scale }` in `started`. `token` is a
pass for that one map: a JWT signed with a secret the game server and the
service share (`LOC_TOKEN_SECRET` on both; HS256; claims `map` and `exp`,
four hours). The phone sends it as `Authorization: Bearer <token>` with
`/localize` and `/warm`, and the service refuses a question about any other
map, or with an expired or missing pass. A service run without the secret,
as on a development machine, answers anyone who can reach it; `token` is
then an empty string.

## 5. App and game server: what changes on the WebSocket

Positions were already map metres, so most messages are unchanged.

Removed: `pair_gun`, the `/device` socket, `gun` relay messages, UDP discovery.

Added, server to clients:

- `{"t": "shot", "by": player_id, "x", "y", "h", "pitch", "range", "hit": zombie_id | null}`
  to everyone in the room for every shot that goes off, so phones can draw
  tracers. `x`, `y` is where the shooter stood, `h` the map heading of the gun,
  `pitch` its elevation, and `range` how far the bullet flew in metres: to the
  zombie it hit, or the weapon's reach, or the first wall in the way. The
  shooter's own phone draws its tracer at once and ignores its own `shot`.

- `started` gains `loc: { "url", "token", "scale" }` on a scanned map: where
  the positioning service is, this mission's pass for it, and how much the
  map has been resized since it was built (section 4). Absent on a GPS map,
  and when the server has no positioning service configured.

`fire` itself is unchanged: the server already knows where each player stands
and which way they face from `pos`.

Changed:

- On a map with walls the server drops a claimed hit when a wall stands
  between the shooter and the zombie (`fired` reason `blocked`).
- `start` takes no latitude and longitude on a scanned map.
- `set_map` accepts the id of one of the host's own saved maps.

## 6. Accounts and saved maps: the HTTP API

Every call carries `Authorization: Bearer <access token>`. In production the
token is a Supabase session token. In development the server issues its own.

| Call | What it does |
|---|---|
| `POST /auth/dev` `{ "name" }` | Development only: returns a token |
| `GET /me` | The signed-in user |
| `GET /maps/mine` | The user's saved maps, and their scans still being processed |
| `GET /maps/{id}` | One map in full: its `map.json`, and links to its preview picture and 3D model |
| `GET /auth/config` | How this server signs people in (`dev` or `supabase`, with the Supabase project's public details); needs no token |
| `POST /scans` `{ "name", "phone_height_m", "device", "clips": [{ "duration_s" }] }` | Starts a filmed scan: returns its id and one upload URL per file |
| `POST /scans` `{ "name", "device", "capture": { "bytes" } }` | Starts an imported scan: returns its id and the upload URL for `capture.zip` |
| `POST /scans/{id}/done` | All files are up: start the pipeline |
| `GET /scans/{id}` | Status: `uploading`, `queued`, `processing` (with a stage and a fraction), `playable`, `complete`, `failed` |
| `PATCH /maps/{id}` `{ "name"?, "scale"?, "start"?, "helicopter"? }` | Rename, rescale, move the start or the extraction point |
| `DELETE /maps/{id}` | Delete the map and its files |
| `POST /hooks/pipeline` | The pipeline reports progress and results (signed with a shared secret) |
