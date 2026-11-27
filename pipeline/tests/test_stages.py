"""Single stages on hand-built scenes: quick, and no COLMAP involved."""
from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from fortmap.floorplan import build_floorplan
from fortmap.geometry import distance_to_walls, inside_walls
from fortmap.level import dominant_angle, find_floor, level
from fortmap.mapfile import build_map
from fortmap.navgraph import MAX_NODES, build_layout
from fortmap.server_rules import MapData, segments_cross
from fortmap.sfm import SfmError, drop_strays, drop_wild_frames, path_breaks, require_sound
from fortmap.validate import MapInvalid, require_valid, validate_map
from fortmap.walkers import walk

from . import synthetic


# ---------------------------------------------------------------- level

def check_levelled(lev, scale: float, height: float) -> None:
    assert lev.scale == pytest.approx(1.0 / scale, rel=0.02)
    assert np.median(lev.centres[:, 2]) == pytest.approx(height, abs=0.03)
    assert np.linalg.det(lev.transform[:3, :3]) > 0                      # a rotation and a scale: never a mirror
    # The room's walls ended up along the axes: seen from above, the points
    # span 6 x 4 m (long side along x) and their corner sits near the origin.
    wall = lev.points[(lev.points[:, 2] > 0.3) & (lev.points[:, 2] < 1.9)]
    lo, hi = np.percentile(wall[:, :2], [0.5, 99.5], axis=0)
    assert hi - lo == pytest.approx([6.0, 4.0], abs=0.15)
    assert lo == pytest.approx([0.0, 0.0], abs=0.15)
    # Cameras that were level stay level: their "down" is the map's -z.
    assert np.median(lev.R_wc[:, 2, 1]) < -0.97


def test_level_finds_up_floor_and_scale() -> None:
    sfm, scan, height = synthetic.room_model()
    lev = level(sfm, scan)
    check_levelled(lev, 0.37, height)
    assert lev.scale_source == "phone_height" and lev.scale_confidence >= 0.8
    assert lev.up_source == "gravity+camera_plane"
    assert lev.step_ratio == pytest.approx(1.0, abs=0.12)
    floor = lev.points[np.abs(lev.points[:, 2]) < 0.05]
    assert len(floor) >= 1400                                            # the floor points landed at z = 0


def test_level_without_gravity_uses_the_cameras() -> None:
    sfm, scan, height = synthetic.room_model(with_gravity=False)
    lev = level(sfm, scan)
    check_levelled(lev, 0.37, height)
    assert lev.up_source.startswith("camera_axes")


def test_level_with_phone_held_upside_down() -> None:
    # The picture's "down" now points at the ceiling; gravity sets it right.
    sfm, scan, height = synthetic.room_model(upside_down=True, tilt_deg=140.0)
    lev = level(sfm, scan)
    assert lev.scale == pytest.approx(1.0 / 0.37, rel=0.02)
    assert np.median(lev.centres[:, 2]) == pytest.approx(height, abs=0.03)
    assert np.median(lev.R_wc[:, 2, 1]) > 0.97                           # cameras really are upside down
    assert np.linalg.det(lev.transform[:3, :3]) > 0


def test_level_with_a_bare_floor_uses_the_foot_of_the_walls() -> None:
    sfm, scan, height = synthetic.room_model(floor_points=False)
    lev = level(sfm, scan)
    assert lev.scale == pytest.approx(1.0 / 0.37, rel=0.04)
    assert lev.scale_source == "phone_height"
    assert lev.floor_strength < 2.0 and lev.scale_confidence < 0.8


def test_level_falls_back_to_steps_when_there_is_no_floor_to_find() -> None:
    # Nothing was seen below knee height, so the "floor" found is 0.6 m too
    # high and the map would come out nearly twice life size. The step count
    # disagrees strongly, and with no clear floor layer it wins.
    sfm, scan, _ = synthetic.room_model(floor_points=False, wall_from_m=0.6)
    lev = level(sfm, scan)
    assert lev.scale_source == "steps" and lev.scale_confidence <= 0.4
    assert lev.scale == pytest.approx(1.0 / 0.37, rel=0.12)


def test_level_keeps_a_clear_floor_even_if_steps_disagree() -> None:
    sfm, scan, height = synthetic.room_model(step_m=0.35)                # the pedometer counted double
    lev = level(sfm, scan)
    assert lev.scale_source == "phone_height"
    assert lev.scale == pytest.approx(1.0 / 0.37, rel=0.02)
    assert lev.scale_confidence < 0.6
    assert lev.step_ratio == pytest.approx(0.5, abs=0.08)


def test_find_floor() -> None:
    rng = np.random.default_rng(1)
    walls = rng.uniform(-1.2, 1.3, 20000)                                # walls: every height down to the floor
    floor = rng.normal(1.3, 0.004, 3000)
    stray = rng.uniform(1.4, 3.0, 40)                                    # a few bad points underground
    depth, strength = find_floor(np.concatenate([walls, floor, stray]))
    assert depth == pytest.approx(1.3, abs=0.01) and strength > 3
    depth, strength = find_floor(np.concatenate([walls, stray]))
    assert depth == pytest.approx(1.3, abs=0.06) and strength < 2
    assert find_floor(rng.uniform(0, 1, 50)) == (None, 0.0)


@pytest.mark.parametrize("angle", [0.0, 17.0, 44.0, 71.5])
def test_dominant_angle(angle: float) -> None:
    rng = np.random.default_rng(2)
    t = rng.random(4000)
    box = np.concatenate([np.column_stack([8 * t, np.zeros(4000)]), np.column_stack([8 * t, np.full(4000, 5.0)]),
                          np.column_stack([np.zeros(4000), 5 * t]), np.column_stack([np.full(4000, 8.0), 5 * t])])
    box += rng.normal(0, 0.01, box.shape)
    a = math.radians(angle)
    turned = box @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
    found = math.degrees(dominant_angle(turned))
    assert min(abs(found - angle), abs(found - angle + 90), abs(found - angle - 90)) < 0.2


def test_path_breaks_spots_a_reconstruction_that_came_apart() -> None:
    sfm, _, _ = synthetic.room_model()
    assert path_breaks(sfm) == []
    require_sound(sfm)
    broken = copy.deepcopy(sfm)
    broken.centres[30:40] *= 12.0                                        # a stretch placed at the wrong size
    assert len(path_breaks(broken)) >= 8
    with pytest.raises(SfmError, match="came apart"):
        require_sound(broken)


def test_a_few_wildly_placed_frames_are_dropped() -> None:
    sfm, _, _ = synthetic.room_model()
    assert drop_wild_frames(sfm) is sfm                                  # nothing wild: nothing changes
    spiked = copy.deepcopy(sfm)
    spiked.centres[20] += [3.0, -2.0, 1.0]                               # one frame flung away
    spiked.centres[41:43] += [0.0, 4.0, 0.0]                             # and two together
    spiked.obs_frame[:300] = np.tile([20, 41, 0], 100)                   # some of what they "saw"
    cleaned = drop_wild_frames(spiked)
    assert np.flatnonzero(~cleaned.registered).tolist() == [20, 41, 42]
    assert not np.isin(cleaned.obs_frame, [20, 41, 42]).any()
    assert len(cleaned.obs_frame) == len(cleaned.obs_point) == len(cleaned.obs_keypoint) == len(spiked.obs_frame) - 200
    assert path_breaks(cleaned) == []
    require_sound(cleaned)


def test_frames_either_side_of_a_lurch_are_left_out() -> None:
    """Four frames placed too far along the walk, the first of them several
    steps from the frame before it, then sliding back. No frame is far from
    its neighbours on both sides, and they all share plenty of points, so
    only the one impossible step shows it."""
    sfm, _, _ = synthetic.room_model()
    n = len(sfm.registered)
    sfm.obs_point = np.tile(np.arange(40), n)                               # every frame sees the same forty points:
    sfm.obs_frame = np.repeat(np.arange(n), 40)                             # plenty, and all shared with the next frame
    sfm.obs_keypoint = np.zeros(40 * n, np.int64)
    assert drop_strays(sfm)[1] == []
    step = sfm.centres[1] - sfm.centres[0]                                  # one ordinary step along the walk
    lurched = copy.deepcopy(sfm)
    for frame, steps in ((8, 6.0), (9, 6.0), (10, 4.0), (11, 1.5)):
        lurched.centres[frame] += steps * step
    cleaned, strays = drop_strays(lurched)
    assert strays == list(range(1, 15))                                     # two seconds either side of the lurch
    assert not cleaned.registered[1:15].any() and cleaned.registered[15:].all() and cleaned.registered[0]
    assert not np.isin(cleaned.obs_frame, strays).any()


# ------------------------------------------------- floor plan, graph, map

@pytest.fixture(scope="module")
def two_rooms():
    scene = synthetic.two_rooms()
    plan = build_floorplan(scene.lev, scene.sfm)
    layout = build_layout(plan)
    m = build_map("m_two", "Two rooms", plan, layout, scene.lev, 1.35, len(scene.lev.registered), 1234)
    return scene, plan, layout, m


def test_floorplan_traces_the_rooms(two_rooms) -> None:
    _, plan, _, _ = two_rooms
    assert 19.0 <= plan.area_m2 <= 24.0                                  # two rooms of 4 x 3 m, less the wall margins
    # Every true wall has a traced wall right beside it, and nothing was
    # traced far from a true wall.
    t = np.linspace(0, 1, 60)[:, None]
    for x1, y1, x2, y2 in synthetic.WALLS:
        samples = np.array([x1, y1]) + t * np.array([x2 - x1, y2 - y1])
        assert distance_to_walls(samples, plan.walls).max() <= 0.25
    ends = np.asarray(plan.walls).reshape(-1, 2)
    assert distance_to_walls(ends, synthetic.WALLS).max() <= 0.25
    # Both rooms are walkable and the wall between them is not.
    assert inside_walls(np.array([[2.0, 1.5], [6.0, 1.5], [4.0, 1.5]]), plan.walls).all()
    assert not inside_walls(np.array([[4.0, 0.5], [4.0, 2.6], [-0.5, 1.5], [9.0, 1.0]]), plan.walls).any()


def test_floorplan_finds_the_door(two_rooms) -> None:
    _, plan, _, _ = two_rooms
    assert len(plan.doors) == 1
    x1, y1, x2, y2 = plan.doors[0]
    assert math.hypot(0.5 * (x1 + x2) - 4.0, 0.5 * (y1 + y2) - 1.5) < 0.2
    assert 0.6 <= math.hypot(x2 - x1, y2 - y1) <= 1.1
    assert abs(x1 - x2) < 0.05                                           # it lies in the wall, which runs along y


def test_graph_spawns_start_and_helicopter(two_rooms) -> None:
    scene, plan, layout, _ = two_rooms
    assert 4 <= len(layout.nodes) <= MAX_NODES
    assert layout.start == pytest.approx(tuple(scene.lev.centres[0, :2]), abs=1e-3)
    # No node in the doorway itself, one a good step to either side of it,
    # and an edge straight through joining those two.
    assert not any(math.dist(p, (4.0, 1.5)) < 0.5 for p in layout.nodes.values())
    west = [k for k, p in layout.nodes.items() if math.dist(p, (3.15, 1.5)) < 0.25]
    east = [k for k, p in layout.nodes.items() if math.dist(p, (4.85, 1.5)) < 0.25]
    assert len(west) == 1 and len(east) == 1
    assert (west[0], east[0]) in layout.edges or (east[0], west[0]) in layout.edges
    # The helicopter is in the far room, as far from the start as it gets.
    assert layout.helicopter[0] > 6.0
    assert 3 <= len(layout.spawn_points) <= 6                                          # about one per 5 m2
    assert distance_to_walls(np.array(layout.spawn_points), plan.walls).min() >= 0.6
    spread = np.array(layout.spawn_points)
    assert (spread[:, 0] < 4).any() and (spread[:, 0] > 4).any()                      # both rooms get some


def test_map_is_valid_and_routes_use_the_door(two_rooms) -> None:
    _, _, _, m = two_rooms
    report = require_valid(m, walkers=200, seed=5)
    assert report.walkers.arrived == 200 and report.walkers.wall_crossings == 0
    nav = MapData.from_dict(m).nav
    assert not nav.clear((2.0, 0.6), (6.0, 0.6))                                       # the dividing wall is in the way
    arrived, crossings, trail = walk(nav, (2.0, 0.6), (6.0, 0.6))
    assert arrived and crossings == 0
    steps = list(zip(trail[:-1], trail[1:]))
    assert any(segments_cross(p, q, synthetic.DOOR[:2], synthetic.DOOR[2:]) for p, q in steps)
    assert not any(segments_cross(p, q, w[:2], w[2:]) for p, q in steps for w in synthetic.WALLS)


# ------------------------------------------------------------ validation

def problems(bad: dict, **kwargs) -> str:
    report = validate_map(bad, **kwargs)
    assert not report.ok
    return "; ".join(report.problems)


def changed(m: dict, **changes) -> dict:
    out = copy.deepcopy(m)
    out.update(changes)
    return out


def test_a_good_hand_written_map_is_accepted() -> None:
    report = validate_map(synthetic.thick_wall_map(), walkers=300, seed=3)
    assert report.ok, report.problems
    assert report.walkers.walkers == 300 and report.walkers.arrived == 300 and report.walkers.wall_crossings == 0


def test_validation_refuses_broken_maps() -> None:
    m = synthetic.thick_wall_map()

    # An edge straight through the dividing wall: the server's loader refuses it.
    through = copy.deepcopy(m)
    through["graph"]["nodes"].update({"a": [2.0, 0.5], "b": [6.0, 0.5]})
    through["graph"]["edges"].append(["a", "b"])
    assert "runs through a wall" in problems(through)

    grazing = copy.deepcopy(m)                           # allowed by the server (it only touches), refused by us
    grazing["graph"]["nodes"].update({"a": [3.0, 1.05], "b": [5.0, 1.05]})
    grazing["graph"]["edges"] += [["a", "b"], ["a", "w"], ["b", "e"]]
    assert "touches a wall" in problems(grazing)

    cut = copy.deepcopy(m)
    cut["graph"]["edges"].remove(["wd", "ed"])
    assert "not connected" in problems(cut)

    assert "start is not in walkable space" in problems(changed(m, start=[-3.0, 1.0]))
    assert "start is not in walkable space" in problems(changed(m, start=[4.2, 2.5]))            # inside the thick wall
    assert "helicopter is not in walkable space" in problems(changed(m, helicopter={**m["helicopter"], "x": 4.2, "y": 0.5}))
    assert "spawn point 0 is not in walkable space" in problems(changed(m, spawn_points=[[20.0, 20.0]] + m["spawn_points"]))
    assert "no spawn points" in problems(changed(m, spawn_points=[]))
    assert "origin must be null" in problems(changed(m, origin=[43.0, -81.0]))
    assert "hidden" in problems(changed(m, spawn={"mode": "points", "min_m": 6, "max_m": 14}))
    assert "kind" in problems(changed(m, kind="building"))
    assert "also listed as a wall" in problems(changed(m, doors=[m["walls"][0]]))
    assert "wall 0" in problems(changed(m, walls=[[0, 0, float("nan"), 1]] + m["walls"][1:]))
    assert "no walls" in problems(changed(m, walls=[]))
    assert "no route graph" in problems(changed(m, graph={"nodes": {}, "edges": []}))
    assert "stats.scale_source" in problems(changed(m, stats={k: v for k, v in m["stats"].items() if k != "scale_source"}))
    assert "loc.db" in problems(changed(m, loc={}))

    crowded = copy.deepcopy(m)
    for i in range(MAX_NODES):
        crowded["graph"]["nodes"][f"x{i}"] = [1.0 + 0.01 * i, 1.5]
        crowded["graph"]["edges"].append([f"x{i}", "w"])
    assert "the limit is 160" in problems(crowded)
    with pytest.raises(MapInvalid):
        require_valid(changed(m, origin=[1.0, 2.0]))


def test_validation_notices_a_spawn_point_that_sees_no_node() -> None:
    # Tucked into the corner beside the dividing wall, with only the far
    # room's nodes left: no straight line reaches any of them.
    m = synthetic.thick_wall_map()
    m["graph"] = {"nodes": {"ed": [5.0, 1.5], "e": [6.4, 1.5]}, "edges": [["ed", "e"]]}
    m["start"] = [5.0, 1.5]
    m["spawn_points"] = [[3.6, 0.4]]
    assert "spawn point 0 cannot reach any route node" in problems(m)


def test_validation_catches_walkers_walking_through_walls() -> None:
    # A single node, in the doorway. Every static rule passes. But by the
    # server's steering rules a walker that gets near the node it shares with
    # its target heads straight for the target, and for a target round the
    # corner of the doorway that line goes through the wall. Only the trial
    # walk shows it.
    m = synthetic.thick_wall_map()
    m["graph"] = {"nodes": {"d": [4.2, 1.5]}, "edges": []}
    m["spawn_points"] = [[6.5, 1.5], [2.0, 1.5]]
    report = validate_map(m, walkers=200, seed=1)
    assert not report.ok
    assert report.walkers.wall_crossings > 0
    assert any("crossed a wall" in p for p in report.problems)
