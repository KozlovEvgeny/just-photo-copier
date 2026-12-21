"""Atomic, deduplicated media importer with progress & speed reporting."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import AppConfig
from .history import HistoryDB, compute_quick_hash
from .i18n import tr
from .metadata import ExifToolSession
from .models import MediaItem, MediaType, refresh_item_missing_status
from .platform_utils import subprocess_no_window_kwargs
from .templates import build_relative_subfolder, build_stem, resolve_collision_paths
from .wpd import WpdTransferSession

_COPY_BUF_SIZE = 1024 * 1024  # 1 MiB


@dataclass
class ImportProgress:
    current_index: int
    total_files: int
    bytes_copied: int
    total_bytes: int
    current_filename: str
    copied_files: int = 0
    speed_bps: float = 0.0
    eta_seconds: float | None = None


@dataclass
class ImportSummary:
    imported_count: int = 0
    skipped_duplicates: int = 0
    skipped_collisions: int = 0
    failed_count: int = 0
    cancelled: bool = False
    bytes_copied: int = 0
    elapsed_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _compute_blake2b(path: Path, *, cancel: threading.Event | None = None) -> tuple[str, int]:
    """Compute BLAKE2b-256 hex digest and byte count of ``path``."""
    hasher = hashlib.blake2b(digest_size=32)
    total = 0
    with path.open("rb") as fh:
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Import cancelled")
            chunk = fh.read(_COPY_BUF_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return hasher.hexdigest(), total


def _copy_with_hash(
    src: Path,
    dst: Path,
    *,
    cancel: threading.Event,
    verify_integrity: bool = True,
    on_chunk: Callable[[int], None] | None = None,
) -> str:
    """Atomically copy src -> dst via temporary file, optionally verifying written BLAKE2b."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.parent / f".{dst.name}.{os.getpid()}.part"
    hasher = hashlib.blake2b(digest_size=32)
    bytes_written = 0
    try:
        with src.open("rb") as f_in, tmp_path.open("wb") as f_out:
            while True:
                if cancel.is_set():
                    raise InterruptedError("Import cancelled")
                buf = f_in.read(_COPY_BUF_SIZE)
                if not buf:
                    break
                f_out.write(buf)
                hasher.update(buf)
                bytes_written += len(buf)
                if on_chunk:
                    on_chunk(len(buf))
            f_out.flush()
            os.fsync(f_out.fileno())
        src_hash = hasher.hexdigest()
        if tmp_path.stat().st_size != bytes_written:
            raise RuntimeError(tr("err.integrity_mismatch", filename=src.name))
        if verify_integrity:
            dest_hash, dest_bytes = _compute_blake2b(tmp_path, cancel=cancel)
            if dest_bytes != bytes_written or dest_hash != src_hash:
                raise RuntimeError(tr("err.integrity_mismatch", filename=src.name))
        try:
            shutil.copystat(src, tmp_path)
        except OSError:
            pass
        if sys.platform == "win32" and dst.exists():
            try:
                os.chmod(dst, 0o666)
            except OSError:
                pass
        tmp_path.replace(dst)
        return src_hash
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _finalize_downloaded_temp_file(
    tmp_out: Path,
    dst: Path,
    item: MediaItem,
    exiftool: ExifToolSession,
    *,
    verify_integrity: bool = True,
) -> tuple[str, str, int]:
    """Verify temp file size/hash, extract EXIF, and atomically move tmp_out -> dst."""
    try:
        with tmp_out.open("r+b") as fh:
            os.fsync(fh.fileno())
    except OSError:
        pass

    size = tmp_out.stat().st_size
    if verify_integrity and item.size > 0 and size != item.size:
        raise RuntimeError(tr("err.integrity_mismatch", filename=item.filename))

    meta = exiftool.extract_batch([tmp_out]).get(tmp_out)
    if meta and meta.taken_at:
        item.taken_at = meta.taken_at
        item.date_from_exif = True

    qhash = compute_quick_hash(tmp_out, size=size)
    full_hash, read_bytes = _compute_blake2b(tmp_out)
    if verify_integrity and read_bytes != size:
        raise RuntimeError(tr("err.integrity_mismatch", filename=item.filename))

    if sys.platform == "win32" and dst.exists():
        try:
            os.chmod(dst, 0o666)
        except OSError:
            pass
    tmp_out.replace(dst)
    return qhash, full_hash, size


def _download_gphoto2_file(
    item: MediaItem,
    port: str,
    dst: Path,
    exiftool: ExifToolSession,
    *,
    verify_integrity: bool = True,
) -> tuple[str, str, int]:
    """Download a single file via gphoto2 CLI into dst, returning (quick_hash, full_hash, size)."""
    gphoto_bin = shutil.which("gphoto2")
    if not gphoto_bin or not item.gphoto_folder or not item.gphoto_name:
        raise RuntimeError(tr("err.gphoto2_unavailable"))

    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(dst.parent)) as tmp_dir:
        tmp_out = Path(tmp_dir) / item.gphoto_name
        res = subprocess.run(
            [
                gphoto_bin,
                "--port", port,
                "--folder", item.gphoto_folder,
                "--get-file", item.gphoto_name,
                "--filename", str(tmp_out),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if res.returncode != 0 or not tmp_out.exists():
            err = res.stderr.strip() or res.stdout.strip() or tr("err.gphoto2_failed")
            raise RuntimeError(err)

        return _finalize_downloaded_temp_file(
            tmp_out,
            dst,
            item,
            exiftool,
            verify_integrity=verify_integrity,
        )


def _download_wpd_file(
    item: MediaItem,
    dst: Path,
    exiftool: ExifToolSession,
    wpd_session: WpdTransferSession,
    *,
    verify_integrity: bool = True,
) -> tuple[str, str, int]:
    """Download a single file from a Windows WPD/MTP device into dst."""
    if not item.wpd_device_path:
        raise RuntimeError(tr("err.no_local_path", filename=item.filename))

    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(dst.parent)) as tmp_dir:
        tmp_out = wpd_session.copy_file(
            device_path=item.wpd_device_path,
            folder_parts=item.wpd_folder_parts,
            item_path=item.wpd_item_path,
            shell_name=item.wpd_shell_name,
            filename=item.filename,
            dest_dir=Path(tmp_dir),
        )
        return _finalize_downloaded_temp_file(
            tmp_out,
            dst,
            item,
            exiftool,
            verify_integrity=verify_integrity,
        )


def _resolve_unit_destination_paths(
    item: MediaItem,
    config: AppConfig,
    *,
    seq: int,
    custom_label: str,
    reserved: set[Path],
    policy_override: str | None = None,
) -> list[Path] | None:
    """Compute final destination paths for ``item`` using active templates and collision policy."""
    unit_files = item.all_files
    is_video = item.media_type == MediaType.VIDEO
    base_dir = Path(
        config.effective_video_dest_dir() if is_video else config.photo_dest_dir
    ).expanduser()
    sub_tpl = config.video_subfolder_template if is_video else config.photo_subfolder_template
    name_tpl = config.video_filename_template if is_video else config.photo_filename_template

    subfolder = build_relative_subfolder(sub_tpl, item, seq=seq, custom_label=custom_label)
    stem = build_stem(name_tpl, item, seq=seq, custom_label=custom_label)
    target_dir = base_dir / subfolder
    extensions = [f.ext for f in unit_files]

    return resolve_collision_paths(
        target_dir,
        stem,
        extensions,
        policy=policy_override or config.collision_policy,
        reserved=reserved,
    )


def run_import(
    items: list[MediaItem],
    *,
    config: AppConfig,
    history: HistoryDB,
    exiftool: ExifToolSession,
    gphoto_port: str | None = None,
    wpd_session: WpdTransferSession | None = None,
    force_reimport: bool = False,
    custom_label: str = "",
    cancel: threading.Event | None = None,
    on_progress: Callable[[ImportProgress], None] | None = None,
) -> ImportSummary:
    """Import selected MediaItems into configured destination directories."""
    stop = cancel or threading.Event()
    summary = ImportSummary()
    skip_dups = config.skip_duplicates and not force_reimport
    selected = [item for item in items if item.selected]
    if not selected:
        return summary

    # Flatten eligible files that are expected to be copied
    total_files = 0
    total_bytes = 0
    for item in selected:
        if skip_dups and item.is_duplicate:
            continue
        for f_item in item.all_files:
            if skip_dups and f_item.is_duplicate:
                continue
            total_files += 1
            total_bytes += f_item.size

    reserved_paths: set[Path] = set()
    start_time = time.monotonic()
    bytes_done = 0
    file_idx = 0
    owns_wpd_session = wpd_session is None

    def _emit_progress(current_filename: str) -> None:
        if not on_progress:
            return
        elapsed = max(0.001, time.monotonic() - start_time)
        speed = bytes_done / elapsed
        remaining_bytes = max(0, total_bytes - bytes_done)
        if remaining_bytes == 0 and summary.imported_count >= total_files:
            eta: float | None = 0.0
        elif speed > 0 and bytes_done > 0:
            eta = remaining_bytes / speed
        else:
            eta = None
        on_progress(
            ImportProgress(
                current_index=file_idx,
                copied_files=summary.imported_count,
                total_files=total_files,
                bytes_copied=bytes_done,
                total_bytes=total_bytes,
                current_filename=current_filename,
                speed_bps=speed,
                eta_seconds=eta,
            )
        )

    try:
        for seq_num, item in enumerate(selected, start=1):
            if stop.is_set():
                summary.cancelled = True
                break

            if skip_dups and item.is_duplicate:
                summary.skipped_duplicates += len(item.all_files)
                continue

            unit_files = item.all_files
            dest_paths = _resolve_unit_destination_paths(
                item,
                config,
                seq=seq_num,
                custom_label=custom_label,
                reserved=reserved_paths,
            )
            if dest_paths is None:
                summary.skipped_collisions += len(unit_files)
                for f_item in unit_files:
                    if not (skip_dups and f_item.is_duplicate):
                        total_files = max(summary.imported_count, total_files - 1)
                        total_bytes = max(bytes_done, total_bytes - f_item.size)
                continue

            for f_item, dst_path in zip(unit_files, dest_paths):
                if stop.is_set():
                    summary.cancelled = True
                    break

                if skip_dups and f_item.is_duplicate:
                    summary.skipped_duplicates += 1
                    continue

                # Double-check history right before copying (catches intra-batch duplicates too)
                if skip_dups and f_item.quick_hash:
                    prev = history.find_duplicate(
                        file_size=f_item.size,
                        quick_hash=f_item.quick_hash,
                        orig_name=f_item.filename,
                        taken_at=f_item.taken_at.isoformat(),
                    )
                    if prev:
                        f_item.is_duplicate = True
                        f_item.duplicate_dest = prev
                        summary.skipped_duplicates += 1
                        total_files = max(summary.imported_count, total_files - 1)
                        total_bytes = max(bytes_done, total_bytes - f_item.size)
                        continue

                file_idx += 1
                _emit_progress(f_item.filename)

                try:
                    if f_item.path is not None:
                        def _chunk_cb(n: int) -> None:
                            nonlocal bytes_done
                            bytes_done += n
                            _emit_progress(f_item.filename)

                        full_hash = _copy_with_hash(
                            f_item.path,
                            dst_path,
                            cancel=stop,
                            verify_integrity=config.verify_integrity,
                            on_chunk=_chunk_cb,
                        )
                        qhash = f_item.quick_hash or compute_quick_hash(dst_path, size=f_item.size)
                        actual_size = f_item.size
                    elif f_item.wpd_device_path:
                        if wpd_session is None:
                            wpd_session = WpdTransferSession()
                            owns_wpd_session = True
                        qhash, full_hash, actual_size = _download_wpd_file(
                            f_item,
                            dst_path,
                            exiftool,
                            wpd_session,
                            verify_integrity=config.verify_integrity,
                        )
                        bytes_done += actual_size
                    elif gphoto_port:
                        qhash, full_hash, actual_size = _download_gphoto2_file(
                            f_item,
                            gphoto_port,
                            dst_path,
                            exiftool,
                            verify_integrity=config.verify_integrity,
                        )
                        bytes_done += actual_size
                    else:
                        raise RuntimeError(tr("err.no_local_path", filename=f_item.filename))

                    reserved_paths.add(dst_path)
                    history.record_import(
                        quick_hash=qhash,
                        full_hash=full_hash,
                        file_size=actual_size,
                        orig_name=f_item.filename,
                        taken_at=f_item.taken_at.isoformat(),
                        dest_path=str(dst_path),
                    )
                    f_item.is_duplicate = True
                    f_item.duplicate_dest = str(dst_path)
                    refresh_item_missing_status(f_item)
                    f_item.copy_failed = False
                    f_item.copy_error = ""
                    f_item.selected = False
                    summary.imported_count += 1
                    _emit_progress(f_item.filename)
                except InterruptedError:
                    summary.cancelled = True
                    break
                except Exception as exc:
                    err_text = str(exc) or exc.__class__.__name__
                    f_item.copy_failed = True
                    f_item.copy_error = err_text
                    summary.failed_count += 1
                    summary.errors.append(f"{f_item.filename}: {err_text}")
    finally:
        if owns_wpd_session and wpd_session is not None:
            wpd_session.close()

    summary.bytes_copied = bytes_done
    summary.elapsed_seconds = time.monotonic() - start_time
    return summary


def mark_items_as_imported(
    items: list[MediaItem],
    *,
    history: HistoryDB,
    config: AppConfig | None = None,
    custom_label: str = "",
    require_selected: bool = True,
) -> int:
    """Record items in HistoryDB as already imported without copying files.

    Computes ``dest_path`` using the active destination directories, templates, and
    collision rules from ``config`` (identical to ``run_import``) without writing files.
    Returns the number of newly marked underlying files.
    """
    selected = [item for item in items if item.selected] if require_selected else list(items)
    if not selected:
        return 0

    cfg = config or AppConfig()
    reserved_paths: set[Path] = set()
    rows: list[tuple[str, str, int, str, str, str]] = []
    marked_files = 0
    for seq_num, item in enumerate(selected, start=1):
        dest_paths = _resolve_unit_destination_paths(
            item,
            cfg,
            seq=seq_num,
            custom_label=custom_label,
            reserved=reserved_paths,
        )
        if dest_paths is None:
            # With collision_policy='skip', fall back to the direct template path so the item can still be marked.
            dest_paths = _resolve_unit_destination_paths(
                item,
                cfg,
                seq=seq_num,
                custom_label=custom_label,
                reserved=reserved_paths,
                policy_override="overwrite",
            ) or []

        for f_item, dst_path in zip(item.all_files, dest_paths):
            qhash = f_item.quick_hash
            if not qhash and f_item.path is not None and f_item.path.exists():
                try:
                    qhash = compute_quick_hash(f_item.path, size=f_item.size)
                    f_item.quick_hash = qhash
                except OSError:
                    qhash = ""

            reserved_paths.add(dst_path)
            dest_marker = str(dst_path)
            rows.append(
                (
                    qhash,
                    "",
                    f_item.size,
                    f_item.filename,
                    f_item.taken_at.isoformat(),
                    dest_marker,
                )
            )
            marked_files += 1

            f_item.is_duplicate = True
            f_item.duplicate_dest = dest_marker
            refresh_item_missing_status(f_item)
            f_item.copy_failed = False
            f_item.copy_error = ""

        item.selected = False

    history.record_imports_batch(rows)
    return marked_files


def unmark_items_as_imported(
    items: list[MediaItem],
    *,
    history: HistoryDB,
    require_selected: bool = True,
) -> int:
    """Remove items from HistoryDB and clear their “Downloaded” state.

    Returns the number of unmarked underlying files whose state or DB rows were cleared.
    """
    selected = [item for item in items if item.selected] if require_selected else list(items)
    if not selected:
        return 0

    rows: list[tuple[str, str, int, str, str]] = []
    unmarked_files = 0
    for item in selected:
        for f_item in item.all_files:
            qhash = f_item.quick_hash
            if not qhash and f_item.path is not None and f_item.path.exists():
                try:
                    qhash = compute_quick_hash(f_item.path, size=f_item.size)
                    f_item.quick_hash = qhash
                except OSError:
                    qhash = ""

            rows.append((qhash, "", f_item.size, f_item.filename, f_item.taken_at.isoformat()))
            if f_item.is_duplicate or f_item.duplicate_dest:
                unmarked_files += 1
            f_item.is_duplicate = False
            f_item.duplicate_dest = ""
            f_item.dest_missing = False

    history.delete_imports_batch(rows)
    return unmarked_files
