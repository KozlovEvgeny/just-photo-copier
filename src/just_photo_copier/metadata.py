"""Fast EXIF / QuickTime metadata extraction via persistent ExifTool session."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from PIL import Image

from .platform_utils import subprocess_no_window_kwargs

_EXIF_DT_RE = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})"
)
_ISO_DT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})"
)
_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")
_ANY_DIGITS_RE = re.compile(r"(\d+)")


@dataclass
class ExtractedMetadata:
    taken_at: datetime | None = None
    date_from_exif: bool = False
    camera_model: str = ""
    camera_make: str = ""
    camera_model_short: str = ""
    camera_short: str = ""
    lens_model: str = ""
    iso: str = ""
    aperture: str = ""
    shutter: str = ""
    focal_length: str = ""
    orig_number: str = ""
    shutter_count: str = ""
    orientation: int = 1


def parse_exif_datetime(raw: object) -> datetime | None:
    """Parse common EXIF/QuickTime date strings into naive local datetime."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or text.startswith("0000"):
        return None

    for pattern in (_EXIF_DT_RE, _ISO_DT_RE):
        match = pattern.match(text)
        if match:
            year, month, day, hour, minute, second = (int(g) for g in match.groups())
            try:
                return datetime(year, month, day, hour, minute, second)
            except ValueError:
                return None
    return None


def _clean_camera_model(make: object, model: object) -> str:
    make_s = str(make).strip() if make else ""
    model_s = str(model).strip() if model else ""
    if not model_s:
        return make_s
    if make_s and not model_s.lower().startswith(make_s.lower()):
        return f"{make_s} {model_s}"
    return model_s


_BRAND_NOISE_RE = re.compile(
    r"\b(?:canon|nikon|sony|fujifilm|fuji|olympus|panasonic|pentax|ricoh|leica|"
    r"sigma|hasselblad|apple|samsung|google|xiaomi|huawei|honor|oneplus|oppo|"
    r"vivo|realme|motorola|nokia|nothing|asus|zte|meizu|tecno|infinix|"
    r"dji|gopro|om\s+digital\s+solutions|"
    r"corporation|corp\.?|imaging|inc\.?|co\.?,?\s*ltd\.?)\b",
    re.IGNORECASE,
)
_MODEL_PREFIX_RE = re.compile(
    r"\b(?:eos|powershot|coolpix|finepix|cyber-shot|alpha|digital|galaxy|xperia)\b|"
    r"\b(?:ilce|ilca|dsc|dmc|dc|nex|sm|gt)-",
    re.IGNORECASE,
)
_PHONE_SUFFIX_NOISE_RE = re.compile(
    r"\b(?:5g|4g|lte|uw|nfc|global|eea|dual\s*sim)\b",
    re.IGNORECASE,
)
_GEN_PAREN_RE = re.compile(r"\((\d+)(?:st|nd|rd|th)\s+generation\)", re.IGNORECASE)
_IPHONE_RE = re.compile(r"\biphone\b", re.IGNORECASE)


def shorten_camera_name(make: str, model: str) -> str:
    """Produce a compact camera/phone identifier by stripping brand/series prefixes."""
    raw_model = (model or "").strip()
    raw_make = (make or "").strip()
    source = raw_model or raw_make
    if not source:
        return ""

    cleaned = _GEN_PAREN_RE.sub(r"\1", source)
    cleaned = _BRAND_NOISE_RE.sub(" ", cleaned)
    if raw_make:
        for word in re.findall(r"[A-Za-z0-9]+", raw_make):
            if len(word) >= 3:
                cleaned = re.sub(rf"\b{re.escape(word)}\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = _MODEL_PREFIX_RE.sub(" ", cleaned)
    cleaned = _PHONE_SUFFIX_NOISE_RE.sub(" ", cleaned)
    cleaned = _IPHONE_RE.sub("iP", cleaned)
    cleaned = re.sub(r"[()]+", " ", cleaned)
    compact = re.sub(r"\s+", "", cleaned).strip("-_")

    if not compact:
        compact = re.sub(r"\s+", "", raw_model or raw_make).strip("-_")

    # Avoid ambiguous bare numbers when stripping brand leaves only digits (e.g. "OnePlus 12" -> "OP12")
    if compact.isdigit():
        make_l = raw_make.lower()
        if "oneplus" in make_l:
            return f"OP{compact}"
        if "xiaomi" in make_l:
            return f"Mi{compact}"
        if raw_make:
            prefix = re.sub(r"[^A-Za-z0-9]", "", raw_make)[:2]
            if prefix:
                return f"{prefix}{compact}"

    return compact


def _format_iso(raw: object) -> str:
    if raw is None:
        return ""
    try:
        val = int(float(str(raw)))
        return f"ISO{val}" if val > 0 else ""
    except (TypeError, ValueError):
        return ""


def _format_aperture(raw: object) -> str:
    if raw is None:
        return ""
    try:
        val = float(str(raw))
        return f"f{val:g}" if val > 0 else ""
    except (TypeError, ValueError):
        return ""


def _format_shutter(raw: object) -> str:
    if raw is None:
        return ""
    try:
        val = float(str(raw))
        if val <= 0:
            return ""
        if val < 1.0:
            denom = max(1, round(1.0 / val))
            return f"1-{denom}"
        return f"{val:g}s"
    except (TypeError, ValueError):
        return ""


def _format_focal(raw: object) -> str:
    if raw is None:
        return ""
    try:
        val = float(str(raw))
        return f"{val:g}mm" if val > 0 else ""
    except (TypeError, ValueError):
        return ""


_COMPOSITE_SEP_RE = re.compile(r"[-_/:\s.]+")
_BURST_WITH_MAIN_RE = re.compile(
    r"(?:^|[^0-9])(\d{4,})[-_](?:burst[-_]?)?(\d{1,3})(?:[-_]cover)?$",
    re.IGNORECASE,
)
_BURST_SUFFIX_ONLY_RE = re.compile(
    r"[-_](?:burst[-_]?)?(\d{1,3})(?:[-_]cover)?$",
    re.IGNORECASE,
)


def _parse_exif_file_number(raw: object) -> str:
    """Parse EXIF FileNumber/FrameNumber like '100-2450' or '1002450' into frame digits."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    parts = [p for p in _COMPOSITE_SEP_RE.split(text) if p]
    if len(parts) > 1:
        for part in reversed(parts):
            m = _TRAILING_DIGITS_RE.search(part)
            if m:
                return m.group(1)
    # Canon raw ValueConv FileNumber packs 3-digit directory + 4-digit file index (e.g. 1002450 -> 2450)
    if text.isdigit() and len(text) == 7:
        return text[-4:]
    match = _TRAILING_DIGITS_RE.search(text)
    return match.group(1) if match else ""


def _parse_int_tag(raw: object) -> str:
    if raw is None:
        return ""
    try:
        val = int(float(str(raw)))
        return str(val) if val > 0 else ""
    except (TypeError, ValueError):
        return ""


def extract_orig_number(
    stem: str,
    *,
    exif_file_number: object = None,
    exif_frame_number: object = None,
    exif_image_number: object = None,
    exif_shutter_count: object = None,
) -> str:
    """Extract the original shot/frame number from EXIF tags or filename stem.

    Preserves leading zeros (e.g. 'DSC_0042' -> '0042', '100-4821' -> '4821')
    and appends trailing burst counters with a hyphen (e.g. 'IMG_2450_1' -> '2450-1').
    """
    exif_main = ""
    for candidate in (exif_file_number, exif_frame_number):
        parsed = _parse_exif_file_number(candidate)
        if parsed:
            exif_main = parsed
            break

    burst_match = _BURST_WITH_MAIN_RE.search(stem)
    if burst_match:
        stem_main, burst_pos = burst_match.group(1), burst_match.group(2)
        base = exif_main or stem_main
        return f"{base}-{burst_pos}"

    if exif_main:
        suffix_match = _BURST_SUFFIX_ONLY_RE.search(stem)
        if suffix_match:
            burst_pos = suffix_match.group(1)
            if burst_pos.lstrip("0") != exif_main.lstrip("0"):
                return f"{exif_main}-{burst_pos}"
        return exif_main

    trailing = _TRAILING_DIGITS_RE.search(stem)
    if trailing:
        return trailing.group(1)

    groups = _ANY_DIGITS_RE.findall(stem)
    if groups:
        return groups[-1]

    for candidate in (exif_image_number, exif_shutter_count):
        parsed = _parse_int_tag(candidate)
        if parsed:
            return parsed

    return ""


def _extract_pillow_fallback(path: Path) -> ExtractedMetadata:
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return ExtractedMetadata()
            dt_str = exif.get(36867) or exif.get(36868) or exif.get(306)
            taken = parse_exif_datetime(dt_str)
            make = str(exif.get(271) or "").strip()
            model = str(exif.get(272) or "").strip()
            orient = exif.get(274) or 1
            exif_ifd = exif.get_ifd(0x8769) if hasattr(exif, "get_ifd") else {}
            lens = str(exif_ifd.get(42036) or "").strip()
            iso = _format_iso(exif_ifd.get(34855))
            aperture = _format_aperture(exif_ifd.get(33437))
            shutter = _format_shutter(exif_ifd.get(33434))
            focal = _format_focal(exif_ifd.get(37386))
            return ExtractedMetadata(
                taken_at=taken,
                date_from_exif=taken is not None,
                camera_model=_clean_camera_model(make, model),
                camera_make=make,
                camera_model_short=model,
                camera_short=shorten_camera_name(make, model),
                lens_model=lens,
                iso=iso,
                aperture=aperture,
                shutter=shutter,
                focal_length=focal,
                orig_number=extract_orig_number(path.stem),
                orientation=int(orient) if isinstance(orient, int) else 1,
            )
    except Exception:
        return ExtractedMetadata()


def _find_exiftool_binary() -> str | None:
    for name in ("exiftool", "exiftool(-k)"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        candidates: list[Path] = []
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / "exiftool")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "ExifTool")
        candidates.append(Path(r"C:\exiftool"))
        for directory in candidates:
            for exe in ("exiftool.exe", "exiftool(-k).exe"):
                cand = directory / exe
                if cand.is_file():
                    return str(cand)
    return None


class ExifToolSession:
    """Thread-safe persistent exiftool process (`-stay_open True -@ -`)."""

    def __init__(self, exiftool_bin: str | None = None) -> None:
        self._bin = exiftool_bin if exiftool_bin is not None else _find_exiftool_binary()
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._seq = 0

    @property
    def available(self) -> bool:
        return bool(self._bin)

    def _ensure_started(self) -> bool:
        if not self._bin:
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [
                    self._bin,
                    "-stay_open",
                    "True",
                    "-@",
                    "-",
                    "-common_args",
                    "-charset",
                    "filename=UTF8",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **subprocess_no_window_kwargs(),
            )
            return True
        except OSError:
            self._proc = None
            return False

    def _run_args(self, args: list[str]) -> bytes:
        with self._lock:
            if not self._ensure_started():
                return b""
            assert self._proc is not None and self._proc.stdin and self._proc.stdout
            self._seq += 1
            marker = f"{{ready{self._seq}}}".encode("ascii")
            payload = "\n".join([*args, f"-execute{self._seq}", ""]).encode("utf-8")
            try:
                self._proc.stdin.write(payload)
                self._proc.stdin.flush()
            except OSError:
                self.close()
                return b""

            chunks: list[bytes] = []
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    self.close()
                    break
                stripped = line.rstrip(b"\r\n")
                if stripped == marker:
                    break
                if stripped.endswith(marker):
                    prefix = stripped[: -len(marker)]
                    if prefix:
                        chunks.append(prefix)
                    break
                chunks.append(line)
            return b"".join(chunks)

    def extract_batch(self, paths: Iterable[Path]) -> dict[Path, ExtractedMetadata]:
        path_list = [p for p in paths if p.exists()]
        if not path_list:
            return {}

        if not self.available:
            return {p: _extract_pillow_fallback(p) for p in path_list}

        results: dict[Path, ExtractedMetadata] = {}
        chunk_size = 150
        for idx in range(0, len(path_list), chunk_size):
            batch = path_list[idx : idx + chunk_size]
            args = [
                "-j",
                "-q",
                "-fast",
                "-DateTimeOriginal",
                "-CreateDate",
                "-MediaCreateDate",
                "-TrackCreateDate",
                "-CreationDate",
                "-DateTimeDigitized",
                "-ModifyDate",
                "-Make",
                "-Model",
                "-LensModel",
                "-LensID",
                "-Lens",
                "-ISO#",
                "-FNumber#",
                "-ExposureTime#",
                "-FocalLength#",
                "-FileNumber",
                "-FrameNumber",
                "-ImageNumber",
                "-ShutterCount#",
                "-ImageCount#",
                "-ShotNumber#",
                "-SequenceNumber",
                "-Orientation#",
                *[str(p) for p in batch],
            ]
            raw = self._run_args(args)
            if not raw.strip():
                for p in batch:
                    results[p] = _extract_pillow_fallback(p)
                continue

            try:
                entries = json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                for p in batch:
                    results[p] = _extract_pillow_fallback(p)
                continue

            if not isinstance(entries, list):
                for p in batch:
                    results[p] = _extract_pillow_fallback(p)
                continue

            by_source: dict[str, dict] = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                src = entry.get("SourceFile")
                if src:
                    by_source[os.path.normcase(os.path.abspath(src))] = entry

            for p in batch:
                entry = by_source.get(os.path.normcase(os.path.abspath(str(p))))
                if not entry:
                    results[p] = _extract_pillow_fallback(p)
                    continue
                taken = None
                for key in (
                    "DateTimeOriginal",
                    "CreationDate",
                    "MediaCreateDate",
                    "TrackCreateDate",
                    "CreateDate",
                    "DateTimeDigitized",
                    "ModifyDate",
                ):
                    taken = parse_exif_datetime(entry.get(key))
                    if taken is not None:
                        break
                orient = entry.get("Orientation", 1)
                try:
                    orient_int = int(orient)
                except (TypeError, ValueError):
                    orient_int = 1
                make_s = str(entry.get("Make") or "").strip()
                model_s = str(entry.get("Model") or "").strip()
                lens_raw = entry.get("LensModel") or entry.get("LensID") or entry.get("Lens") or ""
                shutter_cnt = (
                    _parse_int_tag(entry.get("ShutterCount"))
                    or _parse_int_tag(entry.get("ImageCount"))
                    or _parse_int_tag(entry.get("ImageNumber"))
                    or _parse_int_tag(entry.get("ShotNumber"))
                )
                orig_num = extract_orig_number(
                    p.stem,
                    exif_file_number=entry.get("FileNumber"),
                    exif_frame_number=entry.get("FrameNumber") or entry.get("SequenceNumber"),
                    exif_image_number=entry.get("ImageNumber"),
                    exif_shutter_count=shutter_cnt,
                )
                results[p] = ExtractedMetadata(
                    taken_at=taken,
                    date_from_exif=taken is not None,
                    camera_model=_clean_camera_model(make_s, model_s),
                    camera_make=make_s,
                    camera_model_short=model_s,
                    camera_short=shorten_camera_name(make_s, model_s),
                    lens_model=str(lens_raw).strip(),
                    iso=_format_iso(entry.get("ISO")),
                    aperture=_format_aperture(entry.get("FNumber")),
                    shutter=_format_shutter(entry.get("ExposureTime")),
                    focal_length=_format_focal(entry.get("FocalLength")),
                    orig_number=orig_num,
                    shutter_count=shutter_cnt,
                    orientation=orient_int,
                )

        return results

    def extract_binary_tag(self, path: Path, tag: str) -> bytes:
        """Extract an embedded binary preview/thumbnail tag from a file."""
        if not self.available or not path.exists():
            return b""
        return self._run_args(["-b", f"-{tag}", str(path)])

    def close(self) -> None:
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.write(b"-stay_open\nFalse\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
