"""Media source scanner: walks folders/cameras, extracts EXIF, checks duplicates, pairs RAW+JPEG."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from .history import HistoryDB, compute_quick_hash
from .i18n import tr
from .metadata import ExifToolSession, extract_orig_number
from .models import MediaItem, MediaSource, MediaType, SourceType, classify_extension

_SYSTEM_DIRS_LOWER = frozenset({
    "$recycle.bin",
    "recycler",
    "system volume information",
    "lost+found",
    "android",
    "@eadir",
    "#recycle",
    "thmbnl",
    "canonmsc",
    "misc",
    "recovery",
})
_CAMERA_ROOT_DIRS_LOWER = frozenset({"dcim", "mp_root", "avchd"})
_GPHOTO_FILE_RE = re.compile(r"^#\d+\s+(\S+)\s+(?:rd\s+)?(\d+)\s+KB", re.IGNORECASE)


def _is_hidden_or_system_dir(name: str) -> bool:
    return name.startswith(".") or name.lower() in _SYSTEM_DIRS_LOWER


def _is_camera_gphoto_folder(folder_path: str) -> bool:
    parts = [p.lower() for p in folder_path.strip("/").split("/") if p]
    if any(p in _CAMERA_ROOT_DIRS_LOWER for p in parts):
        return True
    for i in range(len(parts) - 1):
        if parts[i] == "private" and parts[i + 1] in {"m4root", "avchd"}:
            return True
    return False


def _find_camera_roots(
    root: Path,
    *,
    ignore_system_hidden: bool,
    cancel: threading.Event,
) -> list[Path]:
    """Locate camera-specific folders (DCIM, PRIVATE/M4ROOT, PRIVATE/AVCHD, MP_ROOT) on a device."""
    if root.name.lower() in _CAMERA_ROOT_DIRS_LOWER:
        return [root]

    roots: list[Path] = []
    seen: set[Path] = set()

    def _add_root(p: Path) -> None:
        if p not in seen:
            seen.add(p)
            roots.append(p)

    def _scan_level(directory: Path, depth: int) -> None:
        if cancel.is_set() or depth > 2:
            return
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return

        for entry in entries:
            if cancel.is_set():
                break
            name = entry.name
            if ignore_system_hidden and _is_hidden_or_system_dir(name):
                continue
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue

            low = name.lower()
            epath = Path(entry.path)
            if low in _CAMERA_ROOT_DIRS_LOWER:
                _add_root(epath)
            elif low == "private":
                try:
                    with os.scandir(epath) as pit:
                        for sub in sorted(pit, key=lambda e: e.name):
                            if ignore_system_hidden and _is_hidden_or_system_dir(sub.name):
                                continue
                            if sub.name.lower() in {"m4root", "avchd"} and sub.is_dir(follow_symlinks=False):
                                _add_root(Path(sub.path))
                except OSError:
                    pass
            elif depth == 0:
                # One extra level for MTP storage containers (e.g. "Internal shared storage/DCIM")
                _scan_level(epath, depth + 1)

    _scan_level(root, 0)
    return roots


def _walk_local_media(
    roots: list[Path],
    cancel: threading.Event,
    *,
    ignore_system_hidden: bool = True,
) -> list[Path]:
    """Recursively collect supported media files under the given local/GVFS root directories."""
    found: list[Path] = []
    stack: list[Path] = list(reversed(roots))
    while stack:
        if cancel.is_set():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue

        subdirs: list[Path] = []
        for entry in entries:
            if cancel.is_set():
                break
            name = entry.name
            if ignore_system_hidden and _is_hidden_or_system_dir(name):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    if ignore_system_hidden and name.startswith("."):
                        continue
                    ext = Path(name).suffix
                    if classify_extension(ext) is not None:
                        found.append(Path(entry.path))
            except OSError:
                continue
        stack.extend(reversed(subdirs))
    return found


def pair_raw_and_jpeg(items: list[MediaItem]) -> list[MediaItem]:
    """Group RAW + JPEG files sharing the same parent folder and stem into single logical items."""
    by_key: dict[tuple[str, str], list[MediaItem]] = {}
    for item in items:
        parent = str(item.path.parent) if item.path else (item.gphoto_folder or "")
        by_key.setdefault((parent, item.stem.lower()), []).append(item)

    paired: list[MediaItem] = []
    for group in by_key.values():
        raws = [i for i in group if i.media_type == MediaType.RAW]
        jpegs = [i for i in group if i.media_type == MediaType.PHOTO and i.ext.lower() in {".jpg", ".jpeg", ".jpe"}]
        others = [i for i in group if i not in raws and i not in jpegs]

        if len(raws) == 1 and len(jpegs) == 1:
            primary = raws[0]
            comp = jpegs[0]
            # Inherit date/camera if one lacks EXIF
            if not primary.date_from_exif and comp.date_from_exif:
                primary.taken_at = comp.taken_at
                primary.date_from_exif = True
            if not primary.camera_model and comp.camera_model:
                primary.camera_model = comp.camera_model
            for attr in (
                "camera_make",
                "camera_model_short",
                "camera_short",
                "lens_model",
                "iso",
                "aperture",
                "shutter",
                "focal_length",
                "orig_number",
                "shutter_count",
            ):
                if not getattr(primary, attr) and getattr(comp, attr):
                    setattr(primary, attr, getattr(comp, attr))
            # Pair is duplicate only if both files were already imported
            primary.is_duplicate = primary.is_duplicate and comp.is_duplicate
            primary.selected = not primary.is_duplicate
            primary.companion = comp
            paired.append(primary)
            paired.extend(others)
        else:
            paired.extend(group)

    paired.sort(key=lambda i: (i.taken_at, i.filename.lower()))
    return paired


def _scan_gphoto2(
    source: MediaSource,
    history: HistoryDB,
    cancel: threading.Event,
    on_progress: Callable[[str, int, int], None] | None = None,
    *,
    camera_folders_only: bool = True,
    ignore_system_hidden: bool = True,
) -> list[MediaItem]:
    gphoto_bin = shutil.which("gphoto2")
    if not gphoto_bin or not source.gphoto_port:
        return []

    if on_progress:
        on_progress(tr("scan.reading_camera_list"), 0, 0)

    try:
        res = subprocess.run(
            [gphoto_bin, "--port", source.gphoto_port, "--list-files"],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []

    if res.returncode != 0:
        return []

    items: list[MediaItem] = []
    current_folder = "/"
    now = datetime.now()
    for line in res.stdout.splitlines():
        if cancel.is_set():
            break
        stripped = line.strip()
        if stripped.startswith("There are") and "in folder" in stripped:
            # Example: There are 12 files in folder '/DCIM/100MSDCF'.
            quote_start = stripped.find("'")
            quote_end = stripped.rfind("'")
            if 0 <= quote_start < quote_end:
                current_folder = stripped[quote_start + 1 : quote_end]
            continue

        match = _GPHOTO_FILE_RE.match(stripped)
        if not match:
            continue
        filename = match.group(1)
        if ignore_system_hidden:
            folder_parts = [p for p in current_folder.strip("/").split("/") if p]
            if filename.startswith(".") or any(_is_hidden_or_system_dir(p) for p in folder_parts):
                continue
        if camera_folders_only and not _is_camera_gphoto_folder(current_folder):
            continue
        size_kb = int(match.group(2))
        ext = Path(filename).suffix
        mtype = classify_extension(ext)
        if mtype is None:
            continue

        size_bytes = size_kb * 1024
        dup_dest = history.find_duplicate(
            file_size=size_bytes,
            orig_name=filename,
            taken_at="",
        )
        items.append(
            MediaItem(
                uid=f"gphoto2:{source.gphoto_port}:{current_folder}/{filename}",
                filename=filename,
                stem=Path(filename).stem,
                ext=ext,
                media_type=mtype,
                size=size_bytes,
                mtime=now.timestamp(),
                taken_at=now,
                gphoto_folder=current_folder,
                gphoto_name=filename,
                camera_model=source.name,
                orig_number=extract_orig_number(Path(filename).stem),
                is_duplicate=dup_dest is not None,
                duplicate_dest=dup_dest or "",
                selected=dup_dest is None,
            )
        )
    return items


def scan_source(
    source: MediaSource,
    *,
    exiftool: ExifToolSession,
    history: HistoryDB,
    pair_raw_jpeg: bool = True,
    camera_folders_only: bool = True,
    ignore_system_hidden: bool = True,
    cancel: threading.Event | None = None,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> list[MediaItem]:
    """Scan a folder, mounted drive, GVFS camera, or gphoto2 camera for media items."""
    stop = cancel or threading.Event()

    if source.source_type == SourceType.GPHOTO2:
        items = _scan_gphoto2(
            source,
            history,
            stop,
            on_progress,
            camera_folders_only=camera_folders_only,
            ignore_system_hidden=ignore_system_hidden,
        )
        return pair_raw_and_jpeg(items) if pair_raw_jpeg else items

    if source.path is None or not source.path.exists():
        return []

    if on_progress:
        on_progress(tr("scan.searching_media"), 0, 0)

    is_device = source.source_type in (SourceType.MOUNT, SourceType.GVFS)
    if is_device and camera_folders_only:
        roots = _find_camera_roots(
            source.path,
            ignore_system_hidden=ignore_system_hidden,
            cancel=stop,
        )
        if not roots or stop.is_set():
            return []
    else:
        roots = [source.path]

    paths = _walk_local_media(roots, stop, ignore_system_hidden=ignore_system_hidden)
    if stop.is_set():
        return []

    total = len(paths)
    if total == 0:
        return []

    if on_progress:
        on_progress(tr("scan.reading_exif", total=total), 0, total)

    meta_map = exiftool.extract_batch(paths)
    if stop.is_set():
        return []

    items: list[MediaItem] = []
    for idx, file_path in enumerate(paths, start=1):
        if stop.is_set():
            break
        try:
            st = file_path.stat()
        except OSError:
            continue

        ext = file_path.suffix
        mtype = classify_extension(ext)
        if mtype is None:
            continue

        meta = meta_map.get(file_path)
        try:
            fallback_dt = datetime.fromtimestamp(st.st_mtime)
        except (OSError, OverflowError, ValueError):
            fallback_dt = datetime.now()
        taken_at = meta.taken_at if (meta and meta.taken_at) else fallback_dt
        date_from_exif = bool(meta and meta.date_from_exif)
        camera_model = meta.camera_model if meta else ""

        qhash = ""
        try:
            qhash = compute_quick_hash(file_path, size=st.st_size)
        except OSError:
            pass

        dup_dest = history.find_duplicate(
            file_size=st.st_size,
            quick_hash=qhash,
            orig_name=file_path.name,
            taken_at=taken_at.isoformat(),
        )

        items.append(
            MediaItem(
                uid=str(file_path),
                filename=file_path.name,
                stem=file_path.stem,
                ext=ext,
                media_type=mtype,
                size=st.st_size,
                mtime=st.st_mtime,
                taken_at=taken_at,
                path=file_path,
                date_from_exif=date_from_exif,
                camera_model=camera_model,
                camera_make=meta.camera_make if meta else "",
                camera_model_short=meta.camera_model_short if meta else "",
                camera_short=meta.camera_short if meta else "",
                lens_model=meta.lens_model if meta else "",
                iso=meta.iso if meta else "",
                aperture=meta.aperture if meta else "",
                shutter=meta.shutter if meta else "",
                focal_length=meta.focal_length if meta else "",
                orig_number=(meta.orig_number if meta and meta.orig_number else extract_orig_number(file_path.stem)),
                shutter_count=meta.shutter_count if meta else "",
                orientation=meta.orientation if meta else 1,
                quick_hash=qhash,
                is_duplicate=dup_dest is not None,
                duplicate_dest=dup_dest or "",
                selected=dup_dest is None,
            )
        )

        if on_progress and (idx % 25 == 0 or idx == total):
            on_progress(tr("scan.checking_duplicates", idx=idx, total=total), idx, total)

    if pair_raw_jpeg:
        return pair_raw_and_jpeg(items)
    items.sort(key=lambda i: (i.taken_at, i.filename.lower()))
    return items
