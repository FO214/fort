"""Draw each built map over the synthetic ground truth.

    python -m tools.compare             # from pipeline/, after the maps are built

writes `data/<building>/out/compare.png`: the true walls (thick grey), true
doors (pale green gaps) and furniture (tan), with the generated walls
(black), doors (green), route graph (blue), spawn points (red crosses),
camera path (orange), start (green square) and helicopter (purple star) on
top. Everything is drawn in the map's own frame, as the game would show it,
with the truth carried across by the alignment found from the camera path.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from fortmap.level import Levelled  # noqa: E402
from tools.evaluate import BUILDINGS, DATA, camera_path_metrics, truth_poses_for  # noqa: E402


def draw(building: str, out_name: str = "out", layout: str = "scan") -> Path:
    folder = DATA / building
    out = folder / out_name
    m = json.loads((out / "map.json").read_text())
    truth = json.loads((folder / "truth.json").read_text())
    lev = Levelled.load(out / "work" / "levelled.npz")
    times = np.array(json.loads((out / "work" / "frame_times.json").read_text()))
    align = camera_path_metrics(lev, *truth_poses_for(layout, folder, times))["alignment"].rigid()

    def seg(values: list[float]) -> tuple[np.ndarray, np.ndarray]:
        p = align.to_map(np.array([[values[0], values[1]], [values[2], values[3]]], dtype=np.float64))
        return p[:, 0], p[:, 1]

    fig, ax = plt.subplots(figsize=(16, 11))
    for f in truth["furniture"]:
        corners = align.to_map(np.array([[f[0], f[1]], [f[2], f[1]], [f[2], f[3]], [f[0], f[3]]], dtype=np.float64))
        ax.fill(corners[:, 0], corners[:, 1], color="#e8d5ae" if f[4] >= 1.0 else "#f5ecd8", zorder=1)
    for w in truth["walls"]:
        ax.plot(*seg(w), color="#c8c8c8", lw=7, solid_capstyle="butt", zorder=2)
    for d in truth["doors"]:
        ax.plot(*seg(d), color="#bfe8bf", lw=7, solid_capstyle="butt", zorder=2)
    for w in m["walls"]:
        ax.plot([w[0], w[2]], [w[1], w[3]], color="black", lw=1.4, zorder=5)
    for d in m["doors"]:
        ax.plot([d[0], d[2]], [d[1], d[3]], color="#18a018", lw=3.5, zorder=6)
    nodes = m["graph"]["nodes"]
    for a, b in m["graph"]["edges"]:
        ax.plot([nodes[a][0], nodes[b][0]], [nodes[a][1], nodes[b][1]], color="#3070d0", lw=0.5, alpha=0.5, zorder=3)
    ax.plot([p[0] for p in nodes.values()], [p[1] for p in nodes.values()], "o", color="#3070d0", ms=4, zorder=7)
    ax.plot([p[0] for p in m["spawn_points"]], [p[1] for p in m["spawn_points"]], "x", color="red", ms=7, zorder=7)
    path = lev.centres[lev.registered]
    ax.plot(path[:, 0], path[:, 1], color="orange", lw=1.0, zorder=4)
    ax.plot(*m["start"], "s", color="green", ms=11, zorder=8)
    ax.plot(m["helicopter"]["x"], m["helicopter"]["y"], "*", color="purple", ms=20, zorder=8)
    ax.set_aspect("equal")
    ax.set_title(f"{building} ({layout}): generated map (black walls, green doors, blue graph, red spawn points, orange camera path) "
                 f"over the truth (grey walls, tan furniture)")
    ax.set_xlabel("map x (m)")
    ax.set_ylabel("map y (m)")
    target = out / "compare.png"
    fig.savefig(target, dpi=75, bbox_inches="tight")
    plt.close(fig)
    return target


def main() -> None:
    for name in BUILDINGS:
        if (DATA / name / "out" / "map.json").is_file():
            print(draw(name))
    if (DATA / "house" / "out_clips" / "map.json").is_file():
        print(draw("house", "out_clips", "scan_clips"))


if __name__ == "__main__":
    main()
