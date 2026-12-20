"""Fast thumbnail extraction and disk caching for photos, RAWs, and videos."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image, ImageOps

from .config import default_cache_dir
from .metadata import ExifToolSession
from .models import MediaItem, MediaType
from .platform_utils import subprocess_no_window_kwargs
from .wpd import WpdTransferSession

THUMB_SIZE = (320, 320)
_MAX_WPD_THUMB_FALLBACK_BYTES = 40 * 1024 * 1024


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


def default_thumb_cache_dir() -> Path:
    """Return the platform directory where JPEG thumbnails are cached."""
    return default_cache_dir() / "thumbs"


def get_thumbnail_cache_stats(cache_dir: Path | None = None) -> tuple[int, int]:
    """Return (file_count, total_bytes) for cached thumbnails on disk."""
    target = cache_dir or default_thumb_cache_dir()
    if not target.is_dir():
        return 0, 0
    count = 0
    total_bytes = 0
    try:
        for entry in target.iterdir():
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_file():
                    count += 1
                    total_bytes += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return 0, 0
    return count, total_bytes


def clear_thumbnail_cache(cache_dir: Path | None = None) -> int:
    """Delete all cached thumbnail files inside ``cache_dir`` and return deleted count."""
    target = cache_dir or default_thumb_cache_dir()
    if not target.is_dir():
        return 0
    removed = 0
    try:
        for entry in target.iterdir():
            try:
                if entry.is_file() or entry.is_symlink():
                    entry.unlink(missing_ok=True)
                    if not entry.name.startswith("."):
                        removed += 1
            except OSError:
                continue
    except OSError:
        pass
    return removed


class ThumbnailService:
    """Extracts and caches JPEG thumbnails for MediaItems."""

    def __init__(
        self,
        exiftool: ExifToolSession,
        cache_dir: Path | None = None,
    ) -> None:
        self.exiftool = exiftool
        self.cache_dir = cache_dir or default_thumb_cache_dir()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._ffmpegthumbnailer = shutil.which("ffmpegthumbnailer")
        self._ffmpeg = shutil.which("ffmpeg")
        self._wpd_session: WpdTransferSession | None = None
        self._wpd_lock = threading.Lock()
        self._paused = threading.Event()
        self._wpd_cond = threading.Condition()
        self._wpd_inflight = 0

    @property
    def is_paused(self) -> bool:
        """Whether background thumbnail extraction is paused (e.g. during import/scan)."""
        return self._paused.is_set()

    def pause(self) -> None:
        """Pause uncached thumbnail extraction so transfers get exclusive device access."""
        with self._wpd_cond:
            self._paused.set()

    def resume(self) -> None:
        """Resume background thumbnail extraction."""
        with self._wpd_cond:
            self._paused.clear()
            self._wpd_cond.notify_all()

    def wait_until_wpd_idle(
        self,
        *,
        timeout: float = 15.0,
        cancel: threading.Event | None = None,
    ) -> bool:
        """Wait until any in-flight WPD thumbnail request releases the device."""
        deadline = time.monotonic() + timeout
        with self._wpd_cond:
            while self._wpd_inflight > 0:
                if cancel is not None and cancel.is_set():
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._wpd_cond.wait(timeout=min(0.2, remaining))
            return True

    def close(self) -> None:
        self.pause()
        with self._wpd_lock:
            if self._wpd_session is not None:
                self._wpd_session.close()
                self._wpd_session = None

    def get_wpd_session(self) -> WpdTransferSession:
        """Return the shared persistent WPD session so callers serialize MTP operations."""
        with self._wpd_lock:
            if self._wpd_session is None:
                self._wpd_session = WpdTransferSession()
            return self._wpd_session

    def _get_wpd_session(self) -> WpdTransferSession:
        return self.get_wpd_session()

    def cache_stats(self) -> tuple[int, int]:
        """Return (file_count, total_bytes) of thumbnails cached by this service."""
        return get_thumbnail_cache_stats(self.cache_dir)

    def clear_cache(self) -> int:
        """Delete all cached thumbnails in this service's cache directory."""
        return clear_thumbnail_cache(self.cache_dir)

    def _cache_key(self, item: MediaItem) -> str:
        raw_key = item.quick_hash or f"{item.path or item.uid}:{item.size}:{item.mtime}"
        return hashlib.blake2b(raw_key.encode("utf-8"), digest_size=16).hexdigest()

    def get_thumbnail_bytes(self, item: MediaItem) -> bytes | None:
        """Return cached or freshly generated JPEG thumbnail bytes, or None."""
        cache_file = self.cache_dir / f"{self._cache_key(item)}.jpg"
        if cache_file.exists():
            try:
                data = cache_file.read_bytes()
                if data.startswith(b"\xff\xd8"):
                    return data
            except OSError:
                pass

        if self.is_paused:
            return None

        # If RAW+JPG paired, prefer decoding the companion JPEG for blazing speed!
        wpd_target: MediaItem | None = None
        if item.companion and item.companion.path and item.companion.path.exists():
            target: Path | None = item.companion.path
            data = self._extract_photo(target)
            if data:
                self._write_cache(cache_file, data)
                return data
        elif item.path is not None and item.path.exists():
            target = item.path
            data = self._extract_from_path(target, item.media_type, orientation=item.orientation)
            if data:
                self._write_cache(cache_file, data)
                return data

        if item.companion and item.companion.wpd_device_path:
            wpd_target = item.companion
        elif item.wpd_device_path:
            wpd_target = item

        if wpd_target is not None:
            data = self._extract_wpd(wpd_target)
            if data:
                self._write_cache(cache_file, data)
            return data
        return None

    def _extract_from_path(self, path: Path, media_type: MediaType, *, orientation: int = 1) -> bytes | None:
        if media_type == MediaType.PHOTO:
            return self._extract_photo(path)
        if media_type == MediaType.RAW:
            return self._extract_raw(path, orientation=orientation)
        if media_type == MediaType.VIDEO:
            return self._extract_video(path)
        return None

    def _extract_wpd(self, item: MediaItem) -> bytes | None:
        if not item.wpd_device_path:
            return None
        with self._wpd_cond:
            if self.is_paused:
                return None
            self._wpd_inflight += 1
        try:
            session = self.get_wpd_session()
            raw_thumb = session.extract_thumbnail_bytes(
                device_path=item.wpd_device_path,
                folder_parts=item.wpd_folder_parts,
                item_path=item.wpd_item_path,
                shell_name=item.wpd_shell_name,
                filename=item.filename,
            )
            if raw_thumb:
                try:
                    with Image.open(io.BytesIO(raw_thumb)) as img:
                        return _resize_to_jpeg(img)
                except Exception:
                    pass

            # Fallback: stage smaller media temporarily, unless paused for an import/scan
            if self.is_paused or item.size > _MAX_WPD_THUMB_FALLBACK_BYTES:
                return None
            try:
                with tempfile.TemporaryDirectory() as tmp_dir:
                    tmp_file = session.copy_file(
                        device_path=item.wpd_device_path,
                        folder_parts=item.wpd_folder_parts,
                        item_path=item.wpd_item_path,
                        shell_name=item.wpd_shell_name,
                        filename=item.filename,
                        dest_dir=Path(tmp_dir),
                    )
                    return self._extract_from_path(tmp_file, item.media_type, orientation=item.orientation)
            except Exception:
                return None
        finally:
            with self._wpd_cond:
                self._wpd_inflight -= 1
                if self._wpd_inflight <= 0:
                    self._wpd_cond.notify_all()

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
                    **subprocess_no_window_kwargs(),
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
                    **subprocess_no_window_kwargs(),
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
