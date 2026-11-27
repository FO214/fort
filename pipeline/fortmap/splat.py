"""Optional last stage: a Gaussian splat of the building, for the map
preview only. The game never waits for it.

THE TRAINING LOOP IN THIS FILE HAS NEVER BEEN RUN. It needs a CUDA GPU and
the `gsplat` and `torch` packages, none of which exist on the machine this
pipeline was developed on. What has been tested is everything up to the
GPU: turning the reconstruction into cameras and starting points
(`prepare_splat_inputs`), the `.ply` writer, and the clean refusal when no
GPU is present.

The splat is trained with `gsplat` (Apache 2.0). The original Inria
reference code is deliberately not used: its licence forbids commercial use.

Camera convention handed to gsplat: `viewmats` are world-to-camera 4 x 4
matrices for cameras with x right, y down, z forward (the OpenCV and COLMAP
convention), `Ks` are 3 x 3 pinhole intrinsics in pixels. The world is the
map frame: metres, z up, floor at z = 0.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
from scipy.spatial import cKDTree

from .level import Levelled
from .sfm import SfmResult

SH_C0 = 0.28209479177387814      # zeroth spherical-harmonic basis constant


class SplatUnavailable(RuntimeError):
    """Training cannot run here (no GPU, or gsplat/torch not installed)."""


@dataclass
class SplatInputs:
    image_paths: list[Path]
    viewmats: np.ndarray          # (n, 4, 4) float32 world-to-camera
    Ks: np.ndarray                # (n, 3, 3) float32
    width: int
    height: int
    points: np.ndarray            # (m, 3) float32 starting positions
    colors: np.ndarray            # (m, 3) float32 in 0..1
    scales: np.ndarray            # (m,) float32 starting radius: mean distance to 3 neighbours


def prepare_splat_inputs(lev: Levelled, sfm: SfmResult, image_paths: Sequence[Path], max_points: int = 200_000) -> SplatInputs:
    """Cameras and starting points for training, from the levelled model.
    `image_paths` are the scan's frames in order; frames the reconstruction
    could not place are left out."""
    frames = np.flatnonzero(lev.registered)
    if len(image_paths) != len(lev.registered):
        raise ValueError(f"{len(image_paths)} images for {len(lev.registered)} frames")
    viewmats = np.tile(np.eye(4, dtype=np.float32), (len(frames), 1, 1))
    for k, i in enumerate(frames):
        R_cw = lev.R_wc[i].T
        viewmats[k, :3, :3] = R_cw
        viewmats[k, :3, 3] = -R_cw @ lev.centres[i]
    K = np.array([[sfm.focal, 0.0, sfm.cx], [0.0, sfm.focal, sfm.cy], [0.0, 0.0, 1.0]], np.float32)

    good = np.flatnonzero((sfm.track_lengths() >= 3) & (sfm.point_error <= 2.0))
    if len(good) > max_points:
        good = good[np.random.default_rng(0).choice(len(good), max_points, replace=False)]
    points = lev.points[good].astype(np.float32)
    if len(points) < 4:
        raise ValueError("too few 3D points to start a splat from")
    near, _ = cKDTree(points).query(points, k=4)
    return SplatInputs(
        image_paths=[Path(image_paths[i]) for i in frames],
        viewmats=viewmats, Ks=np.tile(K, (len(frames), 1, 1)),
        width=sfm.width, height=sfm.height,
        points=points, colors=sfm.point_rgb[good].astype(np.float32) / 255.0,
        scales=np.maximum(near[:, 1:].mean(axis=1), 1e-3).astype(np.float32),
    )


def write_ply(path: Path, means: np.ndarray, log_scales: np.ndarray, quats_wxyz: np.ndarray,
              opacity_logits: np.ndarray, sh_dc: np.ndarray) -> None:
    """Write Gaussians in the usual splat `.ply` layout (binary, float32):
    position, an unused normal, base colour as spherical-harmonic
    coefficients, opacity before the sigmoid, log scales, rotation."""
    n = len(means)
    names = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
             "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    table = np.zeros((n, len(names)), "<f4")
    table[:, 0:3] = means
    table[:, 6:9] = sh_dc
    table[:, 9] = np.asarray(opacity_logits).reshape(n)
    table[:, 10:13] = log_scales
    table[:, 13:17] = quats_wxyz
    header = "ply\nformat binary_little_endian 1.0\n" + f"element vertex {n}\n" \
        + "".join(f"property float {name}\n" for name in names) + "end_header\n"
    with open(path, "wb") as f:
        f.write(header.encode("ascii"))
        f.write(table.tobytes())


def train_splat(inputs: SplatInputs, out_path: Path, iterations: int = 7000) -> Path:
    """Train a splat and write it to `out_path`. Raises `SplatUnavailable`
    where there is no CUDA GPU. Untested: see the note at the top."""
    try:
        import torch
        from gsplat import rasterization
        from gsplat.strategy import DefaultStrategy
    except ImportError as exc:
        raise SplatUnavailable(f"splat training needs the torch and gsplat packages ({exc})") from exc
    if not torch.cuda.is_available():
        raise SplatUnavailable("splat training needs a CUDA GPU and none is visible")

    device = torch.device("cuda")
    images = torch.stack([
        torch.from_numpy(cv2.cvtColor(cv2.imread(str(p)), cv2.COLOR_BGR2RGB)).float() / 255.0 for p in inputs.image_paths
    ]).to(device)
    viewmats = torch.from_numpy(inputs.viewmats).to(device)
    Ks = torch.from_numpy(inputs.Ks).to(device)
    n = len(inputs.points)
    quats = torch.zeros(n, 4)
    quats[:, 0] = 1.0
    params = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(torch.from_numpy(inputs.points)),
        "scales": torch.nn.Parameter(torch.log(torch.from_numpy(inputs.scales))[:, None].repeat(1, 3)),
        "quats": torch.nn.Parameter(quats),
        "opacities": torch.nn.Parameter(torch.logit(torch.full((n,), 0.1))),
        "sh0": torch.nn.Parameter(((torch.from_numpy(inputs.colors) - 0.5) / SH_C0)[:, None, :]),
    }).to(device)
    rates = {"means": 1.6e-4, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "sh0": 2.5e-3}
    optimizers = {k: torch.optim.Adam([params[k]], lr=rate, eps=1e-15) for k, rate in rates.items()}
    strategy = DefaultStrategy()
    strategy.check_sanity(params, optimizers)
    state = strategy.initialize_state(scene_scale=float(np.ptp(inputs.points, axis=0).max()))

    generator = torch.Generator().manual_seed(0)
    for step in range(iterations):
        i = int(torch.randint(len(images), (1,), generator=generator))
        render, _, info = rasterization(
            means=params["means"], quats=params["quats"], scales=torch.exp(params["scales"]),
            opacities=torch.sigmoid(params["opacities"]), colors=params["sh0"], sh_degree=0,
            viewmats=viewmats[i:i + 1], Ks=Ks[i:i + 1], width=inputs.width, height=inputs.height, packed=False,
        )
        strategy.step_pre_backward(params, optimizers, state, step, info)
        loss = torch.nn.functional.l1_loss(render[0], images[i])
        loss.backward()
        for opt in optimizers.values():
            opt.step()
            opt.zero_grad(set_to_none=True)
        strategy.step_post_backward(params, optimizers, state, step, info, packed=False)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with torch.no_grad():
        write_ply(out_path, params["means"].cpu().numpy(), params["scales"].cpu().numpy(),
                  torch.nn.functional.normalize(params["quats"], dim=-1).cpu().numpy(),
                  params["opacities"].cpu().numpy(), params["sh0"][:, 0, :].cpu().numpy())
    return out_path
