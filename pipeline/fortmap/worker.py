"""One scan through the pipeline on this machine, for the game server.

    python worker.py '{"user_id": "...", "scan_id": "...", "map_id": "...", "bucket": "..."}'

The game server starts this when a scan has finished uploading, if it is
set up to build maps locally (PIPELINE=local, with LOCAL_PIPELINE_CMD
pointing at `pipeline/worker.py`). The scan is read from the server's local
storage folder, the map is built, the results are written back to that
folder, and progress is reported to the server's `/hooks/pipeline`.

Settings come from the environment; the server passes its own on:

    STORAGE_ROOT           the server's storage folder
    PIPELINE_SERVER_URL    where the server is, seen from here (default http://127.0.0.1:8000)
    PIPELINE_HOOK_SECRET   the secret reports are signed with
    PIPELINE_WORK_DIR      scratch space (default: fortirl-pipeline under the system's temporary folder)

The Gaussian splat needs a GPU. Without one the map is still made and is
playable; the job then reports that there is no 3D model, and why.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

from .job import make_hook_sender, process_scan, process_splat
from .storage import LocalStorage

REF_KEYS = ("user_id", "scan_id", "map_id")


def main(argv: Optional[list[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(__doc__)
        return 2
    try:
        ref = json.loads(args[-1])
        if not isinstance(ref, dict) or any(not isinstance(ref.get(k), str) or not ref[k] for k in REF_KEYS):
            raise ValueError(f"needs {', '.join(REF_KEYS)}")
    except ValueError as exc:
        print(f"the last argument must be the scan reference as JSON: {exc}", file=sys.stderr)
        return 2
    root = os.environ.get("STORAGE_ROOT")
    secret = os.environ.get("PIPELINE_HOOK_SECRET")
    if not root or not secret:
        print("STORAGE_ROOT and PIPELINE_HOOK_SECRET must be set", file=sys.stderr)
        return 2
    server = os.environ.get("PIPELINE_SERVER_URL") or "http://127.0.0.1:8000"
    work = Path(os.environ.get("PIPELINE_WORK_DIR") or Path(tempfile.gettempdir()) / "fortirl-pipeline")
    storage = LocalStorage(Path(root))
    hook = make_hook_sender(server, secret)

    report = process_scan(ref, storage, hook, work)
    if report["status"] != "playable":
        return 1
    process_splat(ref, storage, hook, work)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
