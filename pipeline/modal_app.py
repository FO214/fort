"""Modal deployment of the mapping pipeline. NOT RUN: there was no Modal
account where this was written. It imports cleanly with the `modal` package
installed, and everything it calls lives in `fortmap/` and is tested there.

    modal setup
    modal secret create fortirl SUPABASE_URL=... SUPABASE_SERVICE_KEY=... \\
        SUPABASE_BUCKET=... PIPELINE_HOOK_SECRET=... SERVER_URL=... LOC_TOKEN_SECRET=...
    modal deploy pipeline/modal_app.py

What it deploys:

* `process_scan(scan_ref)`: download a scan from storage, build the map,
  upload `map.json`, `loc.npz` and `preview.png`, and report progress to the
  game server. On success it starts `train_splat`.
* `train_splat(scan_ref)`: on a GPU, train the Gaussian splat from the work
  files `process_scan` left on the shared volume, upload `splat.ply`.
* `localize`: the localisation web service (`POST /localize`, `GET /health`,
  `POST /warm`). A map's files are pulled from storage the first time it is
  asked for.

`scan_ref` is `{"user_id", "scan_id", "map_id", "bucket"}`.
"""
from __future__ import annotations

import os
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
WORK = "/work"
BACKEND = "/root/backend"

# The versions the pipeline was tested with (see requirements.txt).
PACKAGES = [
    "numpy==2.5.5", "scipy==1.18.1", "opencv-python-headless==5.1.0.95", "pycolmap==4.2.1",
    "scikit-image==0.26.0", "fastapi==0.165.0", "uvicorn==0.54.0", "supabase==2.34.0",
]

app = modal.App("fortirl-maps")
work = modal.Volume.from_name("fortirl-work", create_if_missing=True)
secret = modal.Secret.from_name("fortirl")

base = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("ffmpeg", "libgl1", "libglib2.0-0")
    .pip_install(*PACKAGES)
    .env({"FORT_BACKEND_DIR": BACKEND})
)


def _with_code(image: modal.Image) -> modal.Image:
    """Add the pipeline and the game server's map code (used for validation)."""
    return (image.add_local_python_source("fortmap")
            .add_local_dir(HERE.parent / "backend" / "app", f"{BACKEND}/app"))


cpu_image = _with_code(base)

# The splat trainer. gsplat compiles its CUDA code the first time it runs, which needs the CUDA compiler,
# so this image starts from NVIDIA's development image rather than a bare Debian. Never built or run.
gpu_image = _with_code(
    modal.Image.from_registry("nvidia/cuda:12.4.1-devel-ubuntu22.04", add_python="3.13")
    .apt_install("ffmpeg", "libgl1", "libglib2.0-0", "git", "build-essential")
    .pip_install(*PACKAGES)
    .pip_install("torch", "gsplat")
    .env({"FORT_BACKEND_DIR": BACKEND})
)


def _storage(bucket: str | None = None):
    from fortmap.storage import SupabaseStorage

    return SupabaseStorage(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"],
                           bucket or os.environ["SUPABASE_BUCKET"])


def _hook():
    from fortmap.job import make_hook_sender

    return make_hook_sender(os.environ["SERVER_URL"], os.environ["PIPELINE_HOOK_SECRET"])


@app.function(image=cpu_image, volumes={WORK: work}, secrets=[secret], cpu=8, memory=16384, timeout=3600)
def process_scan(scan_ref: dict) -> dict:
    from fortmap import job

    report = job.process_scan(scan_ref, _storage(scan_ref.get("bucket")), _hook(), Path(WORK))
    work.commit()
    if report["status"] == "playable":
        train_splat.spawn(scan_ref)
    return report


@app.function(image=gpu_image, gpu="T4", volumes={WORK: work}, secrets=[secret], memory=16384, timeout=3600)
def train_splat(scan_ref: dict) -> dict:
    from fortmap import job

    work.reload()
    return job.process_splat(scan_ref, _storage(scan_ref.get("bucket")), _hook(), Path(WORK))


@app.function(image=cpu_image, secrets=[secret], cpu=4, memory=4096, scaledown_window=600)
@modal.concurrent(max_inputs=4)
@modal.asgi_app()
def localize():
    from fortmap.job import make_map_fetcher
    from fortmap.serve import create_app

    # LOC_TOKEN_SECRET is the secret the game server signs each mission's pass with (its own LOC_TOKEN_SECRET).
    return create_app(Path("/tmp/maps"), fetch=make_map_fetcher(_storage()), token_secret=os.environ.get("LOC_TOKEN_SECRET") or None)
