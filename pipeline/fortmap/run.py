"""Run every stage: a scan folder in, `map.json`, `loc.npz` and
`preview.png` out.

    python -m fortmap.run --scan DIR --out DIR [--map-id ID] [--work DIR] [--reuse]

Each stage is timed and the times are printed. `run_pipeline` is the same
thing as a function; it takes a `progress(stage, fraction)` callback so a
caller (the Modal job, say) can report how far along it is.

The slow stages (features, matching, structure from motion) are cached in
the work folder. With `reuse=True` they are skipped when the cache was made
from the same frames with the same settings; everything after them is
quick and always runs again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from . import __version__
from .features import FeatureSet, extract_all, get_backend
from .floorplan import build_floorplan
from .level import level
from .locdb import build_locdb
from .mapfile import LOC_DB_NAME, build_map
from .navgraph import build_layout
from .pairs import loop_pairs, match_pairs, sequential_pairs
from .preview import draw_preview
from .scan import Scan, load_scan
from .sfm import SfmError, SfmResult, drop_strays, drop_wild_frames, require_sound, run_sfm
from .validate import require_valid

Progress = Callable[[str, float], None]

MAX_FEATURES = 3000
SEQUENTIAL_OVERLAP = 10
LOOP_CANDIDATES = 6
MIN_REGISTERED_SHARE = 0.5

# Stage names in order, with roughly the share of the total time each takes.
STAGES: list[tuple[str, float]] = [
    ("scan", 0.02), ("features", 0.06), ("matching", 0.24), ("sfm", 0.6), ("level", 0.01),
    ("floorplan", 0.02), ("graph", 0.01), ("locdb", 0.01), ("validate", 0.01), ("preview", 0.02),
]


@dataclass
class PipelineResult:
    out_dir: Path
    work_dir: Path
    map: dict[str, Any]
    timings_s: dict[str, float] = field(default_factory=dict)
    frames: int = 0
    registered: int = 0
    cached: bool = False


def _fingerprint(scan: Scan) -> str:
    h = hashlib.sha1()
    h.update(f"{__version__}|{MAX_FEATURES}|{SEQUENTIAL_OVERLAP}|{LOOP_CANDIDATES}|{scan.fov_h_deg}".encode())
    for f in scan.frames:
        h.update(f.path.name.encode())
        h.update(hashlib.sha1(f.path.read_bytes()).digest())
    return h.hexdigest()


def run_pipeline(scan_dir: Path, out_dir: Path, map_id: Optional[str] = None, work_dir: Optional[Path] = None,
                 progress: Optional[Progress] = None, reuse: bool = False, threads: int = 4) -> PipelineResult:
    scan_dir, out_dir = Path(scan_dir), Path(out_dir)
    work_dir = Path(work_dir) if work_dir else out_dir / "work"
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    done = 0.0
    started = time.perf_counter()

    def begin(stage: str) -> None:
        nonlocal started
        started = time.perf_counter()
        if progress:
            progress(stage, round(done, 3))

    def end(stage: str) -> None:
        nonlocal done
        timings[stage] = round(time.perf_counter() - started, 2)
        done += dict(STAGES)[stage]

    begin("scan")
    scan = load_scan(scan_dir, work_dir)
    (work_dir / "frame_times.json").write_text(json.dumps([f.t for f in scan.frames]))
    end("scan")

    key = _fingerprint(scan)
    key_file = work_dir / "cache.key"
    slow_times = work_dir / "cache_timings.json"
    cached = (reuse and key_file.is_file() and key_file.read_text() == key
              and all((work_dir / name).is_file() for name in ("features.npz", "sfm.npz", "cache_timings.json")))
    if cached:
        features = FeatureSet.load(work_dir / "features.npz")
        sfm = SfmResult.load(work_dir / "sfm.npz")
        for stage in ("features", "matching", "sfm"):
            begin(stage)
            end(stage)
        timings.update(json.loads(slow_times.read_text()))       # what they took when they did run
    else:
        key_file.unlink(missing_ok=True)
        begin("features")
        features = extract_all([f.path for f in scan.frames], get_backend(), MAX_FEATURES, workers=threads)
        features.save(work_dir / "features.npz")
        end("features")

        begin("matching")
        pairs = sorted(set(sequential_pairs(len(scan.frames), SEQUENTIAL_OVERLAP))
                       | set(loop_pairs(features.descriptors, SEQUENTIAL_OVERLAP, LOOP_CANDIDATES)))
        matches = match_pairs(features, pairs, workers=threads)
        end("matching")

        begin("sfm")
        sfm = run_sfm(work_dir / "images", [f.path.name for f in scan.frames], scan.width, scan.height,
                      scan.fov_h_deg, features, matches, work_dir / "colmap", threads=threads)
        sfm.save(work_dir / "sfm.npz")
        end("sfm")
        slow_times.write_text(json.dumps({k: timings[k] for k in ("features", "matching", "sfm")}))
        key_file.write_text(key)
    # Frames placed on too little evidence are taken out before anything is measured from them: first any that
    # sit far from where their neighbours in time say they should, then those that see too little of the model
    # and the couple of seconds either side of a place the model is not tied together across. (The cache holds
    # the reconstruction as it came, so this runs either way.)
    before = sfm.registered.copy()
    sfm = drop_wild_frames(sfm)
    sfm, _ = drop_strays(sfm)
    strays = [int(i) for i in np.flatnonzero(before & ~sfm.registered)]
    if strays:
        print(f"left out {len(strays)} badly placed frame(s): {strays[:12]}{' ...' if len(strays) > 12 else ''}")
    require_sound(sfm)
    registered = int(sfm.registered.sum())
    if registered < MIN_REGISTERED_SHARE * len(scan.frames):
        raise SfmError(f"only {registered} of {len(scan.frames)} frames could be placed; the scan does not hang together")

    begin("level")
    lev = level(sfm, scan)
    lev.save(work_dir / "levelled.npz")
    end("level")

    begin("floorplan")
    plan = build_floorplan(lev, sfm)
    end("floorplan")

    begin("graph")
    layout = build_layout(plan)
    end("graph")

    begin("locdb")
    db = build_locdb(lev, sfm, features)
    end("locdb")

    begin("validate")
    map_id = map_id or f"m_{key[:6]}"
    # With device tracking the camera height was measured, not asked for.
    cam_height = float(np.median(lev.centres[lev.registered][:, 2])) if lev.scale_source == "device_tracking" else scan.phone_height_m
    m = build_map(map_id, scan.name, plan, layout, lev, cam_height, registered, len(db.xyz))
    require_valid(m)
    end("validate")

    begin("preview")
    (out_dir / "map.json").write_text(json.dumps(m, indent=1))
    db.save(out_dir / LOC_DB_NAME)
    draw_preview(m, out_dir / "preview.png")
    end("preview")
    if progress:
        progress("done", 1.0)

    report = {
        "map_id": map_id, "frames": len(scan.frames), "registered": registered, "left_out": strays, "points": int(len(sfm.points)),
        "landmarks": int(len(db.xyz)), "focal_px": sfm.focal, "scale": lev.scale, "scale_source": lev.scale_source,
        "scale_confidence": lev.scale_confidence, "up_source": lev.up_source, "step_ratio": lev.step_ratio,
        "capture_source": scan.source, "device_tracking": lev.tracking_note,
        "timings_s": timings, "total_s": round(sum(timings.values()), 2), "cached_sfm": cached,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=1))
    return PipelineResult(out_dir, work_dir, m, timings, len(scan.frames), registered, cached)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Turn a scan into a FortIRL map.")
    parser.add_argument("--scan", required=True, type=Path, help="scan folder (clips or frames layout)")
    parser.add_argument("--out", required=True, type=Path, help="where map.json, loc.npz and preview.png go")
    parser.add_argument("--map-id", default=None)
    parser.add_argument("--work", type=Path, default=None, help="work folder (default: OUT/work)")
    parser.add_argument("--reuse", action="store_true", help="reuse cached features and reconstruction if they match")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args(argv)

    def show(stage: str, fraction: float) -> None:
        print(f"[{fraction * 100:5.1f}%] {stage}", flush=True)

    result = run_pipeline(args.scan, args.out, args.map_id, args.work, show, args.reuse, args.threads)
    print(f"\n{result.registered} of {result.frames} frames placed" + (" (reconstruction reused from cache)" if result.cached else ""))
    for stage, _ in STAGES:
        print(f"  {stage:<10} {result.timings_s.get(stage, 0.0):8.2f} s")
    print(f"  {'total':<10} {sum(result.timings_s.values()):8.2f} s")
    stats = result.map["stats"]
    print(f"map {result.map['id']}: {stats['area_m2']} m2, {len(result.map['walls'])} walls, {len(result.map['doors'])} doors, "
          f"{len(result.map['graph']['nodes'])} nodes, {len(result.map['spawn_points'])} spawn points, "
          f"scale from {stats['scale_source']} (confidence {stats['scale_confidence']})")
    print(f"written to {result.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
