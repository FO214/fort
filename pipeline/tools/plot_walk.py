"""Draw what the app's positioning test measured: the true walk, and where
the app thought it was, over the map's walls.

    python -m tools.plot_walk [LOG.json] [OUT.png]

LOG is `mobile/e2e/output/positioning-log.json`, written by the app's
end-to-end positioning test: `{ "walls": [[x1, y1, x2, y2], ...],
"log": [[t, true_x, true_y, app_x, app_y, fixes_so_far], ...] }`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parents[2]


def draw(log_path: Path, out_path: Path) -> Path:
    data = json.loads(log_path.read_text())
    log = np.array(data["log"], dtype=float)
    t, truth, app, fixes = log[:, 0], log[:, 1:3], log[:, 3:5], log[:, 5]
    err = np.linalg.norm(truth - app, axis=1)
    arrived = np.flatnonzero(np.diff(fixes) > 0) + 1          # the samples at which a camera fix landed

    fig, (ax, bx) = plt.subplots(2, 1, figsize=(11, 10.5), gridspec_kw={"height_ratios": [3.2, 1]})
    for x1, y1, x2, y2 in data["walls"]:
        ax.plot([x1, x2], [y1, y2], color="#444", linewidth=1.6, solid_capstyle="round")
    ax.plot(truth[:, 0], truth[:, 1], color="#1f77b4", linewidth=2.2, label="where the walker really was")
    ax.plot(app[:, 0], app[:, 1], color="#e8742a", linewidth=1.5, label="where the app thought it was")
    ax.scatter(app[arrived, 0], app[arrived, 1], s=14, color="#e8742a", zorder=3, label=f"a camera fix arrived ({len(arrived)})")
    ax.scatter(*truth[0], s=90, marker="s", color="#2ca02c", zorder=4, label="start")
    ax.set_aspect("equal")
    ax.set_xlabel("map x (m)")
    ax.set_ylabel("map y (m)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.09), ncol=4, frameon=False, fontsize=9)
    ax.set_title(f"A {t[-1]:.0f} second walk, positioned by the camera alone: median error {np.median(err):.2f} m, "
                 f"90% under {np.percentile(err, 90):.2f} m, worst {err.max():.2f} m", fontsize=11, pad=34)

    bx.plot(t, err, color="#e8742a", linewidth=1.2)
    bx.axhline(float(np.median(err)), color="#888", linewidth=0.8, linestyle="--")
    bx.set_xlim(0, t[-1])
    bx.set_ylim(0, max(1.0, float(err.max()) * 1.1))
    bx.set_xlabel("seconds into the walk")
    bx.set_ylabel("error (m)")
    bx.grid(alpha=0.25)
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=110)
    plt.close(fig)
    return out_path


def main() -> None:
    out_dir = HERE / "mobile" / "e2e" / "output"
    log = Path(sys.argv[1]) if len(sys.argv) > 1 else out_dir / "positioning-log.json"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else out_dir / "positioning-walk.png"
    print(draw(log, out))


if __name__ == "__main__":
    main()
