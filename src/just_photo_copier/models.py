"""Core data models and extension registries for Just Photo Copier."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any


class MediaType(str, Enum):
    PHOTO = "photo"
    RAW = "raw"
    VIDEO = "video"


class SourceType(str, Enum):
    FOLDER = "folder"
    MOUNT = "mount"
    GVFS = "gvfs"
    GPHOTO2 = "gphoto2"
    WPD = "wpd"


PHOTO_EXTENSIONS: frozenset[str] = frozenset({
    ".jpg", ".jpeg", ".jpe",
    ".png",
    ".heic", ".heif",
    ".tif", ".tiff",
    ".webp",
    ".avif",
})

RAW_EXTENSIONS: frozenset[str] = frozenset({
    ".3fr", ".ari", ".arw", ".bay", ".cr2", ".cr3", ".crw",
    ".dcr", ".dng", ".erf", ".fff", ".iiq", ".k25", ".kdc",
    ".mef", ".mos", ".mrw", ".nef", ".nrw", ".orf", ".ori",
    ".pef", ".ptx", ".pxn", ".raf", ".raw", ".rw2", ".rwl",
    ".sr2", ".srf", ".srw", ".x3f",
})

VIDEO_EXTENSIONS: frozenset[str] = frozenset({
    ".mp4", ".m4v", ".mov", ".mts", ".m2ts", ".ts",
    ".avi", ".mkv", ".webm", ".3gp", ".mpg", ".mpeg",
    ".insv", ".lrv",
})


def classify_extension(ext: str) -> MediaType | None:
    """Return MediaType for a file extension (with or without leading dot)."""
    norm = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if norm in RAW_EXTENSIONS:
        return MediaType.RAW
    if norm in PHOTO_EXTENSIONS:
        return MediaType.PHOTO
    if norm in VIDEO_EXTENSIONS:
        return MediaType.VIDEO
    return None


@dataclass
class MediaSource:
    """Represents a detectable device, camera, or folder source."""

    id: str
    name: str
    subtitle: str
    source_type: SourceType
    path: Path | None = None
    uri: str | None = None
    gphoto_port: str | None = None
    wpd_device_path: str | None = None
    is_mounted: bool = True
    has_dcim: bool = False
    gio_ref: Any = field(default=None, repr=False, compare=False)


@dataclass
class MediaItem:
    """Represents a media file (or paired RAW+JPEG unit) ready for inspection/import."""

    uid: str
    filename: str
    stem: str
    ext: str
    media_type: MediaType
    size: int
    mtime: float
    taken_at: datetime
    path: Path | None = None
    gio_uri: str | None = None
    gphoto_folder: str | None = None
    gphoto_name: str | None = None
    wpd_device_path: str | None = None
    wpd_folder_parts: tuple[str, ...] = ()
    wpd_item_path: str | None = None
    wpd_shell_name: str | None = None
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
    quick_hash: str = ""
    is_duplicate: bool = False
    duplicate_dest: str = ""
    dest_missing: bool = False
    copy_failed: bool = False
    copy_error: str = ""
    selected: bool = True
    companion: MediaItem | None = None

    @property
    def is_paired(self) -> bool:
        return self.companion is not None

    @property
    def total_size(self) -> int:
        return self.size + (self.companion.size if self.companion else 0)

    @property
    def badge_label(self) -> str:
        if self.companion is not None:
            return "RAW+JPG"
        if self.media_type == MediaType.RAW:
            return self.ext.lstrip(".").upper() or "RAW"
        if self.media_type == MediaType.VIDEO:
            return "VIDEO"
        return self.ext.lstrip(".").upper() or "JPG"

    @property
    def all_files(self) -> list[MediaItem]:
        if self.companion is not None:
            return [self, self.companion]
        return [self]

    @property
    def has_copy_error(self) -> bool:
        return self.copy_failed or (self.companion is not None and self.companion.copy_failed)

    @property
    def copy_error_message(self) -> str:
        parts = [f.copy_error for f in self.all_files if f.copy_failed and f.copy_error]
        return "; ".join(parts)

    @property
    def is_missing_dest(self) -> bool:
        return any(f.is_duplicate and f.dest_missing for f in self.all_files)

    @property
    def missing_dest_paths(self) -> list[str]:
        return [
            f.duplicate_dest
            for f in self.all_files
            if f.is_duplicate and f.dest_missing and f.duplicate_dest
        ]


def check_dest_missing(dest_path: str) -> bool:
    """Return True if a recorded destination path does not exist as a file on disk."""
    cleaned = (dest_path or "").strip()
    if not cleaned:
        return False
    try:
        return not Path(cleaned).is_file()
    except OSError:
        return True


def refresh_item_missing_status(item: MediaItem) -> None:
    """Refresh ``dest_missing`` flags on ``item`` and its companion file."""
    for f_item in item.all_files:
        f_item.dest_missing = (
            check_dest_missing(f_item.duplicate_dest) if f_item.is_duplicate else False
        )
