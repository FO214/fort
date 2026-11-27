# FortIRL mapping pipeline

A player walks through a building filming with their phone. This pipeline
turns that scan into:

* `map.json`: a floor plan the game server loads (walls, doors, a route graph
  for zombies, spawn points, a start and an extraction point);
* `loc.npz`: a positioning database, so that later one camera frame is enough
  for a phone to find where it is on that map, with no GPS;
* `preview.png`: the floor plan as a picture.

It also contains the localisation service the app calls during a match
(`POST /localize`), and a thin wrapper to run all of it on Modal.

The contracts it implements are in `docs/protocols.md`, sections 2 (scan),
3 (map) and 4 (localisation service).

**Read this first:** everything measured below was measured on synthetic,
rendered scans, on a 4-core CPU. No real phone video has been through this
code. See "What has not been verified".

## How it works

| Stage | File | What it does |
|---|---|---|
| scan | `fortmap/scan.py`, `fortmap/importers.py` | Reads the upload (mp4 clips with motion logs, a folder of frames, or a `capture.zip` from a LiDAR scanning app) and picks about 3 sharp frames a second, at most 340, long side 960 px. |
| features | `fortmap/features.py` | SIFT keypoints (OpenCV), stored as RootSIFT bytes. One seam (`FeatureBackend`) for a different extractor later. |
| matching | `fortmap/pairs.py` | Matches each frame with the 10 after it, plus loop closures: the most similar-looking frames from elsewhere in the walk (VLAD vectors learnt from the scan itself; no downloaded vocabulary). |
| sfm | `fortmap/sfm.py` | COLMAP incremental mapping through pycolmap: camera path and a cloud of 3D points. Frames tied in by too few matches are left out; a frame or two placed wildly are dropped; a model whose camera path jumps about over many frames (a reconstruction that came apart) is refused. |
| level | `fortmap/level.py` | Finds up (gravity log or camera axes, refined by the plane the cameras lie in), the floor (where the points stop), and the scale (phone height over camera height; step count as a cross-check). When the scan carries the camera positions a device tracked, scale and up come from fitting the model to those instead. Turns the model so walls run along the axes. Never mirrors. |
| floorplan | `fortmap/floorplan.py` | Casts every camera-to-point sight line across a 10 cm grid: cells crossed are free, cells where points land are solid. Walkable space is the free piece containing the camera path. Its edge, simplified, is the walls. Gaps in walls under 1.3 m are doors. |
| graph | `fortmap/navgraph.py` | Route nodes on the skeleton of the walkable space and a good step to either side of every door (never in a doorway: see the file for why the server's steering needs that); edges where the game server's own `Nav.clear` says so; spawn points; helicopter at the far end. Then test walkers are run and nodes added wherever one fails. |
| locdb | `fortmap/locdb.py` | Keeps the well-observed 3D points with one averaged descriptor each. |
| validate | `fortmap/validate.py` | Loads the map with the server's `MapData.from_dict`, checks every rule in protocols section 3, and runs test walkers steered by the server's `Nav.waypoint`. A map that fails is not written. |
| preview | `fortmap/preview.py` | Draws `preview.png`. |

Afterwards:

* `fortmap/localize.py` finds one frame's pose: SIFT, match against the
  landmarks, PnP with RANSAC, refine, sanity checks.
* `fortmap/serve.py` is the HTTP service around it.
* `fortmap/job.py` does one scan against storage (download, build, upload,
  report to the game server); `fortmap/storage.py` is the storage seam.
* `fortmap/splat.py` is the optional Gaussian splat (GPU; not run, see below).
* `modal_app.py` wires `job.py` and `serve.py` into Modal.

The game server's map and route code (`backend/app/mapdata.py`,
`backend/app/nav.py`) is imported, not copied: the pipeline puts `backend/`
on the path (`fortmap/server_rules.py`). Set `FORT_BACKEND_DIR` if the
backend is elsewhere.

## Run it locally

Needs Python 3.13 and `ffmpeg` (only for mp4 scans).

```bash
cd pipeline
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Build a map from a scan folder (either layout from protocols section 2)
.venv/bin/python -m fortmap.run --scan data/house/scan --out data/house/out --map-id house

# Start the localisation service on a folder of maps: DIR/{map_id}/map.json + loc.npz
.venv/bin/python -m fortmap.serve --maps data/maps --port 8100
```

To have the game server build maps on this machine (development, and the
app's whole-system test), start the server with

```bash
PIPELINE=local LOCAL_PIPELINE_CMD="$PWD/.venv/bin/python $PWD/worker.py" \
LOC_URL=http://<this-machine>:8100 ../backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000   # run from ../backend
# and the localisation service where it can see the server's storage folder:
.venv/bin/python -m fortmap.serve --maps data/served --storage-root ../backend/var/storage --port 8100
```

When a scan finishes uploading the server runs `worker.py` with the scan as
its argument. The worker reads the scan from the server's storage folder,
builds the map, writes the results back there and reports progress to the
server. The service finds the new map in the same folder the first time a
phone asks about it. With no GPU the worker reports that there is no 3D
model; the map is playable all the same.

`fortmap.run` prints the time each stage took and writes `map.json`,
`loc.npz`, `preview.png` and `report.json` to the output folder. Add
`--reuse` to skip the slow stages when the work folder already holds a
reconstruction of the same frames.

Ask the service where a frame was taken:

```bash
python3 - <<'EOF'
import base64, json, urllib.request
body = {"map_id": "house", "fov_h_deg": 68,
        "image_b64": base64.b64encode(open("data/house/queries/000.jpg", "rb").read()).decode()}
req = urllib.request.Request("http://localhost:8100/localize", json.dumps(body).encode(), {"Content-Type": "application/json"})
print(urllib.request.urlopen(req).read().decode())
EOF
```

## Importing a LiDAR capture

A scan folder may hold a single `capture.zip` (beside `scan.json`) instead
of clips or frames: the raw export of an app that scans rooms with an
iPhone's LiDAR. Two exports are understood:

* **Polycam**, "raw data" export: `keyframes/images/*.jpg` with
  `keyframes/cameras/*.json` (the `corrected_` versions are used when
  present).
* **3D Scanner App**, "all data" export: `frame_NNNNN.jpg` with
  `frame_NNNNN.json`.

Anything else is refused with a message naming those two.

What it buys: these apps track the phone while it scans, so the export says
where the camera was for every picture, in real metres, in a frame that
knows which way is up. The pipeline takes only those positions (it still
works out the camera directions itself), fits its reconstruction to them,
and gets the map's **true scale and level** from the fit: `scale_source`
becomes `"device_tracking"`, and the phone height in `scan.json` is not
used. The depth maps and meshes in the export are ignored; walls still
come from the pictures.

The fit is checked before it is believed. Positions that are missing on
too many frames, that cover less than two metres, that fit the camera path
poorly (median more than 0.15 m off, after setting aside frames that
disagree), or whose "up" is more than 20 degrees from the plane the camera
moved in, are not used: the map is then built the ordinary way, and
`report.json` says why under `device_tracking`.

The same works without a zip: in the frames layout each frame may carry
`"pos": [x, y, z]` (metres, in the capturing device's own tracking frame),
with `"up"` (default `[0, 1, 0]`) and `"source"` at the top of
`frames.json`.

The zip is treated as hostile: entries with absolute paths, `..` or
symbolic links make the whole capture refused, only pictures and JSON
files are unpacked, and their number and size are capped.

**Unverified:** both layouts were written from public descriptions of the
apps' exports. No real export from either app has been through this code.
The tests build look-alike zips from the synthetic house and its true
camera poses. Things that may differ in a real export: file and key names,
timestamp units, whether the pictures match the listed intrinsics, and how
well the tracking holds over a long capture.

## Synthetic scans and tests

There is no real scan in the repository, so the pipeline is tested on
rendered ones. `synth/` is a Node script that builds two procedural
buildings with three.js in headless Chromium and writes, for each, a scan
and the ground truth:

* `house`: about 12 x 9 m, five rooms off a hallway.
* `office`: about 18 x 10 m, six rooms on a ring corridor (two long offices
  above, two below, two in the core), so the walk comes back to where it
  started.

```bash
# Everything, into pipeline/data/ (git-ignored). About three minutes.
# Needs Node with Playwright and three.js; by default three.js is taken from
# ../mobile/node_modules, or set THREE_NODE_MODULES=/path/to/node_modules.
./synth/make_data.sh
```

Per building it writes `scan/` (frames layout: 300 to 330 frames at 3 a
second, 960 x 540, 68 degree field of view, with gravity and step counts),
`truth.json` (every camera pose, the walls, doors, outline and furniture),
`queries/` (80 held-out frames at other positions, heights and headings),
and `walk/` (a second continuous walk with poses ten times a second, for an
app end-to-end test). The house also gets `scan_clips/`: the same walk as
mp4 clips with motion logs, the format a phone uploads. The pose convention
is written at the top of `synth/generate.cjs` and inside `truth.json`.

```bash
.venv/bin/python -m pytest              # builds the maps on first run, then asserts on measured accuracy
.venv/bin/python -m tools.evaluate      # prints the results table below, writes data/results.json, fills data/maps/
.venv/bin/python -m tools.compare       # draws data/<building>/out/compare.png: the map over the true walls
```

For the app's end-to-end tests (`../mobile/e2e/positioning.spec.ts` and
`system.spec.ts`):

```bash
node synth/dense_walk.cjs                    # the house's second walk as a film: a frame every 0.2 s
.venv/bin/python -m tools.app_fixture        # the map, and that walk in the map's coordinates, into ../mobile/e2e/output/positioning
.venv/bin/python -m tools.plot_walk          # afterwards: draws the walk the app believed over the true one
```

The first test run builds three maps with the real pipeline (about four
minutes each on four cores). The reconstruction is cached under
`data/<building>/out*/work`, so later runs take about a minute.

## Measured results

@@RESULTS@@

## What has not been verified

* **Real phone video.** Everything above is rendered: sharp, evenly lit, no
  motion blur, no rolling shutter, no lens distortion, no auto-exposure, and
  every surface is covered in texture. Real rooms have blank walls, glass
  and repeated furniture. Expect fewer frames placed, sparser walls, and
  localisation errors of decimetres rather than millimetres. The thresholds
  (`MIN_POINTS_HIT`, `MIN_INLIERS`, the sigma scaling) are tuned on
  synthetic data only.
* **Modal.** `modal_app.py` imports cleanly with `modal` installed and
  registers its three functions, but has never been deployed or run: there
  was no Modal account. The image build, the volume, the secret and the web
  endpoint are untested.
* **The Gaussian splat.** `fortmap/splat.py`'s training loop has never been
  executed: it needs a CUDA GPU, `torch` and `gsplat`. Tested: the cameras
  and starting points it is given (they reproject onto the observed
  keypoints to within a pixel), the `.ply` writer, and that it refuses
  cleanly without a GPU.
* **Supabase storage.** `SupabaseStorage` uses the official `supabase`
  package and has been run only against a stand-in client in the tests.
  `LocalStorage` is tested for real.
* **Real LiDAR captures.** Importing a Polycam or 3D Scanner App export is
  written from public descriptions and tested on look-alikes only (see
  "Importing a LiDAR capture"). The LiDAR depth itself is not used.
* **More than one floor, ramps and stairs.** The level stage assumes one
  flat floor.
* **The hook receiver** is exercised here against a pretend server. The real
  game server's handler has its own tests, and the two meet in the app's
  whole-system test (`mobile/e2e/system.spec.ts`), which uploads a scan to a
  real server that runs `worker.py`.

## Known limits and choices worth knowing

* **Frames placed on too little evidence are left out, and that costs
  coverage.** Structure from motion sometimes places a frame, or a few in a
  row, on a handful of matches: the camera swung past a blank surface, or
  turned on the spot in a room it had only just entered. Three safeguards
  run after the reconstruction (`sfm.py`): frames far from where their
  neighbours in time say they should be are dropped; so are frames that see
  fewer than 30 of the model's points; and where two frames in a row share
  (almost) no points, the model is not tied together across that place, so
  seven frames either side (a little over two seconds) are dropped. That
  last rule exists because of a measured case: after such a cut in the
  office scan, seven frames were placed up to 1.3 m and 25 degrees out
  while every other frame was within centimetres, and a phone standing
  there was told with confidence that it was a metre from where it stood.
  The price is that the map and the positioning database are thinner near
  a cut: a room may be mapped only as far as the remaining frames saw, and
  a phone looking into it may get no answer. No answer is the better
  failure. `report.json` lists the frames left out (`left_out`).
* If a whole stretch is placed at the wrong size, so the camera leaps about
  over many frames, nothing can patch it and the scan is refused with a
  message asking for a slower one.
* **These results vary a little from build to build.** COLMAP run on several
  threads does not give bit-identical reconstructions, so the same scan
  built twice differs in which frames are weak. The numbers under "Measured
  results" are from one build; the tests' bars sit below them for that
  reason.
* A false door or two can appear where two real doorways face each other
  across a narrow corridor (the gap between their corners is door-sized).
  It adds a route node there and does no other harm.
* A test walker steered the way the server steers a zombie now and then
  clips the end of a wall by a few centimetres going round a corner. The
  route graph is mended where that is seen (a node is added at the spot)
  and tried again with the very walkers the finished map is judged with.
  A map is refused if a walker cannot arrive or more than one in a hundred
  crosses a wall, not for a single clipped corner.
* Furniture lower than the camera that gives few points (a coffee table)
  ends up as floor, not as walls. Tall furniture becomes walls. For a game
  where walls block shots and sight this is arguably right, but zombies will
  walk through the table.
* Each real wall appears as two lines, one per face, 0.2 to 0.3 m apart.
* The localisation service is given only a `map_id`, while maps are stored
  under `maps/{user_id}/{map_id}/`. The Modal endpoint finds the owner by
  looking in each user's folder the first time a map is asked for. Fine for
  a few dozen users; a lookup table would be needed beyond that.
* `loc.scale` in `map.json` is read as "the map was stretched by this factor
  after it was built": landmark positions are multiplied by it on loading.
  In practice the file the service holds is the one the pipeline wrote
  (scale 1): when an owner resizes a map the game server keeps the new size
  to itself and tells each phone the factor, and the phone converts
  (docs/protocols.md, section 4, "Whose metres").
* The localisation service takes only the game server's passes when it is
  given the secret they are signed with (`LOC_TOKEN_SECRET`, in the Modal
  secret or the environment): a pass names one map and expires. Without the
  secret it answers anyone who can reach it.
* A phone rarely knows its camera's field of view. When a question comes
  without one, the service starts from the scan's own framing and tries
  wider and narrower (from about two thirds to one and a half times): the
  right one makes the most matches agree. Facing one flat wall, a longer
  lens and standing further back look alike, so the scan's framing is kept
  unless another is clearly better, and the answer says whether the picture
  could tell (`fov_sure`) as well as what was used (`fov_h_deg`). The app
  collects the sure figures and sends their middle value back from then on.
  Tested by cropping the held-out frames, as a longer lens would
  (`test_an_untold_field_of_view_is_worked_out`): with a 57 and a 50 degree
  lens against a 68 degree scan, the learnt value was within 0.1 degree,
  and positions within 2 cm once it was sent.

## Licences of the main dependencies

| Package | Licence | Notes |
|---|---|---|
| COLMAP / pycolmap | BSD 3-Clause | structure from motion |
| OpenCV (`opencv-python-headless`) | Apache 2.0 | SIFT (patent expired in 2020), PnP, image I/O |
| NumPy, SciPy | BSD 3-Clause | |
| scikit-image | BSD 3-Clause | skeleton, contours, shortest paths |
| FastAPI, Pydantic | MIT | |
| Uvicorn | BSD 3-Clause | |
| supabase (Python) | MIT | |
| modal (client) | Apache 2.0 | |
| gsplat | Apache 2.0 | splat training; GPU image only. The Inria reference implementation is not used: its licence is non-commercial. |
| PyTorch | BSD 3-Clause | GPU image only |
| three.js, Playwright | MIT, Apache 2.0 | synthetic data only |
| matplotlib, pytest, httpx | PSF-style, MIT, BSD 3-Clause | development only |

## Deploying to Modal (not yet done by anyone)

```bash
pip install modal
modal setup                                   # log in once
modal secret create fortirl \
    SUPABASE_URL=https://YOUR-PROJECT.supabase.co \
    SUPABASE_SERVICE_KEY=... \
    SUPABASE_BUCKET=fortirl \
    PIPELINE_HOOK_SECRET=the-same-secret-the-game-server-has \
    LOC_TOKEN_SECRET=the-same-positioning-secret-the-game-server-has \
    SERVER_URL=https://your-game-server.example
modal deploy pipeline/modal_app.py            # run from the repository root
```

That deploys the app `fortirl-maps` with:

* `process_scan(scan_ref)`, where `scan_ref` is `{"user_id", "scan_id",
  "map_id", "bucket"}`. The game server starts it with
  `modal.Function.from_name("fortirl-maps", "process_scan").spawn(scan_ref)`.
  It downloads `scans/{user_id}/{scan_id}/`, builds the map, uploads
  `maps/{user_id}/{map_id}/map.json`, `loc.npz` and `preview.png`, and
  starts the splat job.
* `train_splat(scan_ref)` on a GPU, which uploads `splat.ply`.
* `localize`, the web endpoint for `POST /localize`, `GET /health` and
  `POST /warm`. Modal prints its URL on deploy.

Progress goes to `POST {SERVER_URL}/hooks/pipeline` as JSON
`{"scan_id", "status", "stage", "fraction", "map", "files", "error"}` with
header `X-Fort-Signature`, the hex HMAC-SHA256 of the raw body under
`PIPELINE_HOOK_SECRET`. `status` goes `processing` (many times), then
`playable` (with the whole `map.json` in `map`), then `complete` when the
splat is up (or could not be made: `files.splat` is then null and `error`
says why). A scan that cannot be processed ends in `failed` with the reason.
