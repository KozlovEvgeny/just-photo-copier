"""Fast thumbnail extraction and disk caching for photos, RAWs, and videos."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import threading
from pathlib import Path

from PIL import Image, ImageOps

from .config import default_cache_dir
from .metadata import ExifToolSession
from .models import MediaItem, MediaType

THUMB_SIZE = (320, 320)


def _apply_orientation(img: Image.Image, orientation: int) -> Image.Image:
    ops = {
        2: lambda i: i.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        3: lambda i: i.rotate(180),
        4: lambda i: i.transpose(Image.Transpose.FLIP_TOP_BOTTOM),
        5: lambda i: i.transpose(Image.Transpose.FLIP_LEFT_RIGHT).rotate(90, expand=True),
        6: lambda i: i.rotate(270, expand=True),
        7: lambda i: i.transpose(Image.Transpose.FLIP_LEFT_RIGHT).rotate(270, expand=True),
        8: lambda i: i.rotate(90, expand=True),
    }
    fn = ops.get(orientation)
    return fn(img) if fn else img


def _resize_to_jpeg(img: Image.Image) -> bytes:
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")
    img.thumbnail(THUMB_SIZE, Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82, optimize=False)
    return buf.getvalue()


def jpeg_bytes_to_tk_ppm(jpeg_bytes: bytes, box_size: tuple[int, int] = (168, 122)) -> bytes:
    """Convert cached JPEG thumbnail bytes into PPM bytes for native tk.PhotoImage."""
    with Image.open(io.BytesIO(jpeg_bytes)) as img:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail(box_size, Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="PPM")
        return buf.getvalue()


class ThumbnailService:
    """Extracts and caches JPEG thumbnails for MediaItems."""

    def __init__(
        self,
        exiftool: ExifToolSession,
        cache_dir: Path | None = None,
    ) -> None:
        self.exiftool = exiftool
        self.cache_dir = cache_dir or (default_cache_dir() / "thumbs")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._ffmpegthumbnailer = shutil.which("ffmpegthumbnailer")
        self._ffmpeg = shutil.which("ffmpeg")

    def _cache_key(self, item: MediaItem) -> str:
        raw_key = item.quick_hash or f"{item.path or item.uid}:{item.size}:{item.mtime}"
        return hashlib.blake2b(raw_key.encode("utf-8"), digest_size=16).hexdigest()

    def get_thumbnail_bytes(self, item: MediaItem) -> bytes | None:
        """Return cached or freshly generated JPEG thumbnail bytes, or None."""
        target = item.path
        if target is None or not target.exists():
            # For paired RAW+JPG, check companion path if primary missing
            if item.companion and item.companion.path and item.companion.path.exists():
                target = item.companion.path
            else:
                return None

        cache_file = self.cache_dir / f"{self._cache_key(item)}.jpg"
        if cache_file.exists():
            try:
                data = cache_file.read_bytes()
                if data.startswith(b"\xff\xd8"):
                    return data
            except OSError:
                pass

        # If RAW+JPG paired, prefer decoding the companion JPEG for blazing speed!
        if item.companion and item.companion.path and item.companion.path.exists():
            data = self._extract_photo(item.companion.path)
            if data:
                self._write_cache(cache_file, data)
                return data

        data: bytes | None = None
        if item.media_type == MediaType.PHOTO:
            data = self._extract_photo(target)
        elif item.media_type == MediaType.RAW:
            data = self._extract_raw(target, orientation=item.orientation)
        elif item.media_type == MediaType.VIDEO:
            data = self._extract_video(target)

        if data:
            self._write_cache(cache_file, data)
        return data

    def _write_cache(self, cache_file: Path, data: bytes) -> None:
        tmp = cache_file.parent / f".{cache_file.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            tmp.write_bytes(data)
            tmp.replace(cache_file)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _extract_photo(self, path: Path) -> bytes | None:
        try:
            with Image.open(path) as img:
                return _resize_to_jpeg(img)
        except Exception:
            # Fallback to embedded EXIF thumbnail (e.g. HEIC without pillow-heif)
            for tag in ("ThumbnailImage", "PreviewImage"):
                raw = self.exiftool.extract_binary_tag(path, tag)
                if raw:
                    try:
                        with Image.open(io.BytesIO(raw)) as img:
                            return _resize_to_jpeg(img)
                    except Exception:
                        continue
            return None

    def _extract_raw(self, path: Path, *, orientation: int = 1) -> bytes | None:
        orient = orientation
        if orient == 1:
            meta_map = self.exiftool.extract_batch([path])
            if path in meta_map:
                orient = meta_map[path].orientation

        for tag in ("PreviewImage", "JpgFromRaw", "ThumbnailImage"):
            raw = self.exiftool.extract_binary_tag(path, tag)
            if not raw:
                continue
            try:
                with Image.open(io.BytesIO(raw)) as img:
                    has_exif_orient = bool(img.getexif().get(274))
                    if not has_exif_orient and orient != 1:
                        img = _apply_orientation(img, orient)
                    return _resize_to_jpeg(img)
            except Exception:
                continue
        return None

    def _extract_video(self, path: Path) -> bytes | None:
        if self._ffmpegthumbnailer:
            try:
                res = subprocess.run(
                    [
                        self._ffmpegthumbnailer,
                        "-i", str(path),
                        "-o", "-",
                        "-s", str(THUMB_SIZE[0]),
                        "-c", "jpeg",
                    ],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout:
                    return res.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass

        if self._ffmpeg:
            try:
                res = subprocess.run(
                    [
                        self._ffmpeg,
                        "-v", "quiet",
                        "-ss", "00:00:01",
                        "-i", str(path),
                        "-vframes", "1",
                        "-vf", f"scale={THUMB_SIZE[0]}:-1",
                        "-f", "image2pipe",
                        "-vcodec", "mjpeg",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout:
                    return res.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass

        for tag in ("ThumbnailImage", "PreviewImage"):
            raw = self.exiftool.extract_binary_tag(path, tag)
            if raw:
                try:
                    with Image.open(io.BytesIO(raw)) as img:
                        return _resize_to_jpeg(img)
                except Exception:
                    continue
        return None
