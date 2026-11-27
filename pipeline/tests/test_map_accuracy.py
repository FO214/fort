"""The real pipeline on the synthetic scans, measured against ground truth.

Every bound below was set a little looser than what was measured on the
synthetic data (the measured numbers are in the README). They are regression
guards for this data, not promises about real phone video.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from fortmap.geometry import distance_to_walls, inside_walls
from fortmap.validate import validate_map
from tools import evaluate as ev

from .conftest import Built


# The share of a scan's frames that must end up placed, per building. Frames beside a weak place in the
# reconstruction are left out on purpose; the office walk has three such places.
PLACED = {"house": 0.88, "office": 0.75}


def test_nearly_every_frame_is_placed(built: Built) -> None:
    # Not every frame: the couple of seconds either side of a place where the reconstruction is not tied together
    # are left out on purpose (sfm.drop_strays), because frames there can be placed a metre out. One such place
    # costs about fifteen frames of three hundred.
    # Measured: house 0.95, office 0.82 (three such places in its walk, 57 frames).
    assert built.path["registered"] >= PLACED[built.name] * built.path["frames"]
    assert 250 <= built.path["frames"] <= 350


def test_camera_path_matches_truth(built: Built) -> None:
    # Bar asked for: median at most about 0.15 m. Measured: under 0.01 m.
    assert built.path["pose_rigid_median_m"] <= 0.03
    assert built.path["pose_rigid_p95_m"] <= 0.08
    assert built.path["heading_median_deg"] <= 0.5


def test_scale_from_phone_height(built: Built) -> None:
    # Bar asked for: within about 6 percent. Measured: well under 1 percent.
    assert built.path["scale_error"] <= 0.02
    assert built.path["height_error_m"] <= 0.03
    assert built.map["stats"]["scale_source"] == "phone_height"
    assert built.map["stats"]["scale_confidence"] >= 0.6


def test_map_is_not_mirrored(built: Built) -> None:
    # Fitting the camera path to the truth works; fitting its mirror image
    # does not. (A mirrored map would also turn every heading the wrong way,
    # which test_camera_path_matches_truth would catch.)
    assert built.path["pose_median_m"] < 0.05
    assert built.path["mirrored_fit_median_m"] > 1.0
    assert np.linalg.det(built.lev.transform[:3, :3]) > 0


def test_frame_is_metres_floor_at_zero_long_side_along_x(built: Built) -> None:
    cams = built.lev.centres[built.lev.registered]
    assert abs(float(np.median(cams[:, 2])) - built.truth["phone_height_m"]) <= 0.03
    walls = np.asarray(built.map["walls"])
    span_x = walls[:, [0, 2]].max() - walls[:, [0, 2]].min()
    span_y = walls[:, [1, 3]].max() - walls[:, [1, 3]].min()
    assert span_x > span_y
    # The dominant wall direction is axis-aligned: most wall length is
    # exactly horizontal or vertical.
    length = np.hypot(walls[:, 2] - walls[:, 0], walls[:, 3] - walls[:, 1])
    straight = (walls[:, 0] == walls[:, 2]) | (walls[:, 1] == walls[:, 3])
    # (The rest is mostly the diagonals where the map cuts off a corner nobody looked into.)
    assert length[straight].sum() >= 0.8 * length.sum()


def test_walls_agree_with_truth(built: Built) -> None:
    w = ev.wall_metrics(built.map, built.truth, built.align)
    # Most true wall has a generated wall within 0.25 m of it. (What is
    # missed is mostly corners nobody looked into, which the map cuts off.)
    assert w["true_wall_covered"] >= 0.80
    # Most generated wall lies along a true wall or round real furniture ...
    # (Measured 0.79 to 0.98 across builds. The rest is where the plan cuts across a corner nobody looked into.)
    assert w["generated_wall_explained"] >= 0.75
    # ... and most of it along a true wall alone.
    assert w["generated_wall_near_true_wall"] >= 0.70


def test_doors_are_found(built: Built) -> None:
    d = ev.door_metrics(built.map, built.truth, built.align)
    assert d["doors_found"] >= d["true_doors"] - 1
    # A false door or two can appear where two real doorways face each other across a narrow corridor: the gap
    # between their corners is door-sized. It puts an extra route node there and does no other harm.
    assert d["false_doors"] <= 2


def test_area_is_about_right(built: Built) -> None:
    rooms = built.truth["rooms"]
    outline = np.asarray(built.truth["outline"])
    footprint = float(np.ptp(outline[:, 0]) * np.ptp(outline[:, 1]))
    # Only what was seen is mapped: a room looked into from its doorway is mapped as far as the camera saw.
    assert 0.65 * footprint <= built.map["stats"]["area_m2"] <= footprint
    assert len(rooms) >= 5


def test_map_passes_the_servers_rules(built: Built) -> None:
    report = validate_map(built.map, walkers=300, seed=4242)
    assert report.ok, report.problems
    assert report.walkers.walkers == 300
    assert report.walkers.arrived == 300
    # These are 300 walkers the pipeline never tried the graph on. Now and then one clips the end of a wall by a few
    # centimetres going round a corner, as a zombie in the game would; more than one in 300 would mean a real fault.
    assert len(report.walkers.crossed_at) <= 1


def test_map_file_follows_the_contract(built: Built) -> None:
    m = json.loads((built.out_dir / "map.json").read_text())
    assert m == built.map
    assert set(m) == {"id", "name", "kind", "version", "origin", "rotation_deg", "start", "helicopter", "outline", "walls",
                      "doors", "labels", "graph", "spawn", "spawn_points", "loc", "stats"}
    assert m["kind"] == "scan" and m["version"] == 2 and m["origin"] is None and m["rotation_deg"] == 0
    assert m["helicopter"]["radius_m"] == 2.5 and m["helicopter"]["qr"] == "LOONIE:HELI"
    assert m["spawn"] == {"mode": "points", "min_m": 6, "max_m": 14, "hidden": True}
    assert m["loc"]["db"] == "loc.npz" and m["loc"]["scale"] == 1.0 and m["loc"]["cam_height_m"] == 1.35
    assert set(m["stats"]) == {"area_m2", "path_m", "frames", "points", "scale_source", "scale_confidence"}
    assert 1 <= len(m["graph"]["nodes"]) <= 160
    # The walk is measured along the frames that were kept, straight across any that were left out, so it comes
    # out a little short where a stretch was dropped (office: 9 percent).
    assert abs(m["stats"]["path_m"] - built.truth["path_length_m"]) <= 0.12 * built.truth["path_length_m"]


def test_spawn_points_start_and_helicopter(built: Built) -> None:
    m = built.map
    spawn = np.asarray(m["spawn_points"])
    area = m["stats"]["area_m2"]
    # About one per 5 square metres, where there is room 0.6 m from walls.
    assert area / 10 <= len(spawn) <= min(200, area / 4)
    assert inside_walls(spawn, m["walls"]).all()
    assert distance_to_walls(spawn, m["walls"]).min() >= 0.55
    # The start is where the scan began.
    first = built.lev.centres[np.flatnonzero(built.lev.registered)[0], :2]
    assert np.linalg.norm(np.asarray(m["start"]) - first) < 0.01
    # The helicopter is far from the start: at least half the building away.
    heli = np.array([m["helicopter"]["x"], m["helicopter"]["y"]])
    outline = np.asarray(built.truth["outline"])
    assert np.linalg.norm(heli - np.asarray(m["start"])) >= 0.5 * float(np.ptp(outline[:, 0]))


def test_routes_between_rooms_go_through_doors(built: Built) -> None:
    r = ev.route_metrics(built.map, built.truth, built.align)
    assert r["routes"] >= 20
    assert r["arrived"] == r["routes"]
    assert r["crossed_generated_wall"] == 0
    assert r["crossed_true_wall"] == 0            # never through a real wall either
    assert r["used_a_door"] == r["routes"]        # and always through a real doorway


def test_preview_is_a_picture_of_the_plan(built: Built) -> None:
    img = cv2.imread(str(built.out_dir / "preview.png"))
    assert img is not None and img.shape[0] > 200 and img.shape[1] > 200
    dark = (img.sum(axis=2) < 200).mean()         # walls are drawn dark
    assert 0.005 < dark < 0.3


def test_positioning_database_is_small_and_complete(built: Built) -> None:
    path = built.out_dir / "loc.npz"
    assert path.stat().st_size < 50e6
    with np.load(path) as z:
        n = len(z["xyz"])
        assert z["desc"].shape == (n, 128) and z["desc"].dtype == np.uint8
        assert z["xyz"].dtype == np.float32
        assert n == built.map["stats"]["points"] and n > 5000
        assert z["n_obs"].min() >= 3
        assert abs(float(z["focal_ratio"]) - built.truth["intrinsics"]["fx"] / built.truth["intrinsics"]["width"]) < 0.01
        assert float(z["floor_z"]) == 0.0
        assert len(z["kf_xyz"]) == built.path["registered"]
        assert len(z["pt_kf_ptr"]) == n + 1 and z["pt_kf_ptr"][-1] == len(z["pt_kf_idx"])
