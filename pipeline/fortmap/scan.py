"""Stage 1: read a scan and choose the frames to work with.

A scan arrives in one of two layouts (docs/protocols.md, section 2):

* Clips: `scan.json` listing `clip-NNN.mp4` files, each with a motion log
  `clip-NNN.json` (gravity and step count about ten times a second). The
  clips are decoded with ffmpeg at a few times the rate we need, and from
  each short window the sharpest frame is kept: a blurred frame gives SIFT
  nothing to hold on to.
* Frames: a `frames/` folder of JPEGs plus `frames.json` giving each frame's
  time, gravity and step count. This is what the tests use.

* A capture: a single zip exported from a LiDAR scanning app, named
  `capture.zip` unless `scan.json` says otherwise (`"capture": {"file": ...}`).
  `importers.py` unpacks it into the frames layout, with the camera position
  the app tracked for each frame.

Whichever it is the result is the same: a list of frames at a working
resolution (long side at most `max_side`), each with its time and, where
known, its gravity vector, step count and tracked position, no more than
`max_frames` of them.

In the frames layout a frame may carry `"pos": [x, y, z]`: where the camera
was, in metres, in the capturing device's own tracking frame; `frames.json`
may then say which way is up in that frame (`"up"`, default `[0, 1, 0]`)
and where the capture came from (`"source"`). The level stage uses these
for the map's scale and level.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .errors import ScanError
from .importers import evenly_spaced, import_capture

__all__ = ["Frame", "Scan", "ScanError", "load_scan"]

DEFAULT_PHONE_HEIGHT_M = 1.35
DECODE_OVERSAMPLE = 4          # decoded frames per kept frame, to choose the sharpest from
CAPTURE_NAME = "capture.zip"


@dataclass
class Frame:
    path: Path                                   # image at working resolution
    t: float                                     # seconds from the start of the scan
    g: Optional[tuple[float, float, float]]      # gravity in the camera frame, unit vector
    steps: Optional[int]                         # running step count
    pos: Optional[tuple[float, float, float]] = None    # camera position tracked by the device, metres


@dataclass
class Scan:
    name: str
    phone_height_m: float
    phone_height_given: bool
    fov_h_deg: Optional[float]
    width: int
    height: int
    frames: list[Frame] = field(default_factory=list)
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)    # "up" in the frame the positions are in
    source: Optional[str] = None                        # where a capture with positions came from

    def gravity(self) -> Optional[np.ndarray]:
        """Gravity vectors for every frame, or None if any frame lacks one."""
        if not self.frames or any(f.g is None for f in self.frames):
            return None
        return np.array([f.g for f in self.frames], dtype=np.float64)

    def positions(self) -> Optional[np.ndarray]:
        """Tracked camera positions, one row per frame with NaN where a
        frame has none; None if no frame has one."""
        if not any(f.pos is not None for f in self.frames):
            return None
        return np.array([f.pos if f.pos is not None else (np.nan,) * 3 for f in self.frames], dtype=np.float64)


def _unit(v: object) -> Optional[tuple[float, float, float]]:
    try:
        a = np.asarray(v, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return None
    n = float(np.linalg.norm(a))
    if not np.isfinite(n) or n < 1e-6:
        return None
    a = a / n
    return float(a[0]), float(a[1]), float(a[2])


def _write_working_image(img: np.ndarray, dest: Path, max_side: int) -> tuple[int, int]:
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1.0:
        img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(dest), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return img.shape[1], img.shape[0]


def _sharpness(img: np.ndarray) -> float:
    """Variance of the Laplacian: high for crisp frames, low for motion blur."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(small, cv2.CV_64F).var())


def _position(v: object) -> Optional[tuple[float, float, float]]:
    try:
        a = np.asarray(v, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return None
    return (float(a[0]), float(a[1]), float(a[2])) if np.isfinite(a).all() else None


def _load_frames_layout(scan_dir: Path, images_dir: Path, max_frames: int, max_side: int) -> tuple[list[Frame], Optional[float], int, int]:
    meta = json.loads((scan_dir / "frames.json").read_text())
    entries = evenly_spaced(list(meta.get("frames", [])), max_frames)
    frames: list[Frame] = []
    width = height = 0
    for i, e in enumerate(entries):
        src = scan_dir / e["file"]
        if not src.is_file():
            src = scan_dir / "frames" / e["file"]
        img = cv2.imread(str(src))
        if img is None:
            raise ScanError(f"cannot read frame {e['file']}")
        dest = images_dir / f"{i:06d}.jpg"
        if max(img.shape[:2]) <= max_side and src.suffix.lower() in (".jpg", ".jpeg"):
            shutil.copyfile(src, dest)                 # no need to re-encode
            width, height = img.shape[1], img.shape[0]
        else:
            width, height = _write_working_image(img, dest, max_side)
        steps = e.get("steps")
        frames.append(Frame(dest, float(e.get("t", i / float(meta.get("fps", 3)))), _unit(e.get("g")),
                            int(steps) if steps is not None else None, _position(e.get("pos"))))
    fov = meta.get("fov_h_deg")
    return frames, float(fov) if fov else None, width, height


def _decode_clip(clip: Path, out_dir: Path, rate: float, max_side: int) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    scale = f"scale='if(gt(iw,ih),min(iw,{max_side}),-2)':'if(gt(iw,ih),-2,min(ih,{max_side}))'"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-vf", f"fps={rate},{scale}",
           "-q:v", "2", str(out_dir / "%06d.jpg")]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except FileNotFoundError as exc:
        raise ScanError("ffmpeg is not installed") from exc
    except subprocess.CalledProcessError as exc:
        raise ScanError(f"ffmpeg could not decode {clip.name}: {exc.stderr.decode(errors='replace')[-300:]}") from exc
    return sorted(out_dir.glob("*.jpg"))


def _sample_log(samples: list[dict], t: float) -> tuple[Optional[tuple[float, float, float]], Optional[int]]:
    """Gravity and step count from the log sample nearest in time to `t`."""
    if not samples:
        return None, None
    times = np.array([float(s.get("t", 0.0)) for s in samples])
    s = samples[int(np.argmin(np.abs(times - t)))]
    steps = s.get("steps")
    return _unit(s.get("g")), int(steps) if steps is not None else None


def _load_clips_layout(scan_dir: Path, meta: dict, work_dir: Path, images_dir: Path, fps: float,
                       max_frames: int, max_side: int) -> tuple[list[Frame], Optional[float], int, int]:
    decode_rate = fps * DECODE_OVERSAMPLE
    picked: list[tuple[Path, float, Optional[tuple[float, float, float]], Optional[int]]] = []
    fov: Optional[float] = None
    offset = 0.0
    for c, clip in enumerate(meta["clips"]):
        clip_path = scan_dir / clip["file"]
        if not clip_path.is_file():
            raise ScanError(f"clip {clip['file']} is listed in scan.json but missing")
        log_path = scan_dir / clip.get("log", "")
        log = json.loads(log_path.read_text()) if clip.get("log") and log_path.is_file() else {}
        samples = list(log.get("samples", []))
        if fov is None and log.get("fov_h_deg"):
            fov = float(log["fov_h_deg"])
        decoded = _decode_clip(clip_path, work_dir / "decode" / f"clip-{c:03d}", decode_rate, max_side)
        for first in range(0, len(decoded), DECODE_OVERSAMPLE):
            window = decoded[first:first + DECODE_OVERSAMPLE]
            scores = [_sharpness(cv2.imread(str(p))) for p in window]
            best = first + int(np.argmax(scores))
            t_clip = best / decode_rate
            g, steps = _sample_log(samples, t_clip)
            picked.append((decoded[best], offset + t_clip, g, steps))
        duration = clip.get("duration_s")
        offset += float(duration) if duration else len(decoded) / decode_rate
    picked = evenly_spaced(picked, max_frames)
    frames: list[Frame] = []
    width = height = 0
    for i, (src, t, g, steps) in enumerate(picked):
        dest = images_dir / f"{i:06d}.jpg"
        shutil.copyfile(src, dest)
        frames.append(Frame(dest, t, g, steps))
    if frames:
        first_img = cv2.imread(str(frames[0].path))
        width, height = first_img.shape[1], first_img.shape[0]
    shutil.rmtree(work_dir / "decode", ignore_errors=True)
    return frames, fov, width, height


def _capture_file(scan_dir: Path, meta: dict) -> Path:
    """The capture archive a scan names (`scan.json` "capture": {"file"}),
    or `capture.zip`. The name must be a plain file name: the archive lives
    in the scan folder and nowhere else."""
    capture = meta.get("capture")
    name = capture.get("file") if isinstance(capture, dict) else None
    if name is None:
        name = CAPTURE_NAME
    if not isinstance(name, str) or not name or name.startswith(".") or "/" in name or "\\" in name:
        raise ScanError(f"scan.json names an unusable capture file: {name!r}")
    return scan_dir / name


def load_scan(scan_dir: Path, work_dir: Path, max_frames: int = 340, max_side: int = 960, fps: float = 3.0) -> Scan:
    """Read a scan folder and write the chosen frames to `work_dir/images/`."""
    scan_dir = Path(scan_dir)
    work_dir = Path(work_dir)
    images_dir = work_dir / "images"
    shutil.rmtree(images_dir, ignore_errors=True)
    images_dir.mkdir(parents=True)
    meta: dict = {}
    if (scan_dir / "scan.json").is_file():
        meta = json.loads((scan_dir / "scan.json").read_text())
    layout: dict = {}                      # frames.json, when the scan is (or has been turned into) frames
    if meta.get("clips"):
        frames, fov, width, height = _load_clips_layout(scan_dir, meta, work_dir, images_dir, fps, max_frames, max_side)
    else:
        frames_dir = scan_dir
        if not (scan_dir / "frames.json").is_file():
            capture = _capture_file(scan_dir, meta)
            if not capture.is_file():
                raise ScanError(f"the scan has neither clips listed in scan.json nor a frames.json nor a {capture.name}")
            frames_dir = import_capture(capture, work_dir, max_frames, max_side, fps)
        frames, fov, width, height = _load_frames_layout(frames_dir, images_dir, max_frames, max_side)
        layout = json.loads((frames_dir / "frames.json").read_text())
    if len(frames) < 10:
        raise ScanError(f"only {len(frames)} usable frames; a scan needs at least 10")
    height_m = meta.get("phone_height_m")
    given = isinstance(height_m, (int, float)) and 0.3 <= float(height_m) <= 2.5
    return Scan(
        name=str(meta.get("name") or scan_dir.name),
        phone_height_m=float(height_m) if given else DEFAULT_PHONE_HEIGHT_M,
        phone_height_given=bool(given),
        fov_h_deg=fov,
        width=width, height=height,
        frames=frames,
        up=_unit(layout.get("up")) or (0.0, 1.0, 0.0),
        source=str(layout["source"]) if layout.get("source") else None,
    )
