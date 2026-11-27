"""What the app's end-to-end positioning tests need, gathered in one folder.

    python -m tools.app_fixture [--building house] [--out ../mobile/e2e/output/positioning]
    python -m tools.app_fixture --work DIR --map FILE --layout scan_clips --out DIR

The app is shown a walk through a generated building, picture by picture,
and has to work out where it is. To score it the test needs every moment of
that walk in the coordinates of the MAP (which the pipeline chose: it turns
and shifts the building as it likes), not of the generator. This writes:

    fixture.json    the map, and the walk with each pose in map coordinates
    frames/         the walk's pictures (walk_dense/ if rendered, else walk/)
    map/            map.json and loc.npz, as the pipeline wrote them

With no --work the building's standard build (data/<building>/out) is used,
and made first if it is not there. With --work and --map it describes a map
some other run built from this building's scan (the system test builds one
through the game server), using that run's work folder to line it up.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from fortmap.level import Levelled
from fortmap.mapfile import LOC_DB_NAME
from fortmap.run import run_pipeline

from . import evaluate as ev


def describe(building: str, work_dir: Path, map_path: Path, layout: str, out: Path) -> dict:
    data = ev.DATA / building
    lev = Levelled.load(work_dir / "levelled.npz")
    times = np.array(json.loads((work_dir / "frame_times.json").read_text()))
    path = ev.camera_path_metrics(lev, *ev.truth_poses_for(layout, data, times))
    rigid = path["alignment"].rigid()

    walk_dir = data / "walk_dense" if (data / "walk_dense" / "walk.json").is_file() else data / "walk"
    walk = json.loads((walk_dir / "walk.json").read_text())
    xy = rigid.to_map(np.array([[p["x"], p["y"]] for p in walk["poses"]]))
    poses = [{"t": p["t"], "x": round(float(x), 4), "y": round(float(y), 4),
              "heading": round((p["heading_deg"] + rigid.rotation_deg) % 360.0, 3), "pitch": p["pitch_deg"], "steps": p["steps"]}
             for p, (x, y) in zip(walk["poses"], xy)]

    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "frames", ignore_errors=True)
    shutil.copytree(walk_dir / "frames", out / "frames")
    (out / "map").mkdir(exist_ok=True)
    shutil.copyfile(map_path, out / "map" / "map.json")
    loc = map_path.parent / LOC_DB_NAME
    if loc.is_file():
        shutil.copyfile(loc, out / "map" / LOC_DB_NAME)
    fixture = {
        "building": building,
        "hfov_deg": walk["hfov_deg"],
        "map": json.loads(map_path.read_text()),
        "walk": {"poses": poses, "frames": [{"t": f["t"], "file": Path(f["file"]).name} for f in walk["frames"]]},
        # How well the map itself matches the generator: the floor under every positioning error measured with it.
        "map_error_m": {"median": round(path["pose_rigid_median_m"], 4), "p95": round(path["pose_rigid_p95_m"], 4)},
        "truth_to_map": {"rotation_deg": round(rigid.rotation_deg, 3)},
    }
    (out / "fixture.json").write_text(json.dumps(fixture))
    return fixture


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--building", default="house", choices=ev.BUILDINGS)
    parser.add_argument("--out", type=Path, default=ev.PIPELINE.parent / "mobile" / "e2e" / "output" / "positioning")
    parser.add_argument("--work", type=Path, default=None, help="a pipeline run's work folder (levelled.npz, frame_times.json)")
    parser.add_argument("--map", type=Path, default=None, help="that run's map.json (loc.npz beside it is copied if present)")
    parser.add_argument("--layout", default="scan", choices=("scan", "scan_clips"), help="which upload of the scan that run was given")
    args = parser.parse_args()
    if (args.work is None) != (args.map is None):
        parser.error("--work and --map go together")
    if args.work is None:
        out_dir = ev.DATA / args.building / "out"
        result = run_pipeline(ev.DATA / args.building / "scan", out_dir, map_id=args.building, reuse=True)
        work, map_path = result.work_dir, out_dir / "map.json"
    else:
        work, map_path = args.work, args.map
    f = describe(args.building, work, map_path, args.layout, args.out)
    print(f"{args.out}: {len(f['walk']['frames'])} pictures over {f['walk']['poses'][-1]['t']:.0f} s; "
          f"map matches the generator to {f['map_error_m']['median'] * 100:.1f} cm (median)")


if __name__ == "__main__":
    main()
