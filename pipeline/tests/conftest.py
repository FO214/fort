"""Shared fixtures: the synthetic scans, built into maps once per session.

The first run of the tests builds each map with the real pipeline, which
takes a few minutes per building on a 4-core CPU. The slow part (features,
matching, structure from motion) is cached under `data/<building>/out*/work`,
so later runs rebuild only the quick stages. Delete those folders, or change
the scan, to force a full rebuild.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fortmap.level import Levelled
from fortmap.localize import Localizer
from fortmap.run import PipelineResult, run_pipeline
from tools import evaluate as ev


@dataclass
class Built:
    name: str
    layout: str
    out_dir: Path
    result: PipelineResult
    map: dict[str, Any]
    truth: dict[str, Any]
    lev: Levelled
    path: dict[str, Any]              # camera path measured against the truth
    align: ev.Alignment               # map frame to truth frame


_built: dict[tuple[str, str], Built] = {}


def build(name: str, layout: str = "scan", out_name: str = "out") -> Built:
    key = (name, layout)
    if key not in _built:
        scan_dir = ev.DATA / name / layout
        if not scan_dir.is_dir():
            pytest.skip(f"synthetic data missing at {scan_dir}; run pipeline/synth/make_data.sh first")
        out_dir = ev.DATA / name / out_name
        map_id = name if layout == "scan" else f"{name}_clips"
        result = run_pipeline(scan_dir, out_dir, map_id=map_id, reuse=True)
        truth = json.loads((ev.DATA / name / "truth.json").read_text())
        lev = Levelled.load(result.work_dir / "levelled.npz")
        times = np.array(json.loads((result.work_dir / "frame_times.json").read_text()))
        path = ev.camera_path_metrics(lev, *ev.truth_poses_for(layout, ev.DATA / name, times))
        _built[key] = Built(name, layout, out_dir, result, result.map, truth, lev, path, path.pop("alignment"))
    return _built[key]


@pytest.fixture(scope="session", params=ev.BUILDINGS)
def built(request: pytest.FixtureRequest) -> Built:
    return build(request.param)


@pytest.fixture(scope="session")
def house() -> Built:
    return build("house")


@pytest.fixture(scope="session")
def office() -> Built:
    return build("office")


@pytest.fixture(scope="session")
def house_from_clips() -> Built:
    return build("house", "scan_clips", "out_clips")


_localizers: dict[str, Localizer] = {}


def localizer_for(b: Built) -> Localizer:
    if b.name not in _localizers:
        _localizers[b.name] = Localizer.from_dir(b.out_dir)
    return _localizers[b.name]


@pytest.fixture(scope="session")
def maps_dir(house: Built, office: Built) -> Path:
    """A folder laid out as the service wants it: {map_id}/map.json, loc.npz."""
    return ev.link_maps()
