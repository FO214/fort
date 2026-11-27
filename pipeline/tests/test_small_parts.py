"""The small pieces: reading scans, features, matching, geometry, the splat
preparation, the preview picture, and the Modal wrapper."""
from __future__ import annotations

import base64
import importlib
import json
import math
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from fortmap import geometry
from fortmap.features import FeatureSet, extract_all, get_backend, to_unit_float
from fortmap.pairs import loop_pairs, match_descriptors, sequential_pairs
from fortmap.preview import draw_preview
from fortmap.scan import ScanError, load_scan
from fortmap.serve import decode_image
from fortmap.sfm import SfmResult
from fortmap.splat import SplatUnavailable, prepare_splat_inputs, train_splat, write_ply

from . import synthetic
from .conftest import Built

PIPELINE = Path(__file__).resolve().parents[1]


def textured(seed: int, size: tuple[int, int] = (360, 640)) -> np.ndarray:
    """A picture with plenty for SIFT to find: random shapes on noise."""
    rng = np.random.default_rng(seed)
    img = cv2.GaussianBlur(rng.integers(60, 200, (*size, 3), dtype=np.uint8), (0, 0), 2)
    for _ in range(120):
        x, y = int(rng.integers(0, size[1])), int(rng.integers(0, size[0]))
        colour = tuple(int(c) for c in rng.integers(0, 255, 3))
        cv2.rectangle(img, (x, y), (x + int(rng.integers(8, 60)), y + int(rng.integers(8, 60))), colour, -1)
    return img


# ------------------------------------------------------------------ scans

def write_frames_scan(folder: Path, count: int, size: tuple[int, int] = (360, 640), with_scan_json: bool = True) -> None:
    (folder / "frames").mkdir(parents=True)
    frames = []
    for i in range(count):
        cv2.imwrite(str(folder / "frames" / f"{i:06d}.jpg"), textured(i, size))
        frames.append({"file": f"frames/{i:06d}.jpg", "t": i / 3, "g": [0.0, 2.0, 0.0], "steps": i})
    (folder / "frames.json").write_text(json.dumps({"fps": 3, "fov_h_deg": 68, "frames": frames}))
    if with_scan_json:
        (folder / "scan.json").write_text(json.dumps({"version": 1, "name": "Tiny", "phone_height_m": 1.2, "clips": []}))


def test_frames_layout_is_read_and_capped(tmp_path: Path) -> None:
    write_frames_scan(tmp_path / "scan", 24)
    scan = load_scan(tmp_path / "scan", tmp_path / "work", max_frames=12)
    assert len(scan.frames) == 12 and scan.name == "Tiny" and scan.phone_height_m == 1.2 and scan.fov_h_deg == 68.0
    assert scan.frames[0].t == 0 and scan.frames[-1].steps == 23           # first and last frame are kept
    assert scan.frames[0].g == (0.0, 1.0, 0.0)                             # gravity is normalised
    assert all(f.path.is_file() for f in scan.frames)


def test_large_frames_are_shrunk_and_bare_file_names_accepted(tmp_path: Path) -> None:
    write_frames_scan(tmp_path / "scan", 10, size=(1080, 1920), with_scan_json=False)
    meta = json.loads((tmp_path / "scan" / "frames.json").read_text())
    for f in meta["frames"]:
        f["file"] = f["file"].split("/")[1]                                # "000000.jpg" instead of "frames/000000.jpg"
        del f["g"], f["steps"]
    (tmp_path / "scan" / "frames.json").write_text(json.dumps(meta))
    scan = load_scan(tmp_path / "scan", tmp_path / "work", max_side=960)
    assert (scan.width, scan.height) == (960, 540)
    assert cv2.imread(str(scan.frames[0].path)).shape[:2] == (540, 960)
    assert scan.gravity() is None and scan.frames[0].steps is None
    assert scan.phone_height_m == 1.35 and not scan.phone_height_given    # no scan.json: the default height


def test_unusable_scans_are_refused(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(ScanError, match="neither clips"):
        load_scan(tmp_path / "empty", tmp_path / "w1")
    write_frames_scan(tmp_path / "few", 4)
    with pytest.raises(ScanError, match="at least 10"):
        load_scan(tmp_path / "few", tmp_path / "w2")
    write_frames_scan(tmp_path / "gone", 12)
    (tmp_path / "gone" / "frames" / "000005.jpg").unlink()
    with pytest.raises(ScanError, match="cannot read frame"):
        load_scan(tmp_path / "gone", tmp_path / "w3")
    (tmp_path / "clip").mkdir()
    (tmp_path / "clip" / "scan.json").write_text(json.dumps({"clips": [{"file": "clip-000.mp4", "log": "clip-000.json"}]}))
    with pytest.raises(ScanError, match="missing"):
        load_scan(tmp_path / "clip", tmp_path / "w4")
    (tmp_path / "clip" / "clip-000.mp4").write_bytes(b"this is not a video")
    with pytest.raises(ScanError, match="could not decode"):
        load_scan(tmp_path / "clip", tmp_path / "w5")


# -------------------------------------------------------------- features

def test_sift_features_and_their_storage(tmp_path: Path) -> None:
    paths = []
    for i in range(3):
        paths.append(tmp_path / f"{i}.jpg")
        cv2.imwrite(str(paths[-1]), textured(i))
    feats = extract_all(paths, get_backend("sift"), max_features=500, workers=2)
    assert feats.backend == "sift" and len(feats.keypoints) == 3
    for kp, desc in zip(feats.keypoints, feats.descriptors):
        assert 200 < len(kp) <= 520 and desc.shape == (len(kp), 128) and desc.dtype == np.uint8
        assert kp.dtype == np.float32 and kp.min() >= 0.5 and kp[:, 0].max() <= 640.5 and kp[:, 1].max() <= 360.5
        assert np.allclose(np.linalg.norm(to_unit_float(desc), axis=1), 1.0, atol=1e-5)
    feats.save(tmp_path / "f.npz")
    again = FeatureSet.load(tmp_path / "f.npz")
    assert all((a == b).all() for a, b in zip(again.descriptors, feats.descriptors))
    assert all((a == b).all() for a, b in zip(again.keypoints, feats.keypoints))
    with pytest.raises(ValueError):
        get_backend("superpoint")


def test_matching_finds_the_same_picture_shifted() -> None:
    backend = get_backend()
    a = cv2.cvtColor(textured(7, (400, 700)), cv2.COLOR_BGR2GRAY)
    kp1, d1 = backend.extract(a[:, :600], 1500)
    kp2, d2 = backend.extract(a[:, 60:], 1500)                             # the same scene, 60 px to the left
    m = match_descriptors(to_unit_float(d1), to_unit_float(d2))
    assert len(m) > 150
    shift = kp1[m[:, 0]] - kp2[m[:, 1]]
    assert np.mean(np.linalg.norm(shift - [60.0, 0.0], axis=1) < 1.5) > 0.95
    assert len(np.unique(m[:, 1])) == len(m)                               # one-to-one
    _, other = backend.extract(cv2.cvtColor(textured(8, (400, 700)), cv2.COLOR_BGR2GRAY), 1500)
    assert len(match_descriptors(to_unit_float(d1), to_unit_float(other))) < 0.1 * len(m)
    assert match_descriptors(to_unit_float(d1[:1]), to_unit_float(d2)).shape == (0, 2)


def test_pair_selection() -> None:
    assert sequential_pairs(4, 2) == [(0, 1), (0, 2), (1, 2), (1, 3), (2, 3)]
    backend = get_backend()
    scenes = [cv2.cvtColor(textured(s, (300, 520)), cv2.COLOR_BGR2GRAY) for s in (1, 2, 3, 4, 5, 6, 7, 8)]
    # Twenty frames: eight places, then places 0 and 1 again much later.
    order = [0, 1, 2, 3, 4, 5, 6, 7, 2, 3, 4, 5, 6, 7, 2, 3, 4, 5, 0, 1]
    descs = [backend.extract(scenes[s][:, (i % 3) * 8:(i % 3) * 8 + 480], 400)[1] for i, s in enumerate(order)]
    loops = loop_pairs(descs, gap=5, top_k=2)
    assert all(j - i > 5 for i, j in loops)
    assert (0, 18) in loops and (1, 19) in loops                           # the revisit is found
    assert loop_pairs(descs[:5], gap=5) == []


# -------------------------------------------------------------- geometry

def test_geometry_helpers() -> None:
    square = [(0, 0, 4, 0), (4, 0, 4, 4), (4, 4, 0, 4), (0, 4, 0, 0)]
    hole = [(1, 1, 2, 1), (2, 1, 2, 2), (2, 2, 1, 2), (1, 2, 1, 1)]
    pts = np.array([[3.0, 3.0], [1.5, 1.5], [5.0, 2.0], [-1.0, -1.0], [0.5, 3.9]])
    assert geometry.inside_walls(pts, square).tolist() == [True, True, False, False, True]
    assert geometry.inside_walls(pts, square + hole).tolist() == [True, False, False, False, True]
    assert geometry.distance_to_walls(pts, square) == pytest.approx([1.0, 1.5, 1.0, math.sqrt(2), 0.1])
    assert geometry.distance_to_walls(pts[:1], []).tolist() == [math.inf]
    assert geometry.ray_hit_distance(np.array([1.0, 3.0]), np.array([1.0, 0.0]), square) == pytest.approx(3.0)
    assert geometry.ray_hit_distance(np.array([1.5, 3.0]), np.array([0.0, -1.0]), square + hole) == pytest.approx(1.0)
    assert geometry.ray_hit_distance(np.array([5.0, 5.0]), np.array([1.0, 0.0]), square) == math.inf
    ccw = np.array([[0, 0], [4, 0], [4, 4], [0, 4]], dtype=float)
    assert geometry.polygon_area(ccw) == 16.0 and geometry.polygon_area(ccw[::-1]) == -16.0


# ----------------------------------------------------------------- splat

def test_splat_inputs_from_a_made_up_model() -> None:
    scene = synthetic.two_rooms()
    n = len(scene.lev.registered)
    scene.lev.registered[3] = False                                        # one frame was never placed
    inputs = prepare_splat_inputs(scene.lev, scene.sfm, [Path(f"{i:06d}.jpg") for i in range(n)])
    assert len(inputs.image_paths) == n - 1 and Path("000003.jpg") not in inputs.image_paths
    assert inputs.viewmats.shape == (n - 1, 4, 4) and inputs.Ks.shape == (n - 1, 3, 3)
    assert inputs.viewmats.dtype == np.float32 and inputs.points.dtype == np.float32
    assert (inputs.width, inputs.height) == (960, 540) and inputs.Ks[0, 0, 2] == 480.0
    # A view matrix takes its own camera position to the origin.
    centre = np.append(scene.lev.centres[0], 1.0)
    assert np.allclose(inputs.viewmats[0] @ centre, [0, 0, 0, 1], atol=1e-5)
    assert len(inputs.points) == len(inputs.colors) == len(inputs.scales) > 1000
    assert inputs.colors.min() >= 0.0 and inputs.colors.max() <= 1.0 and (inputs.scales > 0).all()
    with pytest.raises(ValueError):
        prepare_splat_inputs(scene.lev, scene.sfm, [Path("a.jpg")])


def test_splat_cameras_reproject_the_real_model(house: Built) -> None:
    """With the real reconstruction: push each 3D point through the cameras
    handed to gsplat and it must land on the keypoint that observed it. This
    pins down the camera convention (world-to-camera, x right, y down)."""
    sfm = SfmResult.load(house.result.work_dir / "sfm.npz")
    feats = FeatureSet.load(house.result.work_dir / "features.npz")
    images = sorted((house.result.work_dir / "images").glob("*.jpg"))
    inputs = prepare_splat_inputs(house.lev, sfm, images)
    placed = np.flatnonzero(house.lev.registered)
    rng = np.random.default_rng(0)
    errors = []
    for k in rng.choice(len(placed), 12, replace=False):
        frame = placed[k]
        obs = np.flatnonzero(sfm.obs_frame == frame)[:400]
        world = np.column_stack([house.lev.points[sfm.obs_point[obs]], np.ones(len(obs))])
        cam = (inputs.viewmats[k] @ world.T)[:3]
        assert (cam[2] > 0).all()                                          # in front of the camera
        pix = (inputs.Ks[k] @ (cam / cam[2])).T[:, :2]
        errors.append(np.linalg.norm(pix - feats.keypoints[frame][sfm.obs_keypoint[obs]], axis=1))
        assert inputs.image_paths[k] == images[frame]
    assert np.median(np.concatenate(errors)) < 1.0                         # pixels
    assert inputs.colors.std() > 0.05                                      # real colours came through


def test_ply_writer(tmp_path: Path) -> None:
    n = 5
    rng = np.random.default_rng(0)
    means, scales, quats = rng.normal(size=(n, 3)), rng.normal(size=(n, 3)), rng.normal(size=(n, 4))
    write_ply(tmp_path / "s.ply", means, scales, quats, rng.normal(size=n), rng.normal(size=(n, 3)))
    raw = (tmp_path / "s.ply").read_bytes()
    header, _, body = raw.partition(b"end_header\n")
    lines = header.decode().splitlines()
    assert lines[:3] == ["ply", "format binary_little_endian 1.0", "element vertex 5"]
    props = [ln.split()[-1] for ln in lines if ln.startswith("property float")]
    assert props == ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
                     "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    table = np.frombuffer(body, "<f4").reshape(n, len(props))
    assert np.allclose(table[:, :3], means, atol=1e-6) and np.allclose(table[:, 13:], quats, atol=1e-6)
    assert np.allclose(table[:, 3:6], 0.0) and np.allclose(table[:, 10:13], scales, atol=1e-6)


def test_splat_training_refuses_cleanly_without_a_gpu(tmp_path: Path) -> None:
    scene = synthetic.two_rooms()
    inputs = prepare_splat_inputs(scene.lev, scene.sfm, [Path(f"{i}.jpg") for i in range(len(scene.lev.registered))])
    with pytest.raises(SplatUnavailable, match="torch and gsplat|CUDA GPU"):
        train_splat(inputs, tmp_path / "splat.ply")
    assert not (tmp_path / "splat.ply").exists()


# ----------------------------------------------- preview, service, modal

def test_preview_of_a_hand_written_map(tmp_path: Path) -> None:
    m = synthetic.thick_wall_map()
    draw_preview(m, tmp_path / "p.png")
    img = cv2.imread(str(tmp_path / "p.png"))
    assert img is not None
    h, w = img.shape[:2]
    assert w / h == pytest.approx((8.4 + 1.2) / (3.0 + 1.2), rel=0.02)   # the building plus a margin all round
    scale = w / 9.6

    def pixel(x: float, y: float) -> np.ndarray:
        return img[int(round((3.6 - y) * scale)), int(round((x + 0.6) * scale))].astype(int)

    assert pixel(2.0, 2.4).sum() > 600 and pixel(6.5, 0.6).sum() > 600                # floor is light
    assert pixel(0.0, 1.5).sum() < 250 and pixel(4.0, 2.5).sum() < 250                # walls are dark
    assert abs(pixel(2.0, 2.4) - pixel(-0.4, 1.5)).sum() > 20                         # floor differs from outside
    assert abs(pixel(4.2, 2.5) - pixel(-0.4, 1.5)).sum() < 10                         # inside the thick wall is "outside"
    start = pixel(1.0, 1.5)
    assert start[1] > start[0] and start[1] > start[2]                                 # the start is marked in green


def test_decode_image() -> None:
    ok, jpeg = cv2.imencode(".jpg", textured(3, (90, 160)))
    assert ok
    b64 = base64.b64encode(jpeg.tobytes()).decode()
    assert decode_image(b64).shape == (90, 160, 3)
    assert decode_image("data:image/jpeg;base64," + b64).shape == (90, 160, 3)
    assert decode_image("") is None and decode_image("@@@") is None
    assert decode_image(base64.b64encode(b"plain text").decode()) is None
    assert decode_image("A" * 6_000_000) is None                           # too big to be a 640 px frame


def test_modal_wrapper_imports_and_matches_the_tested_versions() -> None:
    sys.path.insert(0, str(PIPELINE))
    try:
        modal_app = importlib.import_module("modal_app")
    finally:
        sys.path.remove(str(PIPELINE))
    assert modal_app.app.name == "fortirl-maps"
    for name in ("process_scan", "train_splat", "localize"):
        assert hasattr(modal_app, name)
    pinned = dict(re.match(r"([A-Za-z0-9_.-]+)==(.+)", line.strip()).groups()
                  for line in (PIPELINE / "requirements.txt").read_text().splitlines() if "==" in line)
    for spec in modal_app.PACKAGES:
        name, version = spec.split("==")
        assert pinned[name] == version, f"{name} is {version} in modal_app.py but {pinned.get(name)} in requirements.txt"
