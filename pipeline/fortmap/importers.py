"""Import a capture made by a LiDAR scanning app.

Apps that scan a room with an iPhone's LiDAR track the phone as they go, and
their raw exports say where the camera was for every picture, in real
metres, in a frame whose y axis points straight up (ARKit's world). That is
exactly what a plain video lacks: with it the map gets its true size and
its level from the capture instead of from a guess at how high the phone
was held.

A scan folder may hold a single `capture.zip` in place of clips or frames.
This module unpacks it and rewrites it as the ordinary frames layout with
positions added (`frames/NNNNNN.jpg` plus a `frames.json` whose frames carry
`"pos": [x, y, z]`, with `"up": [0, 1, 0]`). Only the positions are taken:
structure from motion finds the camera directions itself, and positions
alone are enough to fix scale, level and origin.

Two exports are understood. Both layouts were written from public
descriptions; NO REAL EXPORT FROM EITHER APP HAS BEEN THROUGH THIS CODE.

* Polycam, "raw data" export: `keyframes/images/*.jpg` with a matching
  `keyframes/cameras/*.json` (or `corrected_images` and `corrected_cameras`
  when present, which are preferred). Each camera file has `fx`, `fy`,
  `cx`, `cy`, `width`, `height` and the camera-to-world transform as
  `t_00` to `t_23`; the position is `t_03`, `t_13`, `t_23`.
* 3D Scanner App, "all data" export: `frame_NNNNN.jpg` with a matching
  `frame_NNNNN.json` holding `intrinsics` (nine numbers, a 3 x 3 matrix row
  by row) and `cameraPoseARFrame` (sixteen numbers, a 4 x 4 camera-to-world
  matrix row by row); the position is elements 3, 7 and 11.

The folder may sit one level down inside the zip.

A zip from the internet is not to be trusted. Nothing is written outside
the work folder: entries with absolute paths, with `..` in them, or that
are symbolic links make the whole capture refused. Only pictures and JSON
files are unpacked (meshes and depth maps are never touched), and their
number and size are capped, counted as the bytes actually come out, so a
"zip bomb" that lies about its size is caught too.
"""
from __future__ import annotations

import json
import math
import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Optional, Sequence, TypeVar

import cv2
import numpy as np

from .errors import ScanError

SUPPORTED = 'a Polycam "raw data" export or a 3D Scanner App "all data" export'
WANTED_SUFFIXES = (".jpg", ".jpeg", ".json")
CAPTURE_UP = (0.0, 1.0, 0.0)           # ARKit's world: y points up
LONGEST_FRAME_GAP_S = 2.0               # used to guess the unit of a timestamp

T = TypeVar("T")


@dataclass(frozen=True)
class Limits:
    """What a capture.zip may be and contain before it is refused."""
    max_zip_bytes: int = 2 * 1024 ** 3            # the archive itself, as uploaded
    max_entries: int = 200_000                    # entries of any kind listed in the zip
    max_files: int = 20_000                       # pictures and JSON files unpacked
    max_file_bytes: int = 64 * 1024 * 1024
    max_total_bytes: int = 4 * 1024 ** 3


@dataclass
class CaptureFrame:
    image: Path
    pos: tuple[float, float, float]               # camera position, metres, capture frame
    fx: float                                     # focal length in pixels
    width: Optional[float]                        # picture width the focal length refers to; None = the file's own
    stamp: Optional[float]                        # the app's own timestamp, unit unknown


def evenly_spaced(items: Sequence[T], limit: int) -> list[T]:
    """At most `limit` items, evenly spread, keeping the first and the last."""
    if len(items) <= limit:
        return list(items)
    keep = np.unique(np.round(np.linspace(0, len(items) - 1, limit)).astype(int))
    return [items[i] for i in keep]


def safe_extract(zip_path: Path, dest: Path, limits: Limits = Limits()) -> None:
    """Unpack the pictures and JSON files of a capture into `dest`."""
    dest = Path(dest)
    try:
        if Path(zip_path).stat().st_size > limits.max_zip_bytes:
            raise ScanError(f"capture.zip is larger than {limits.max_zip_bytes / 2 ** 30:g} GB")
        with zipfile.ZipFile(zip_path) as archive:
            entries = archive.infolist()
            if len(entries) > limits.max_entries:
                raise ScanError(f"capture.zip lists {len(entries)} entries; the limit is {limits.max_entries}")
            wanted: list[tuple[zipfile.ZipInfo, tuple[str, ...]]] = []
            total = 0
            for info in entries:
                name = info.filename
                parts = PurePosixPath(name.replace("\\", "/")).parts
                if name.startswith(("/", "\\")) or PureWindowsPath(name).drive or ".." in parts:
                    raise ScanError(f"capture.zip holds an unsafe path ({name!r}); it was not made by a scanning app")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ScanError(f"capture.zip holds a symbolic link ({name!r}); it was not made by a scanning app")
                if info.is_dir() or not parts or parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts):
                    continue
                if PurePosixPath(parts[-1]).suffix.lower() not in WANTED_SUFFIXES:
                    continue                                  # meshes, depth maps: not needed, never unpacked
                if info.file_size > limits.max_file_bytes:
                    raise ScanError(f"capture.zip: {name!r} is larger than {limits.max_file_bytes // 2 ** 20} MB")
                total += info.file_size
                if total > limits.max_total_bytes:
                    raise ScanError(f"capture.zip unpacks to more than {limits.max_total_bytes // 2 ** 20} MB")
                wanted.append((info, parts))
            if len(wanted) > limits.max_files:
                raise ScanError(f"capture.zip holds {len(wanted)} pictures and data files; the limit is {limits.max_files}")
            root = dest.resolve()
            written = 0
            for info, parts in wanted:
                target = dest.joinpath(*parts)
                if root not in target.resolve().parents:
                    raise ScanError(f"capture.zip holds an unsafe path ({info.filename!r})")
                target.parent.mkdir(parents=True, exist_ok=True)
                size = 0
                with archive.open(info) as src, open(target, "wb") as out:
                    while chunk := src.read(1 << 20):
                        size += len(chunk)
                        written += len(chunk)
                        # Count what really comes out: a header can lie.
                        if size > limits.max_file_bytes or written > limits.max_total_bytes:
                            out.close()
                            target.unlink()
                            raise ScanError("capture.zip unpacks to more than it declares; refused")
                        out.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ScanError(f"capture.zip cannot be read: {exc}") from exc


def _number(data: dict[str, Any], key: str, source: Path) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ScanError(f"{source.name}: {key!r} is missing or not a number")
    return float(value)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (ValueError, UnicodeDecodeError) as exc:
        raise ScanError(f"{path.name} is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ScanError(f"{path.name} is not a JSON object")
    return data


def _stamp(data: dict[str, Any], keys: tuple[str, ...]) -> Optional[float]:
    for key in keys:
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
    return None


def _polycam(images: Path, cameras: Path) -> list[CaptureFrame]:
    frames: list[CaptureFrame] = []
    for image in sorted(p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg")):
        camera = cameras / f"{image.stem}.json"
        if not camera.is_file():
            continue
        data = _read_json(camera)
        pos = (_number(data, "t_03", camera), _number(data, "t_13", camera), _number(data, "t_23", camera))
        frames.append(CaptureFrame(image, pos, _number(data, "fx", camera), _number(data, "width", camera),
                                   _stamp(data, ("timestamp",))))
    return frames


def _scanner_app(folder: Path) -> list[CaptureFrame]:
    frames: list[CaptureFrame] = []
    for image in sorted(folder.glob("frame_*.jpg")):
        sidecar = image.with_suffix(".json")
        if not sidecar.is_file():
            continue
        data = _read_json(sidecar)
        pose, intrinsics = data.get("cameraPoseARFrame"), data.get("intrinsics")
        ok = (isinstance(pose, list) and len(pose) == 16 and isinstance(intrinsics, list) and len(intrinsics) == 9
              and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pose + intrinsics))
        if not ok:
            raise ScanError(f"{sidecar.name}: cameraPoseARFrame (16 numbers) or intrinsics (9 numbers) is missing")
        frames.append(CaptureFrame(image, (float(pose[3]), float(pose[7]), float(pose[11])), float(intrinsics[0]), None,
                                   _stamp(data, ("time", "timestamp"))))
    return frames


def read_capture(folder: Path) -> tuple[str, list[CaptureFrame]]:
    """Recognise an unpacked capture and list its frames in file-name order."""
    roots = [folder] + sorted(p for p in folder.iterdir() if p.is_dir())
    for root in roots:
        keyframes = root / "keyframes"
        for images, cameras in (("corrected_images", "corrected_cameras"), ("images", "cameras")):
            if (keyframes / images).is_dir() and (keyframes / cameras).is_dir():
                frames = _polycam(keyframes / images, keyframes / cameras)
                if frames:
                    return "polycam", frames
        frames = _scanner_app(root)
        if frames:
            return "3d_scanner_app", frames
    raise ScanError(f"capture.zip is not a capture this pipeline can read. Supported: {SUPPORTED}")


def _times(frames: list[CaptureFrame]) -> Optional[list[float]]:
    """Seconds from the first frame, from the app's own timestamps, or None
    if they are missing or out of order. The apps differ in the unit
    (seconds, milliseconds, microseconds, nanoseconds), so it is taken to be
    the largest that puts successive frames no more than two seconds apart."""
    stamps = [f.stamp for f in frames]
    if len(stamps) < 2 or any(s is None for s in stamps):
        return None
    rel = np.array(stamps, dtype=np.float64) - stamps[0]
    gaps = np.diff(rel)
    if not (gaps > 0).all():
        return None
    for unit in (1.0, 1e3, 1e6, 1e9):
        if float(np.median(gaps)) / unit <= LONGEST_FRAME_GAP_S:
            return [round(float(v), 4) for v in rel / unit]
    return None


def import_capture(zip_path: Path, work_dir: Path, max_frames: int = 340, max_side: int = 960, fps: float = 3.0,
                   limits: Limits = Limits()) -> Path:
    """Turn a capture.zip into a frames-layout scan folder with positions,
    under `work_dir/import`, and return that folder."""
    work_dir = Path(work_dir)
    unpacked = work_dir / "capture"
    out = work_dir / "import"
    for folder in (unpacked, out):
        shutil.rmtree(folder, ignore_errors=True)
    unpacked.mkdir(parents=True)
    try:
        safe_extract(zip_path, unpacked, limits)
        source, frames = read_capture(unpacked)
        times = _times(frames)
        picked = evenly_spaced(range(len(frames)), max_frames)
        (out / "frames").mkdir(parents=True)
        entries = []
        fovs = []
        for i, index in enumerate(picked):
            frame = frames[index]
            t = times[index] if times is not None else round(i / fps, 4)     # no timestamps: space them evenly
            name = f"frames/{i:06d}.jpg"
            image = cv2.imread(str(frame.image))
            if image is None:
                raise ScanError(f"{frame.image.name} is not a readable picture")
            width = frame.width if frame.width is not None else float(image.shape[1])
            if width <= 0 or frame.fx <= 0:
                raise ScanError(f"{frame.image.name}: the camera intrinsics make no sense")
            fovs.append(math.degrees(2.0 * math.atan(width / (2.0 * frame.fx))))
            if max(image.shape[:2]) <= max_side:
                shutil.copyfile(frame.image, out / name)         # small enough already: keep the bytes
            else:
                scale = max_side / max(image.shape[:2])
                small = cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale)), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(out / name), small, [cv2.IMWRITE_JPEG_QUALITY, 92])
            entries.append({"file": name, "t": t, "pos": [round(v, 5) for v in frame.pos]})
        meta = {"fps": fps, "fov_h_deg": round(float(np.median(fovs)), 3),
                "up": list(CAPTURE_UP), "source": source, "frames": entries}
        (out / "frames.json").write_text(json.dumps(meta))
    finally:
        shutil.rmtree(unpacked, ignore_errors=True)
    return out
