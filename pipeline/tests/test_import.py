"""Importing a capture from a LiDAR scanning app: frames with tracked
positions, and the two app exports that are turned into them.

No real export from Polycam or 3D Scanner App was available. The "exports"
here are built from the synthetic house scan and its true camera poses, laid
out the way those apps are publicly described to lay theirs out. They test
that the layout as understood is read correctly, not that the understanding
is right.

The true positions are handed over in a frame like ARKit's: metres, y up,
turned and shifted arbitrarily. The scan's `phone_height_m` is deliberately
wrong (1.0 instead of 1.35): with device tracking it must not matter.

The frames are the house scan's own, byte for byte, so each build reuses the
house's reconstruction (copied into its work folder) and takes seconds.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np
import pytest

from fortmap import importers
from fortmap.level import Levelled, fit_similarity, fit_tracking, level
from fortmap.run import PipelineResult, run_pipeline
from fortmap.scan import ScanError, load_scan
from fortmap.sfm import SfmResult
from fortmap.validate import validate_map
from tools import evaluate as ev

from . import synthetic
from .conftest import Built

YAW_DEG = 37.0
OFFSET = np.array([3.0, -0.4, 7.5])
WRONG_PHONE_HEIGHT = 1.0
HOUSE = ev.DATA / "house"


def to_arkit() -> np.ndarray:
    """Rotation from the truth frame (z up) to an ARKit-like one (y up),
    with an arbitrary turn about the vertical thrown in."""
    a = math.radians(YAW_DEG)
    turn = np.array([[math.cos(a), -math.sin(a), 0.0], [math.sin(a), math.cos(a), 0.0], [0.0, 0.0, 1.0]])
    y_up = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
    return y_up @ turn


def arkit_pose(frame: dict[str, Any]) -> np.ndarray:
    """4 x 4 camera-to-world for one truth frame, as ARKit would give it:
    world y up, camera axes x right, y up, z backward."""
    M = to_arkit()
    pose = np.eye(4)
    pose[:3, :3] = M @ np.array(frame["R"]) @ np.diag([1.0, -1.0, -1.0])
    pose[:3, 3] = M @ np.array(frame["position"]) + OFFSET
    return pose


def truth_frames() -> list[dict[str, Any]]:
    return json.loads((HOUSE / "truth.json").read_text())["frames"]


def write_scan_json(folder: Path, name: str) -> None:
    (folder / "scan.json").write_text(json.dumps({"version": 1, "name": name, "kind": "import", "phone_height_m": WRONG_PHONE_HEIGHT}))


def make_posed_scan(folder: Path, positions: Optional[np.ndarray] = None, up: Optional[list[float]] = None) -> Path:
    """The house scan in the frames layout with a position on every frame."""
    folder.mkdir(parents=True)
    meta = json.loads((HOUSE / "scan" / "frames.json").read_text())
    truth = truth_frames()
    for i, (entry, frame) in enumerate(zip(meta["frames"], truth)):
        entry["pos"] = [round(float(v), 5) for v in (arkit_pose(frame)[:3, 3] if positions is None else positions[i])]
        del entry["g"], entry["steps"]
    meta["up"] = up or [0, 1, 0]
    meta["source"] = "test"
    (folder / "frames.json").write_text(json.dumps(meta))
    (folder / "frames").symlink_to(HOUSE / "scan" / "frames", target_is_directory=True)
    write_scan_json(folder, "Posed house")
    return folder


def make_polycam_zip(folder: Path) -> Path:
    """A Polycam "raw data" export as publicly described, one folder deep."""
    folder.mkdir(parents=True)
    intr = json.loads((HOUSE / "truth.json").read_text())["intrinsics"]
    with zipfile.ZipFile(folder / "capture.zip", "w", zipfile.ZIP_STORED) as z:
        z.writestr("My capture/mesh_info.json", json.dumps({"alignmentTransform": list(range(16))}))
        z.writestr("My capture/raw.glb", b"glTF" + b"\0" * 2000)
        for i, frame in enumerate(truth_frames()):
            stem = f"{1000 + i * 7:08d}"                       # Polycam names keyframes by a running number
            pose = arkit_pose(frame)
            camera = {"fx": intr["fx"], "fy": intr["fy"], "cx": intr["cx"], "cy": intr["cy"], "width": intr["width"],
                      "height": intr["height"], "timestamp": 1_700_000_000_000 + round(frame["t"] * 1000), "blur_score": 180.0}
            camera.update({f"t_{r}{c}": float(pose[r, c]) for r in range(3) for c in range(4)})
            z.write(HOUSE / "scan" / frame["file"], f"My capture/keyframes/images/{stem}.jpg")
            z.writestr(f"My capture/keyframes/cameras/{stem}.json", json.dumps(camera))
            z.writestr(f"My capture/keyframes/depth/{stem}.png", b"\x89PNG not a real depth map")
    write_scan_json(folder, "Posed house")
    return folder


def make_scanner_app_zip(folder: Path) -> Path:
    """A 3D Scanner App "all data" export as publicly described, with the
    clutter a Mac leaves in a zip."""
    folder.mkdir(parents=True)
    intr = json.loads((HOUSE / "truth.json").read_text())["intrinsics"]
    with zipfile.ZipFile(folder / "capture.zip", "w", zipfile.ZIP_STORED) as z:
        z.writestr("info.json", json.dumps({"title": "House", "device": "iPhone"}))
        z.writestr(".DS_Store", b"\0\0\0\1Bud1")
        z.writestr("export.obj", "# a mesh we never read\n" * 50)
        for i, frame in enumerate(truth_frames()):
            data = {"intrinsics": [intr["fx"], 0, intr["cx"], 0, intr["fy"], intr["cy"], 0, 0, 1],
                    "cameraPoseARFrame": [float(v) for v in arkit_pose(frame).ravel()], "time": 5231.25 + frame["t"], "frame_index": i}
            z.write(HOUSE / "scan" / frame["file"], f"frame_{i:05d}.jpg")
            z.writestr(f"frame_{i:05d}.json", json.dumps(data))
            z.writestr(f"__MACOSX/._frame_{i:05d}.jpg", b"resource fork")
            z.writestr(f"depth_{i:05d}.png", b"\x89PNG not a real depth map")
    write_scan_json(folder, "Posed house")
    return folder


def build(scan_dir: Path, out_dir: Path, house: Built, map_id: str) -> PipelineResult:
    """Run the pipeline on a scan whose frames are the house's, reusing the
    house's reconstruction."""
    work = out_dir / "work"
    work.mkdir(parents=True)
    for name in ("features.npz", "sfm.npz", "cache.key", "cache_timings.json"):
        shutil.copyfile(house.result.work_dir / name, work / name)
    result = run_pipeline(scan_dir, out_dir, map_id=map_id, reuse=True)
    assert result.cached, "the frames were meant to be the house's own, so its reconstruction should have been reused"
    return result


def measured(result: PipelineResult) -> dict[str, Any]:
    lev = Levelled.load(result.work_dir / "levelled.npz")
    times = np.array(json.loads((result.work_dir / "frame_times.json").read_text()))
    return ev.camera_path_metrics(lev, *ev.truth_poses_for("scan", HOUSE, times))


@pytest.fixture(scope="module")
def posed(tmp_path_factory: pytest.TempPathFactory, house: Built) -> PipelineResult:
    root = tmp_path_factory.mktemp("posed")
    return build(make_posed_scan(root / "scan"), root / "out", house, "house_posed")


# ------------------------------------------------- frames with positions

def test_tracked_positions_give_the_true_scale(posed: PipelineResult, house: Built) -> None:
    m = posed.map
    report = json.loads((posed.out_dir / "report.json").read_text())
    assert m["stats"]["scale_source"] == "device_tracking" and m["stats"]["scale_confidence"] >= 0.9
    assert report["device_tracking"].startswith("used: ") and report["up_source"] == "device_tracking"
    assert report["capture_source"] == "test"
    path = measured(posed)
    align = path.pop("alignment")
    # Asked for: within 1 percent, with the phone height given wrongly.
    assert path["scale_error"] <= 0.01
    assert path["pose_rigid_median_m"] <= 0.03 and path["mirrored_fit_median_m"] > 1.0
    # The floor is where it should be and the camera height is the measured
    # one, not the 1.0 m the scan claimed.
    assert path["height_error_m"] <= 0.03
    assert m["loc"]["cam_height_m"] == pytest.approx(1.35, abs=0.03)
    # The floor plan is as good as the ordinary build's. (The two are traced
    # on grids that sit a few centimetres apart, which alone moves these
    # shares by a few percent: which unseen corners get cut off changes.)
    assert validate_map(m, walkers=150, seed=11).ok
    ours, theirs = ev.wall_metrics(m, house.truth, align), ev.wall_metrics(house.map, house.truth, house.align)
    for key, floor in (("true_wall_covered", 0.78), ("generated_wall_explained", 0.88), ("generated_wall_near_true_wall", 0.70)):
        assert ours[key] >= max(floor, theirs[key] - 0.07), key
    assert m["stats"]["area_m2"] == pytest.approx(house.map["stats"]["area_m2"], rel=0.03)
    assert ev.door_metrics(m, house.truth, align)["doors_found"] == ev.door_metrics(house.map, house.truth, house.align)["doors_found"]


def test_without_tracking_the_wrong_phone_height_would_have_shown(posed: PipelineResult, house: Built) -> None:
    """The control: the very same scan with the positions left out comes out
    a quarter too small, because 1.0 m was believed instead of 1.35 m."""
    scan = load_scan(posed.out_dir.parent / "scan", posed.out_dir.parent / "control")
    for frame in scan.frames:
        frame.pos = None
    lev = level(house_sfm(house), scan)
    assert lev.scale_source == "phone_height" and lev.tracking_note == ""
    assert lev.scale == pytest.approx(house.lev.scale * WRONG_PHONE_HEIGHT / 1.35, rel=0.01)


def house_sfm(house: Built) -> SfmResult:
    return SfmResult.load(house.result.work_dir / "sfm.npz")


def test_garbage_positions_fall_back_to_phone_height(tmp_path: Path, house: Built) -> None:
    rng = np.random.default_rng(5)
    scan_dir = make_posed_scan(tmp_path / "scan", positions=rng.uniform(-5.0, 5.0, (len(truth_frames()), 3)))
    result = build(scan_dir, tmp_path / "out", house, "house_garbage")
    report = json.loads((result.out_dir / "report.json").read_text())
    assert result.map["stats"]["scale_source"] == "phone_height"
    assert report["device_tracking"].startswith("not used: the tracked positions")
    assert report["up_source"] != "device_tracking"
    assert result.map["loc"]["cam_height_m"] == WRONG_PHONE_HEIGHT
    # It is today's behaviour exactly: the believed phone height sets the scale.
    lev = Levelled.load(result.work_dir / "levelled.npz")
    assert lev.scale == pytest.approx(house.lev.scale * WRONG_PHONE_HEIGHT / 1.35, rel=0.01)


def test_a_wrong_up_is_not_believed(tmp_path: Path, house: Built) -> None:
    scan = load_scan(make_posed_scan(tmp_path / "scan", up=[1, 0, 0]), tmp_path / "work")
    assert scan.up == (1.0, 0.0, 0.0)
    lev = level(house_sfm(house), scan)
    assert lev.scale_source == "phone_height" and lev.up_source != "device_tracking"
    assert "the device's up is 90 degrees from the camera path's" in lev.tracking_note


# ------------------------------------------------------- the app exports

@pytest.mark.parametrize("maker, source", [(make_polycam_zip, "polycam"), (make_scanner_app_zip, "3d_scanner_app")])
def test_app_exports_import_like_posed_frames(tmp_path: Path, posed: PipelineResult, house: Built, maker, source: str) -> None:
    scan_dir = maker(tmp_path / "scan")
    assert sorted(p.name for p in scan_dir.iterdir()) == ["capture.zip", "scan.json"]
    scan = load_scan(scan_dir, tmp_path / "probe")
    reference = load_scan(posed.out_dir.parent / "scan", tmp_path / "reference")
    assert scan.source == source and scan.up == (0.0, 1.0, 0.0) and scan.name == "Posed house"
    assert len(scan.frames) == len(reference.frames) == len(truth_frames())
    assert scan.fov_h_deg == pytest.approx(68.0, abs=0.01) and (scan.width, scan.height) == (960, 540)
    assert np.allclose(scan.positions(), reference.positions(), atol=1e-4)
    assert scan.gravity() is None and scan.frames[0].steps is None
    times = np.array([f.t for f in scan.frames])
    assert np.allclose(times, [f["t"] for f in truth_frames()], atol=2e-3)      # from the apps' own timestamps

    def digest(frames) -> str:
        h = hashlib.sha1()
        for f in frames:
            h.update(f.path.read_bytes())
        return h.hexdigest()

    assert digest(scan.frames) == digest(reference.frames)                       # the pictures came through untouched
    assert not (tmp_path / "probe" / "capture").exists()                         # the unpacked export is cleaned up

    result = build(scan_dir, tmp_path / "out", house, "house_posed")
    assert result.map == posed.map                                               # the same map as from the posed frames
    assert json.loads((result.out_dir / "report.json").read_text())["capture_source"] == source


# ----------------------------------------------- small captures, by hand

def jpeg(seed: int, size: tuple[int, int] = (48, 64)) -> bytes:
    rng = np.random.default_rng(seed)
    ok, data = cv2.imencode(".jpg", rng.integers(0, 255, (*size, 3), dtype=np.uint8))
    assert ok
    return data.tobytes()


def scanner_entry(i: int, fx: float = 50.0, time: Optional[float] = None) -> dict[str, Any]:
    pose = np.eye(4)
    pose[:3, 3] = [0.1 * i, 1.4, -0.05 * i]
    data: dict[str, Any] = {"intrinsics": [fx, 0, 32, 0, fx, 24, 0, 0, 1], "cameraPoseARFrame": pose.ravel().tolist()}
    if time is not None:
        data["time"] = time
    return data


def zip_of(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


def scanner_members(count: int, **kwargs: Any) -> dict[str, bytes]:
    members: dict[str, bytes] = {}
    for i in range(count):
        members[f"frame_{i:05d}.jpg"] = jpeg(i)
        members[f"frame_{i:05d}.json"] = json.dumps(scanner_entry(i, **kwargs)).encode()
    return members


def test_long_captures_are_thinned_evenly(tmp_path: Path) -> None:
    out = importers.import_capture(zip_of(tmp_path / "capture.zip", scanner_members(400)), tmp_path / "work")
    meta = json.loads((out / "frames.json").read_text())
    assert len(meta["frames"]) == 340 and len(list((out / "frames").glob("*.jpg"))) == 340
    assert meta["frames"][0]["pos"] == [0.0, 1.4, 0.0] and meta["frames"][-1]["pos"] == [39.9, 1.4, -19.95]
    assert meta["up"] == [0, 1, 0] and meta["source"] == "3d_scanner_app"
    assert meta["fov_h_deg"] == pytest.approx(math.degrees(2 * math.atan(64 / 100)), abs=0.01)
    assert [f["t"] for f in meta["frames"][:3]] == pytest.approx([0.0, 1 / 3, 2 / 3], abs=1e-3)     # no timestamps: evenly spaced
    assert "steps" not in meta["frames"][0] and "g" not in meta["frames"][0]


def test_big_pictures_are_shrunk_and_the_field_of_view_kept(tmp_path: Path) -> None:
    members = {}
    for i in range(12):
        members[f"scan/frame_{i:05d}.jpg"] = jpeg(i, (1080, 1440))
        members[f"scan/frame_{i:05d}.json"] = json.dumps({**scanner_entry(i, time=10.0 + i), "intrinsics": [1050, 0, 720, 0, 1050, 540, 0, 0, 1]}).encode()
    scan = load_scan(zip_of(tmp_path / "scan" / "capture.zip", members).parent, tmp_path / "work")
    assert (scan.width, scan.height) == (960, 720) and len(scan.frames) == 12
    assert scan.fov_h_deg == pytest.approx(math.degrees(2 * math.atan(1440 / 2100)), abs=0.01)
    assert [f.t for f in scan.frames[:3]] == [0.0, 1.0, 2.0]


def test_timestamps_in_any_unit_become_seconds(tmp_path: Path) -> None:
    for unit in (1.0, 1e3, 1e6, 1e9):
        members = {}
        for i in range(12):
            members[f"frame_{i:05d}.jpg"] = jpeg(i)
            members[f"frame_{i:05d}.json"] = json.dumps(scanner_entry(i, time=(1000.0 + 0.5 * i) * unit)).encode()
        out = importers.import_capture(zip_of(tmp_path / f"{unit}.zip", members), tmp_path / "work")
        times = [f["t"] for f in json.loads((out / "frames.json").read_text())["frames"]]
        assert times == pytest.approx([0.5 * i for i in range(12)], abs=1e-3), unit


def polycam_members(prefix: str, x: float) -> dict[str, bytes]:
    members = {}
    for i in range(12):
        camera = {"fx": 50.0, "fy": 50.0, "cx": 32.0, "cy": 24.0, "width": 64, "height": 48}
        camera.update({f"t_{r}{c}": float(r == c) for r in range(3) for c in range(4)})
        camera.update({"t_03": x + 0.1 * i, "t_13": 1.4, "t_23": 0.0})
        members[f"keyframes/{prefix}images/{i:04d}.jpg"] = jpeg(i)
        members[f"keyframes/{prefix}cameras/{i:04d}.json"] = json.dumps(camera).encode()
    return members


def test_polycam_corrected_cameras_are_preferred(tmp_path: Path) -> None:
    both = {**polycam_members("", 0.0), **polycam_members("corrected_", 100.0)}
    out = importers.import_capture(zip_of(tmp_path / "a.zip", both), tmp_path / "work")
    meta = json.loads((out / "frames.json").read_text())
    assert meta["source"] == "polycam" and meta["frames"][0]["pos"][0] == 100.0
    out = importers.import_capture(zip_of(tmp_path / "b.zip", polycam_members("", 0.0)), tmp_path / "work")
    assert json.loads((out / "frames.json").read_text())["frames"][0]["pos"][0] == 0.0


def test_broken_camera_files_are_named(tmp_path: Path) -> None:
    members = polycam_members("", 0.0)
    members["keyframes/cameras/0003.json"] = json.dumps({"fx": 50.0, "width": 64}).encode()
    with pytest.raises(ScanError, match=r"0003\.json: 't_03' is missing"):
        importers.import_capture(zip_of(tmp_path / "a.zip", members), tmp_path / "work")
    members = scanner_members(12)
    members["frame_00004.json"] = b"{ not json"
    with pytest.raises(ScanError, match=r"frame_00004\.json is not valid JSON"):
        importers.import_capture(zip_of(tmp_path / "b.zip", members), tmp_path / "work")
    members = scanner_members(12)
    members["frame_00005.json"] = json.dumps({"intrinsics": [1, 2, 3], "cameraPoseARFrame": [0] * 16}).encode()
    with pytest.raises(ScanError, match="frame_00005.json: cameraPoseARFrame"):
        importers.import_capture(zip_of(tmp_path / "c.zip", members), tmp_path / "work")


# ------------------------------------------------------------ zip safety

def refused(tmp_path: Path, zip_path: Path, match: str, **limits: int) -> None:
    """The capture is refused, and nothing is written outside the work folder."""
    scan_dir = zip_path.parent
    before = {p for p in tmp_path.rglob("*")}
    with pytest.raises(ScanError, match=match):
        if limits:
            importers.import_capture(zip_path, tmp_path / "work", limits=importers.Limits(**limits))
        else:
            load_scan(scan_dir, tmp_path / "work")
    after = {p for p in tmp_path.rglob("*")}
    outside = [p for p in after - before if (tmp_path / "work") not in p.parents and p != tmp_path / "work"]
    assert outside == []
    assert not list((tmp_path / "work").rglob("evil*"))


def test_unknown_formats_name_what_is_supported(tmp_path: Path) -> None:
    members = {f"photos/IMG_{i:04d}.jpg": jpeg(i) for i in range(12)}
    refused(tmp_path, zip_of(tmp_path / "scan" / "capture.zip", members), "Polycam .raw data. export or a 3D Scanner App .all data. export")
    (tmp_path / "scan2").mkdir()
    (tmp_path / "scan2" / "capture.zip").write_bytes(b"this is not a zip file at all")
    refused(tmp_path, tmp_path / "scan2" / "capture.zip", "capture.zip cannot be read")


@pytest.mark.parametrize("name", ["../evil.jpg", "frames/../../evil.json", "/tmp/evil.json", "C:\\evil.json", "\\\\server\\evil.jpg"])
def test_paths_that_climb_out_are_refused(tmp_path: Path, name: str) -> None:
    members = scanner_members(12)
    members[name] = jpeg(1)
    refused(tmp_path, zip_of(tmp_path / "scan" / "capture.zip", members), "unsafe path")


def test_symbolic_links_are_refused(tmp_path: Path) -> None:
    path = zip_of(tmp_path / "scan" / "capture.zip", scanner_members(12))
    link = zipfile.ZipInfo("frame_00099.jpg")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(path, "a") as z:
        z.writestr(link, "/etc/passwd")
    refused(tmp_path, path, "symbolic link")


def test_zip_bombs_are_refused(tmp_path: Path) -> None:
    # One member that inflates to far more than a picture should.
    members = scanner_members(12)
    members["frame_00012.jpg"] = b"\0" * 3_000_000
    path = zip_of(tmp_path / "scan" / "capture.zip", members)
    assert path.stat().st_size < 200_000                                    # it really is a small file
    refused(tmp_path, path, "is larger than 1 MB", max_file_bytes=2 ** 20)
    refused(tmp_path, path, "unpacks to more than 2 MB", max_total_bytes=2 * 2 ** 20)
    # Too many files, and too many entries of any kind.
    refused(tmp_path, path, "the limit is 20", max_files=20)
    refused(tmp_path, path, "lists 25 entries", max_entries=24)
    # Within the ordinary limits it is a capture with one stray file (it has
    # no camera file beside it), which is left out.
    out = importers.import_capture(path, tmp_path / "work")
    assert len(json.loads((out / "frames.json").read_text())["frames"]) == 12


def test_an_oversized_archive_is_refused_unopened(tmp_path: Path) -> None:
    path = zip_of(tmp_path / "scan" / "capture.zip", scanner_members(12))
    refused(tmp_path, path, "capture.zip is larger than", max_zip_bytes=1000)
    assert importers.Limits().max_zip_bytes == 2 * 1024 ** 3               # the contract's 2 GB


def test_scan_json_may_name_the_capture_file(tmp_path: Path) -> None:
    scan_dir = zip_of(tmp_path / "scan" / "export from my phone.zip", scanner_members(12)).parent
    with pytest.raises(ScanError, match="nor a capture.zip"):
        load_scan(scan_dir, tmp_path / "work")                             # not named, and not called capture.zip
    (scan_dir / "scan.json").write_text(json.dumps({"kind": "import", "capture": {"file": "export from my phone.zip", "bytes": 1}, "clips": []}))
    scan = load_scan(scan_dir, tmp_path / "work")
    assert len(scan.frames) == 12 and scan.source == "3d_scanner_app" and scan.positions() is not None
    for bad in ("../scan/export from my phone.zip", "/etc/passwd", ".hidden.zip", "", 7):
        (scan_dir / "scan.json").write_text(json.dumps({"capture": {"file": bad}}))
        with pytest.raises(ScanError, match="unusable capture file"):
            load_scan(scan_dir, tmp_path / "work")


def test_unwanted_members_are_never_unpacked(tmp_path: Path) -> None:
    members = scanner_members(12)
    members["mesh/huge.obj"] = b"\0" * 5_000_000                            # over the per-file limit below, but not ours to read
    members["__MACOSX/._frame_00000.jpg"] = b"junk"
    members[".hidden/frame_00050.jpg"] = jpeg(3)
    out = importers.import_capture(zip_of(tmp_path / "capture.zip", members), tmp_path / "work",
                                   limits=importers.Limits(max_file_bytes=1_000_000))
    assert len(json.loads((out / "frames.json").read_text())["frames"]) == 12
    assert not list((tmp_path / "work").rglob("*.obj")) and not list((tmp_path / "work").rglob("._*"))


# ------------------------------------------- the fit, on a made-up model

def tracked_room(**kwargs: Any):
    """The 6 x 4 m room model of the level tests, with every frame's true
    position given in an ARKit-like frame. Returns model, scan and positions."""
    sfm, scan, _ = synthetic.room_model(with_gravity=False, **kwargs)
    scan.phone_height_m = 2.2                                               # wildly wrong on purpose
    return sfm, scan, synthetic.room_camera_centres() @ to_arkit().T + OFFSET


def give(scan, positions: np.ndarray) -> None:
    for frame, p in zip(scan.frames, positions):
        frame.pos = None if np.isnan(p).any() else tuple(float(v) for v in p)


def test_tracking_sets_scale_and_level_on_a_made_up_model() -> None:
    sfm, scan, positions = tracked_room()
    give(scan, positions)
    lev = level(sfm, scan)
    assert lev.scale_source == "device_tracking" and lev.up_source == "device_tracking"
    assert lev.scale == pytest.approx(1 / 0.37, rel=1e-3)
    assert np.median(lev.centres[:, 2]) == pytest.approx(1.4, abs=0.02)      # not the 2.2 m the scan claimed
    assert lev.scale_confidence >= 0.9 and lev.tracking_note.startswith("used: 64 of 64 frames agree")
    assert np.linalg.det(lev.transform[:3, :3]) > 0


def test_tracking_survives_wild_positions_and_a_jump() -> None:
    rng = np.random.default_rng(3)
    sfm, scan, positions = tracked_room()
    wild = positions + rng.normal(0, 0.005, positions.shape)
    wild[rng.choice(len(wild), 8, replace=False)] += rng.uniform(-4, 4, (8, 3))
    give(scan, wild)
    lev = level(sfm, scan)
    assert lev.scale_source == "device_tracking" and lev.scale == pytest.approx(1 / 0.37, rel=0.01)

    jumped = positions.copy()
    jumped[45:] += [1.5, 0.0, -0.8]                                         # the tracking slipped near the end
    give(scan, jumped)
    lev = level(sfm, scan)
    assert lev.scale_source == "device_tracking" and lev.scale == pytest.approx(1 / 0.37, rel=0.01)
    assert "45 of 64 frames agree" in lev.tracking_note and lev.scale_confidence < 0.9


def test_tracking_is_not_used_when_it_cannot_be_trusted() -> None:
    rng = np.random.default_rng(4)
    sfm, scan, positions = tracked_room()

    def note(p: np.ndarray) -> str:
        give(scan, p)
        lev = level(sfm, scan)
        assert lev.scale_source != "device_tracking" and lev.up_source != "device_tracking"
        return lev.tracking_note

    half = positions.copy()
    half[::2] = np.nan
    assert note(half) == "not used: only 32 of 64 placed frames carry a position"
    assert "span only" in note(positions * 0.2)                             # everything within a metre or so
    assert "fit the camera path poorly" in note(positions + rng.normal(0, 0.15, positions.shape))
    assert "do not fit the camera path at all" in note(np.tile(positions[:1], (len(positions), 1)) + np.linspace(0, 3, len(positions))[:, None])
    give(scan, positions)
    scan.up = (0.0, 0.0, 1.0)                                               # the capture claims z is up: it is not
    lev = level(sfm, scan)
    assert lev.scale_source != "device_tracking" and "degrees from the camera path's" in lev.tracking_note
    for frame in scan.frames:
        frame.pos = None
    assert level(sfm, scan).tracking_note == ""                             # no positions: nothing to say


def test_similarity_fit() -> None:
    rng = np.random.default_rng(0)
    src = rng.normal(size=(30, 3))
    R = to_arkit()
    s, got_R, t = fit_similarity(src, 2.5 * src @ R.T + [1.0, 2.0, 3.0])
    assert s == pytest.approx(2.5) and np.allclose(got_R, R) and np.allclose(t, [1.0, 2.0, 3.0])
    mirrored = src * [1.0, 1.0, -1.0]
    s, got_R, _ = fit_similarity(src, mirrored)
    assert np.linalg.det(got_R) == pytest.approx(1.0)                       # never a reflection
    assert fit_similarity(src[:2], src[:2]) is None
    line = np.outer(np.linspace(0, 1, 10), [1.0, 2.0, 3.0])
    assert fit_similarity(line, line) is None
    assert fit_tracking(line, line) is None
