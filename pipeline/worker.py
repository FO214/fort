#!/usr/bin/env python3
"""The local worker, runnable from anywhere: `python /path/to/pipeline/worker.py '<scan reference JSON>'`.
See fortmap/worker.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fortmap.worker import main  # noqa: E402

raise SystemExit(main())
