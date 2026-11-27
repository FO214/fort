"""Measure a built map against the synthetic ground truth.

    python -m tools.evaluate            # from pipeline/, after the maps are built

prints the results table that the README quotes and writes
`data/results.json`. The same functions are what the tests assert on, so
the table and the tests cannot disagree.

The map frame and the truth frame differ by a rotation and a shift (the
pipeline chooses its own origin). `Alignment` recovers that from the scan's
camera positions and is then used to carry everything else across. The
"rigid" form uses no scaling at all, so any error in the map's scale shows
up as position error, as it would for a player.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from fortmap.geometry import distance_to_walls, inside_walls
from fortmap.level import Levelled
from fortmap.localize import Localizer
from fortmap.server_rules import MapData, segments_cross
from fortmap.walkers import walk

PIPELINE = Path(__file__).resolve().parents[1]
DATA = PIPELINE / "data"
BUILDINGS = ("house", "office")


@dataclass
class Alignment:
    """truth = (map - map_mean) * factor + truth_mean, with points as complex x + iy."""
    factor: complex               # rotation and scale from the map to the truth
    map_mean: complex
    truth_mean: complex

    @property
    def scale(self) -> float:
        return abs(self.factor)

    @property
    def rotation_deg(self) -> float:
        return math.degrees(math.atan2(self.factor.imag, self.factor.real))

    def rigid(self) -> "Alignment":
        return Alignment(self.factor / abs(self.factor), self.map_mean, self.truth_mean)

    def to_truth(self, xy: np.ndarray) -> np.ndarray:
        z = (xy[..., 0] + 1j * xy[..., 1] - self.map_mean) * self.factor + self.truth_mean
        return np.stack([z.real, z.imag], axis=-1)

    def to_map(self, xy: np.ndarray) -> np.ndarray:
        z = (xy[..., 0] + 1j * xy[..., 1] - self.truth_mean) / self.factor + self.map_mean
        return np.stack([z.real, z.imag], axis=-1)

    def heading_to_truth(self, heading_deg: float) -> float:
        return (heading_deg - self.rotation_deg) % 360.0


def fit(map_xy: np.ndarray, truth_xy: np.ndarray, mirrored: bool = False) -> tuple[Alignment, np.ndarray]:
    """Least-squares rotation, scale and shift from map to truth, and the
    leftover distance per point. With `mirrored`, the map is flipped first:
    a good fit that way round means the map is a mirror image."""
    a = map_xy[:, 0] + 1j * map_xy[:, 1]
    b = truth_xy[:, 0] + 1j * truth_xy[:, 1]
    if mirrored:
        a = np.conj(a)
    am, bm = a.mean(), b.mean()
    factor = ((b - bm) * np.conj(a - am)).sum() / (np.abs(a - am) ** 2).sum()
    return Alignment(complex(factor), complex(am), complex(bm)), np.abs((a - am) * factor + bm - b)


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def truth_poses_for(scan_layout: str, building_dir: Path, frame_times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """True camera positions (n, 3) and headings for the frames a pipeline
    run used, looked up by time: the pipeline may thin the frames it is
    given, and from clips it picks its own."""
    if scan_layout == "scan":
        poses = json.loads((building_dir / "truth.json").read_text())["frames"]
    else:
        poses = json.loads((building_dir / scan_layout / "track.json").read_text())["poses"]
    times = np.array([p["t"] for p in poses])
    idx = [int(np.argmin(np.abs(times - t))) for t in frame_times]
    return np.array([poses[i]["position"] for i in idx]), np.array([poses[i]["heading_deg"] for i in idx])


def camera_path_metrics(lev: Levelled, truth_xyz: np.ndarray, truth_heading: np.ndarray) -> dict[str, Any]:
    reg = lev.registered
    est = lev.centres[reg]
    sim, res = fit(est[:, :2], truth_xyz[reg, :2])
    rigid = sim.rigid()
    res_rigid = np.linalg.norm(rigid.to_truth(est[:, :2]) - truth_xyz[reg, :2], axis=1)
    _, res_mirror = fit(est[:, :2], truth_xyz[reg, :2], mirrored=True)
    forward = lev.R_wc[reg][:, :, 2]
    heading = np.degrees(np.arctan2(forward[:, 0], forward[:, 1]))
    heading_err = np.array([angle_diff(sim.heading_to_truth(h), t) for h, t in zip(heading, truth_heading[reg])])
    return {
        "alignment": sim,
        "registered": int(reg.sum()), "frames": int(len(reg)),
        "pose_median_m": float(np.median(res)), "pose_p95_m": float(np.percentile(res, 95)),
        "pose_rigid_median_m": float(np.median(res_rigid)), "pose_rigid_p95_m": float(np.percentile(res_rigid, 95)),
        "mirrored_fit_median_m": float(np.median(res_mirror)),
        "scale_error": float(abs(sim.scale - 1.0)),
        "height_error_m": float(abs(np.median(est[:, 2]) - np.median(truth_xyz[reg, 2]))),
        "heading_median_deg": float(np.median(heading_err)),
    }


def _sample_segments(segments: np.ndarray, step: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Points every `step` along each segment, and the length each stands for."""
    pts, weights = [], []
    for x1, y1, x2, y2 in segments:
        length = math.hypot(x2 - x1, y2 - y1)
        n = max(1, int(round(length / step)))
        t = (np.arange(n) + 0.5) / n
        pts.append(np.stack([x1 + (x2 - x1) * t, y1 + (y2 - y1) * t], axis=1))
        weights.append(np.full(n, length / n))
    return np.concatenate(pts), np.concatenate(weights)


def wall_metrics(m: dict[str, Any], truth: dict[str, Any], align: Alignment, tolerance: float = 0.25) -> dict[str, float]:
    """How well the generated walls and the true walls cover each other."""
    gen = np.asarray(m["walls"], dtype=np.float64)
    gen_truth = np.concatenate([align.to_truth(gen[:, :2]), align.to_truth(gen[:, 2:])], axis=1)
    true_walls = np.asarray(truth["walls"], dtype=np.float64)
    furniture_edges = np.array([e for x0, y0, x1, y1, _ in truth["furniture"]
                                for e in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0))]).reshape(-1, 4)

    pts, w = _sample_segments(true_walls)
    recall = float(w[distance_to_walls(pts, gen_truth) <= tolerance].sum() / w.sum())
    pts, w = _sample_segments(gen_truth)
    near_wall = distance_to_walls(pts, true_walls) <= tolerance
    near_furniture = distance_to_walls(pts, furniture_edges) <= tolerance if len(furniture_edges) else np.zeros(len(pts), bool)
    return {
        "true_wall_covered": recall,
        "generated_wall_explained": float(w[near_wall | near_furniture].sum() / w.sum()),
        "generated_wall_near_true_wall": float(w[near_wall].sum() / w.sum()),
        "generated_wall_m": float(w.sum()), "true_wall_m": float(sum(math.hypot(a[2] - a[0], a[3] - a[1]) for a in true_walls)),
    }


def door_metrics(m: dict[str, Any], truth: dict[str, Any], align: Alignment, tolerance: float = 0.5) -> dict[str, int]:
    gen = np.asarray(m["doors"], dtype=np.float64).reshape(-1, 4)
    gen_mid = align.to_truth(0.5 * (gen[:, :2] + gen[:, 2:])) if len(gen) else np.zeros((0, 2))
    true = np.asarray(truth["doors"], dtype=np.float64)
    true_mid = 0.5 * (true[:, :2] + true[:, 2:])
    found = sum(1 for t in true_mid if len(gen_mid) and np.linalg.norm(gen_mid - t, axis=1).min() <= tolerance)
    extra = sum(1 for g in gen_mid if np.linalg.norm(true_mid - g, axis=1).min() > tolerance)
    return {"true_doors": len(true), "doors_found": int(found), "false_doors": int(extra)}


def _trimmed(wall: tuple[float, ...], by: float) -> Optional[tuple[tuple[float, float], tuple[float, float]]]:
    """A wall segment shortened by `by` at both ends; None if nothing is left."""
    a, b = np.array(wall[:2]), np.array(wall[2:])
    length = float(np.linalg.norm(b - a))
    if length <= 2 * by:
        return None
    u = (b - a) / length
    p, q = a + by * u, b - by * u
    return (float(p[0]), float(p[1])), (float(q[0]), float(q[1]))


def route_metrics(m: dict[str, Any], truth: dict[str, Any], align: Alignment, jamb_tolerance: float = 0.15) -> dict[str, int]:
    """Walk between the middles of every pair of rooms with the server's
    steering. A good route arrives, crosses no generated wall, crosses no
    TRUE wall either, and so passes through at least one true doorway.

    The map is drawn on a 10 cm grid, so a generated doorway can be a cell
    wider than the real one and a walker can clip the very end of a true
    wall beside a door. The last `jamb_tolerance` metres of each true wall
    are therefore not counted; going through the body of a wall is."""
    nav = MapData.from_dict(m).nav
    rooms = [r for r in truth["rooms"] if r["kind"] == "room"]
    # One standing place per room: the walkable spot nearest its middle (the
    # middle itself may be under a table).
    centres = []
    for r in rooms:
        x0, y0, x1, y1 = r["rect"]
        grid = np.stack(np.meshgrid(np.arange(x0 + 0.4, x1 - 0.39, 0.1), np.arange(y0 + 0.4, y1 - 0.39, 0.1)), axis=2).reshape(-1, 2)
        on_map = align.to_map(grid)
        ok = inside_walls(on_map, m["walls"])
        ok[ok] = distance_to_walls(on_map[ok], m["walls"]) >= 0.35
        if not ok.any():
            raise ValueError(f"room {r['id']} has no walkable floor on the map")
        middle = np.array([0.5 * (x0 + x1), 0.5 * (y0 + y1)])
        centres.append(grid[ok][int(np.argmin(np.linalg.norm(grid[ok] - middle, axis=1)))])
    true_walls = [t for t in (_trimmed(tuple(w), jamb_tolerance) for w in truth["walls"]) if t is not None]
    true_doors = [tuple(d) for d in truth["doors"]]
    out = {"routes": 0, "arrived": 0, "crossed_generated_wall": 0, "crossed_true_wall": 0, "used_a_door": 0}
    for i in range(len(rooms)):
        for j in range(len(rooms)):
            if i == j:
                continue
            a = tuple(float(v) for v in align.to_map(centres[i]))
            b = tuple(float(v) for v in align.to_map(centres[j]))
            arrived, crossings, trail = walk(nav, a, b)
            path = align.to_truth(np.array(trail))
            steps = list(zip(path[:-1], path[1:]))
            through_wall = any(segments_cross(tuple(p), tuple(q), a, b) for p, q in steps for a, b in true_walls)
            through_door = any(segments_cross(tuple(p), tuple(q), d[:2], d[2:]) for p, q in steps for d in true_doors)
            out["routes"] += 1
            out["arrived"] += int(arrived)
            out["crossed_generated_wall"] += int(crossings > 0)
            out["crossed_true_wall"] += int(through_wall)
            out["used_a_door"] += int(through_door)
    return out


def localisation_metrics(loc: Localizer, queries_dir: Path, align: Optional[Alignment], use_fov: bool = True,
                         use_g: bool = True) -> dict[str, Any]:
    """Localise every held-out frame. With `align` (frames of this building)
    errors against the truth are measured; without it only the answer rate."""
    meta = json.loads((queries_dir / "queries.json").read_text())
    rigid = align.rigid() if align else None
    pos_err, head_err, z_err, pitch_err, sigma, took = [], [], [], [], [], []
    answered = 0
    reasons: dict[str, int] = {}
    for q in meta["queries"]:
        image = cv2.imread(str(queries_dir / q["file"]))
        started = time.perf_counter()
        r = loc.localize(image, meta["hfov_deg"] if use_fov else None, q["g"] if use_g else None)
        took.append((time.perf_counter() - started) * 1000.0)
        if not r.ok:
            reasons[r.reason or "?"] = reasons.get(r.reason or "?", 0) + 1
            continue
        answered += 1
        if rigid is not None:
            pos_err.append(float(np.linalg.norm(rigid.to_truth(np.array([r.x, r.y])) - np.array(q["position"][:2]))))
            head_err.append(angle_diff(rigid.heading_to_truth(r.heading_deg), q["heading_deg"]))
            z_err.append(abs(r.z - q["position"][2]))
            pitch_err.append(abs(r.pitch_deg - q["pitch_deg"]))
            sigma.append(r.sigma_m)
    out: dict[str, Any] = {
        "queries": len(meta["queries"]), "answered": answered, "answered_share": answered / len(meta["queries"]),
        "refused": reasons, "time_median_ms": float(np.median(took)), "time_p95_ms": float(np.percentile(took, 95)),
    }
    if pos_err:
        e, s = np.array(pos_err), np.array(sigma)
        out.update({
            "pos_median_m": float(np.median(e)), "pos_p95_m": float(np.percentile(e, 95)), "pos_max_m": float(e.max()),
            "heading_median_deg": float(np.median(head_err)), "heading_p95_deg": float(np.percentile(head_err, 95)),
            "height_median_m": float(np.median(z_err)), "pitch_median_deg": float(np.median(pitch_err)),
            "sigma_median_m": float(np.median(s)), "within_sigma": float((e <= s).mean()), "within_2_sigma": float((e <= 2 * s).mean()),
        })
    return out


def evaluate_building(name: str, out_name: str = "out", layout: str = "scan") -> dict[str, Any]:
    """Everything measurable about one built map."""
    building = DATA / name
    out = building / out_name
    m = json.loads((out / "map.json").read_text())
    report = json.loads((out / "report.json").read_text())
    truth = json.loads((building / "truth.json").read_text())
    lev = Levelled.load(out / "work" / "levelled.npz")
    times = np.array(json.loads((out / "work" / "frame_times.json").read_text()))
    truth_xyz, truth_heading = truth_poses_for(layout, building, times)
    path = camera_path_metrics(lev, truth_xyz, truth_heading)
    align: Alignment = path.pop("alignment")
    result: dict[str, Any] = {"building": name, "layout": layout, "report": report, "path": path,
                              "walls": wall_metrics(m, truth, align), "doors": door_metrics(m, truth, align),
                              "routes": route_metrics(m, truth, align),
                              "map": {"area_m2": m["stats"]["area_m2"], "walls": len(m["walls"]), "doors": len(m["doors"]),
                                      "nodes": len(m["graph"]["nodes"]), "edges": len(m["graph"]["edges"]),
                                      "spawn_points": len(m["spawn_points"]),
                                      "loc_mb": round((out / "loc.npz").stat().st_size / 1e6, 1)}}
    if layout == "scan":
        loc = Localizer.from_dir(out)
        other = next(b for b in BUILDINGS if b != name)
        result["localisation"] = localisation_metrics(loc, building / "queries", align)
        result["localisation_no_hints"] = localisation_metrics(loc, building / "queries", align, use_fov=False, use_g=False)
        result["rejection"] = localisation_metrics(loc, DATA / other / "queries", None)
    return result


def link_maps() -> Path:
    """Gather the built maps under `data/maps/{map_id}/`, the layout the
    localisation service reads. Each entry is a link to the build's output."""
    maps = DATA / "maps"
    maps.mkdir(exist_ok=True)
    for name in BUILDINGS:
        out = DATA / name / "out"
        link = maps / name
        if (out / "map.json").is_file() and not link.exists():
            link.symlink_to(Path("..") / name / "out", target_is_directory=True)
    return maps


def table(results: list[dict[str, Any]]) -> str:
    """The README's results table, as Markdown."""
    def row(label: str, values: list[str]) -> str:
        return f"| {label} | " + " | ".join(values) + " |"

    cols = [f"{r['building']}" + ("" if r["layout"] == "scan" else " (mp4 clips)") for r in results]
    lines = ["| | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    lines.append(row("Frames placed / used", [f"{r['path']['registered']} / {r['path']['frames']}" for r in results]))
    for stage in ("scan", "features", "matching", "sfm", "level", "floorplan", "graph", "locdb", "validate", "preview"):
        lines.append(row(f"Time: {stage} (s)", [f"{r['report']['timings_s'][stage]:.1f}" for r in results]))
    lines.append(row("Time: total (s)", [f"{r['report']['total_s']:.0f}" for r in results]))
    lines.append(row("Camera path error, median / 95th pct (m)", [f"{r['path']['pose_rigid_median_m']:.3f} / {r['path']['pose_rigid_p95_m']:.3f}" for r in results]))
    lines.append(row("Scale error", [f"{100 * r['path']['scale_error']:.2f} %" for r in results]))
    lines.append(row("Mirrored?", ["no" if r['path']['mirrored_fit_median_m'] > 5 * r['path']['pose_median_m'] + 0.2 else "YES" for r in results]))
    lines.append(row("True wall length with a generated wall within 0.25 m", [f"{100 * r['walls']['true_wall_covered']:.1f} %" for r in results]))
    lines.append(row("Generated wall length near a true wall or furniture", [f"{100 * r['walls']['generated_wall_explained']:.1f} %" for r in results]))
    lines.append(row("Generated wall length near a true wall only", [f"{100 * r['walls']['generated_wall_near_true_wall']:.1f} %" for r in results]))
    lines.append(row("Doors found / true doors (false doors)", [f"{r['doors']['doors_found']} / {r['doors']['true_doors']} ({r['doors']['false_doors']})" for r in results]))
    lines.append(row("Room-to-room routes arriving, through a door, through no wall", [f"{r['routes']['arrived']} / {r['routes']['routes']}, {r['routes']['used_a_door']}, {r['routes']['routes'] - r['routes']['crossed_true_wall']}" for r in results]))
    lines.append(row("Map: area (m2), walls, nodes, spawn points", [f"{r['map']['area_m2']}, {r['map']['walls']}, {r['map']['nodes']}, {r['map']['spawn_points']}" for r in results]))
    lines.append(row("loc.npz size (MB)", [f"{r['map']['loc_mb']}" for r in results]))

    def loc(r: dict[str, Any], key: str, fmt: str) -> str:
        return fmt.format(**r[key]) if key in r else "n/a"

    lines.append(row("Localisation: answered", [loc(r, "localisation", "{answered} / {queries}") for r in results]))
    lines.append(row("Localisation: position error, median / 95th pct (m)", [loc(r, "localisation", "{pos_median_m:.3f} / {pos_p95_m:.3f}") for r in results]))
    lines.append(row("Localisation: heading error, median / 95th pct (deg)", [loc(r, "localisation", "{heading_median_deg:.2f} / {heading_p95_deg:.2f}") for r in results]))
    lines.append(row("Localisation: time per frame, median / 95th pct (ms)", [loc(r, "localisation", "{time_median_ms:.0f} / {time_p95_ms:.0f}") for r in results]))
    lines.append(row("Localisation: errors within sigma_m / within 2 sigma_m", [loc(r, "localisation", "{within_sigma:.0%} / {within_2_sigma:.0%}") for r in results]))
    lines.append(row("Localisation without fov or gravity: answered, median (m)", [loc(r, "localisation_no_hints", "{answered} / {queries}, {pos_median_m:.3f}") for r in results]))
    lines.append(row("Frames of the other building refused", [f"{r['rejection']['queries'] - r['rejection']['answered']} / {r['rejection']['queries']}" if "rejection" in r else "n/a" for r in results]))
    return "\n".join(lines)


def main() -> None:
    results = [evaluate_building(name) for name in BUILDINGS if (DATA / name / "out" / "map.json").is_file()]
    if (DATA / "house" / "out_clips" / "map.json").is_file():
        results.append(evaluate_building("house", "out_clips", "scan_clips"))
    (DATA / "results.json").write_text(json.dumps(results, indent=1))
    link_maps()
    print(table(results))


if __name__ == "__main__":
    main()
