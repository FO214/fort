"""The upload format a phone really sends: mp4 clips with motion logs.

The house scan exists in both layouts. The clips are 12 frames a second;
the pipeline has to decode them, pick about three sharp frames a second,
and line each one up with the gravity and step readings in the logs.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from fortmap.scan import load_scan
from fortmap.validate import validate_map
from tools import evaluate as ev

from .conftest import Built


def test_clips_are_read_into_frames(tmp_path: Path) -> None:
    clips = ev.DATA / "house" / "scan_clips"
    scan = load_scan(clips, tmp_path)
    meta = json.loads((clips / "scan.json").read_text())
    duration = sum(c["duration_s"] for c in meta["clips"])
    assert len(meta["clips"]) >= 2 and all(c["duration_s"] <= 45 for c in meta["clips"])
    assert abs(len(scan.frames) - 3 * duration) <= 4          # about three frames a second
    assert (scan.width, scan.height) == (960, 540)
    assert scan.fov_h_deg == 68.0 and scan.phone_height_m == 1.35 and scan.phone_height_given
    times = np.array([f.t for f in scan.frames])
    assert (np.diff(times) > 0).all() and times[-1] > duration - 1.0
    g = scan.gravity()
    assert g is not None and np.allclose(np.linalg.norm(g, axis=1), 1.0, atol=1e-6)
    assert (g[:, 1] > 0.9).all()                                # phone held level: gravity is down the picture
    steps = [f.steps for f in scan.frames]
    assert steps[0] == 0 and steps[-1] > 90 and all(b >= a for a, b in zip(steps, steps[1:]))
    assert all(f.path.is_file() for f in scan.frames)


def test_clips_give_a_usable_map(house_from_clips: Built) -> None:
    b = house_from_clips
    assert b.path["registered"] >= 0.85 * b.path["frames"]      # frames beside a weak place are left out on purpose
    assert b.path["pose_rigid_median_m"] <= 0.03
    assert b.path["scale_error"] <= 0.02
    assert b.path["mirrored_fit_median_m"] > 1.0
    report = validate_map(b.map, walkers=150, seed=99)
    assert report.ok, report.problems
    walls = ev.wall_metrics(b.map, b.truth, b.align)
    assert walls["true_wall_covered"] >= 0.80
    assert walls["generated_wall_explained"] >= 0.80
    doors = ev.door_metrics(b.map, b.truth, b.align)
    assert doors["doors_found"] >= doors["true_doors"] - 1
    assert json.loads((b.out_dir / "report.json").read_text())["up_source"].startswith("gravity")
