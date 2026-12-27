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
from .metadata import ExifToolSession, extract_orig_number, shorten_camera_name
from .models import MediaItem, MediaSource, MediaType, SourceType, check_dest_missing, classify_extension
from .platform_utils import is_windows_hidden_or_system
from .wpd import scan_wpd_device

_SYSTEM_DIRS_LOWER = frozenset({
    "$recycle.bin",
    "recycler",
    "system volume information",
    "lost+found",
    "android",
    "@eadir",
    "#recycle",
    "__macosx",
    "thmbnl",
    "canonmsc",
    "misc",
    "recovery",
})
_CAMERA_ROOT_DIRS_LOWER = frozenset({"dcim", "mp_root", "avchd"})
_GPHOTO_FILE_RE = re.compile(r"^#\d+\s+(\S+)\s+(?:rd\s+)?(\d+)\s+KB", re.IGNORECASE)


def _is_hidden_or_system_dir(name: str) -> bool:
    return name.startswith(".") or name.lower() in _SYSTEM_DIRS_LOWER


def _should_skip_entry(entry: os.DirEntry[str], *, ignore_system_hidden: bool) -> bool:
    if not ignore_system_hidden:
        return False
    return _is_hidden_or_system_dir(entry.name) or is_windows_hidden_or_system(entry)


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
            if _should_skip_entry(entry, ignore_system_hidden=ignore_system_hidden):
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
                            if _should_skip_entry(sub, ignore_system_hidden=ignore_system_hidden):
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
    recursive: bool = True,
) -> list[Path]:
    """Collect supported media files under the given local/GVFS root directories."""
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
            if _should_skip_entry(entry, ignore_system_hidden=ignore_system_hidden):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if recursive:
                        subdirs.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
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
        if item.path:
            parent = str(item.path.parent)
        elif item.gphoto_folder:
            parent = item.gphoto_folder
        elif item.wpd_folder_parts:
            parent = "/".join(item.wpd_folder_parts)
        else:
            parent = ""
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
    scan_meta: dict[str, object] | None = None,
) -> list[MediaItem]:
    gphoto_bin = shutil.which("gphoto2")
    if not gphoto_bin or not source.gphoto_port:
        if scan_meta is not None:
            scan_meta["has_storage"] = False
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
        if scan_meta is not None:
            scan_meta["has_storage"] = False
        return []

    if res.returncode != 0:
        if scan_meta is not None:
            scan_meta["has_storage"] = False
        return []

    items: list[MediaItem] = []
    saw_non_root_folder = False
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
                if current_folder.strip("/"):
                    saw_non_root_folder = True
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
                dest_missing=check_dest_missing(dup_dest) if dup_dest else False,
                selected=dup_dest is None,
            )
        )
    if scan_meta is not None:
        scan_meta["has_storage"] = bool(items or saw_non_root_folder)
    return items


def _parse_wpd_timestamp(raw: object) -> tuple[datetime, bool]:
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone().replace(tzinfo=None)
            return dt, True
        except ValueError:
            pass
    return datetime.now(), False


_MIME_EXT_MAP: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/tiff": ".tiff",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/x-adobe-dng": ".dng",
    "image/x-canon-cr2": ".cr2",
    "image/x-canon-cr3": ".cr3",
    "image/x-nikon-nef": ".nef",
    "image/x-sony-arw": ".arw",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-msvideo": ".avi",
    "video/x-matroska": ".mkv",
    "video/webm": ".webm",
    "video/3gpp": ".3gp",
}


def _infer_ext_from_wpd_record(filename: str, rec: dict) -> str:
    ext = Path(filename).suffix
    if ext:
        return ext
    mime = str(rec.get("mime_type") or "").strip().lower()
    if mime in _MIME_EXT_MAP:
        return _MIME_EXT_MAP[mime]
    itype = str(rec.get("item_type") or "").strip().lower()
    if "jpeg" in itype or "jpg" in itype:
        return ".jpg"
    if "heic" in itype:
        return ".heic"
    if "png" in itype:
        return ".png"
    if "dng" in itype:
        return ".dng"
    if "mp4" in itype:
        return ".mp4"
    if "mov" in itype:
        return ".mov"
    if mime.startswith("image/"):
        return f".{mime.split('/', 1)[1]}"
    if mime.startswith("video/"):
        return f".{mime.split('/', 1)[1]}"
    return ""


def _scan_wpd(
    source: MediaSource,
    history: HistoryDB,
    cancel: threading.Event,
    on_progress: Callable[[str, int, int], None] | None = None,
    *,
    camera_folders_only: bool = True,
    ignore_system_hidden: bool = True,
    scan_meta: dict[str, object] | None = None,
) -> list[MediaItem]:
    if not source.wpd_device_path:
        if scan_meta is not None:
            scan_meta["has_storage"] = False
        return []
    if on_progress:
        on_progress(tr("scan.reading_camera_list"), 0, 0)

    def _on_count(cnt: int) -> None:
        if on_progress:
            on_progress(tr("scan.reading_exif", total=cnt), 0, 0)

    raw_items = scan_wpd_device(
        source.wpd_device_path,
        device_name=source.name,
        camera_folders_only=camera_folders_only,
        ignore_system_hidden=ignore_system_hidden,
        cancel=cancel,
        on_item_count=_on_count,
        scan_info=scan_meta,
    )
    items: list[MediaItem] = []
    for rec in raw_items:
        if cancel.is_set():
            break
        filename = str(rec.get("filename") or "").strip()
        if not filename:
            continue
        ext = _infer_ext_from_wpd_record(filename, rec)
        mtype = classify_extension(ext)
        if mtype is None:
            continue
        if not Path(filename).suffix and ext:
            filename = f"{filename}{ext}"
        try:
            size_bytes = max(0, int(rec.get("size") or 0))
        except (TypeError, ValueError):
            size_bytes = 0
        taken_at, has_date = _parse_wpd_timestamp(rec.get("taken_at"))
        make_s = str(rec.get("make") or "").strip()
        model_s = str(rec.get("model") or "").strip()
        cam_model = f"{make_s} {model_s}".strip() if (make_s or model_s) else source.name
        folder_parts = tuple(str(p) for p in (rec.get("folder_parts") or []) if str(p))
        item_path = str(rec.get("item_path") or "")
        shell_name = str(rec.get("shell_name") or filename)
        uid_part = item_path or ("/".join(folder_parts) + "/" + filename)

        dup_dest = history.find_duplicate(
            file_size=size_bytes,
            orig_name=filename,
            taken_at=taken_at.isoformat() if has_date else "",
        )
        items.append(
            MediaItem(
                uid=f"wpd:{source.wpd_device_path}:{uid_part}",
                filename=filename,
                stem=Path(filename).stem,
                ext=ext,
                media_type=mtype,
                size=size_bytes,
                mtime=taken_at.timestamp(),
                taken_at=taken_at,
                wpd_device_path=source.wpd_device_path,
                wpd_folder_parts=folder_parts,
                wpd_item_path=item_path or None,
                wpd_shell_name=shell_name,
                date_from_exif=has_date,
                camera_model=cam_model,
                camera_make=make_s,
                camera_model_short=model_s or source.name,
                camera_short=shorten_camera_name(make_s, model_s or source.name),
                orig_number=extract_orig_number(Path(filename).stem),
                is_duplicate=dup_dest is not None,
                duplicate_dest=dup_dest or "",
                dest_missing=check_dest_missing(dup_dest) if dup_dest else False,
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
    include_local_subfolders: bool = True,
    cancel: threading.Event | None = None,
    on_progress: Callable[[str, int, int], None] | None = None,
    scan_meta: dict[str, object] | None = None,
) -> list[MediaItem]:
    """Scan a folder, mounted drive, GVFS/WPD/MTP device, or gphoto2 camera for media items."""
    stop = cancel or threading.Event()

    if source.source_type == SourceType.WPD:
        items = _scan_wpd(
            source,
            history,
            stop,
            on_progress,
            camera_folders_only=camera_folders_only,
            ignore_system_hidden=ignore_system_hidden,
            scan_meta=scan_meta,
        )
        return pair_raw_and_jpeg(items) if pair_raw_jpeg else items

    if source.source_type == SourceType.GPHOTO2:
        items = _scan_gphoto2(
            source,
            history,
            stop,
            on_progress,
            camera_folders_only=camera_folders_only,
            ignore_system_hidden=ignore_system_hidden,
            scan_meta=scan_meta,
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

    recursive = True if is_device else include_local_subfolders
    paths = _walk_local_media(
        roots,
        stop,
        ignore_system_hidden=ignore_system_hidden,
        recursive=recursive,
    )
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
                dest_missing=check_dest_missing(dup_dest) if dup_dest else False,
                selected=dup_dest is None,
            )
        )

        if on_progress and (idx % 25 == 0 or idx == total):
            on_progress(tr("scan.checking_duplicates", idx=idx, total=total), idx, total)

    if pair_raw_jpeg:
        return pair_raw_and_jpeg(items)
    items.sort(key=lambda i: (i.taken_at, i.filename.lower()))
    return items
