"""End-to-end tests for scanning, RAW+JPEG pairing, importing, and duplicate skipping."""

from pathlib import Path

import pytest
from PIL import Image

from just_photo_copier.config import AppConfig
from just_photo_copier.devices import format_eta
from just_photo_copier.history import HistoryDB
from just_photo_copier.importer import (
    ImportProgress,
    mark_items_as_imported,
    run_import,
    unmark_items_as_imported,
)
from just_photo_copier.metadata import ExifToolSession
from just_photo_copier.models import MediaSource, MediaType, SourceType
from just_photo_copier.scanner import scan_source


def _make_jpeg(path: Path, dt: str, color: tuple[int, int, int] = (200, 100, 50)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (100, 80), color=color)
    exif = img.getexif()
    exif[36867] = dt
    exif[272] = "TestCam"
    img.save(path, exif=exif)


def test_scan_pair_import_and_skip_duplicates(tmp_path: Path) -> None:
    card = tmp_path / "SD_CARD" / "DCIM" / "100CANON"
    card.mkdir(parents=True)

    # Paired RAW + JPEG
    _make_jpeg(card / "IMG_0001.JPG", "2026:03:10 11:22:33", (255, 0, 0))
    (card / "IMG_0001.CR3").write_bytes(b"RAWDATA_0001" * 100)

    # Standalone JPEG
    _make_jpeg(card / "IMG_0002.JPG", "2026:03:11 12:00:00", (0, 255, 0))

    # Video file
    (card / "CLIP_0003.MP4").write_bytes(b"MP4DATA_0003" * 200)

    # Ignored file
    (card / "README.TXT").write_text("ignore me", encoding="utf-8")

    dest = tmp_path / "Pictures"
    cfg = AppConfig(
        photo_dest_dir=str(dest),
        photo_subfolder_template="{YYYY}/{YYYY}-{MM}-{DD}",
        photo_filename_template="{orig}",
        video_subfolder_template="{YYYY}/{YYYY}-{MM}-{DD}",
        video_filename_template="{orig}",
        pair_raw_jpeg=True,
        skip_duplicates=True,
    )
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()

    try:
        source = MediaSource(
            id="folder:card",
            name="SD_CARD",
            subtitle=str(card),
            source_type=SourceType.FOLDER,
            path=tmp_path / "SD_CARD",
        )
        items = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        assert len(items) == 3  # 1 paired RAW+JPG, 1 JPG, 1 MP4

        paired = [i for i in items if i.is_paired]
        assert len(paired) == 1
        assert paired[0].badge_label == "RAW+JPG"
        # Companion JPEG shares EXIF date 2026-03-10 with RAW
        assert paired[0].taken_at.year == 2026
        assert paired[0].taken_at.month == 3
        assert paired[0].taken_at.day == 10

        videos = [i for i in items if i.media_type == MediaType.VIDEO]
        assert len(videos) == 1

        summary = run_import(items, config=cfg, history=history, exiftool=exiftool)
        assert summary.imported_count == 4  # CR3 + JPG + JPG + MP4
        assert summary.failed_count == 0
        assert (dest / "2026" / "2026-03-10" / "IMG_0001.CR3").exists()
        assert (dest / "2026" / "2026-03-10" / "IMG_0001.JPG").exists()
        assert (dest / "2026" / "2026-03-11" / "IMG_0002.JPG").exists()

        # Re-scan must mark all items as duplicates and deselected by default
        rescan = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        assert len(rescan) == 3
        assert all(i.is_duplicate for i in rescan)
        assert all(not i.selected for i in rescan)

        # Even if user selects them again, skip_duplicates=True skips them
        for i in rescan:
            i.selected = True
        summary2 = run_import(rescan, config=cfg, history=history, exiftool=exiftool)
        assert summary2.imported_count == 0
        assert summary2.skipped_duplicates == 4

        # With force_reimport=True (or skip_duplicates=False), already-imported files can be re-downloaded
        for i in rescan:
            i.selected = True
        summary3 = run_import(rescan, config=cfg, history=history, exiftool=exiftool, force_reimport=True)
        assert summary3.imported_count == 4
        assert summary3.skipped_duplicates == 0
        assert (dest / "2026" / "2026-03-11" / "IMG_0002_1.JPG").exists()
    finally:
        exiftool.close()
        history.close()


def test_mark_items_as_imported(tmp_path: Path) -> None:
    card = tmp_path / "SD_CARD" / "DCIM"
    dest_dir = tmp_path / "PICTURES"
    _make_jpeg(card / "IMG_0010.JPG", "2026:05:01 10:00:00", (10, 20, 30))
    (card / "IMG_0010.CR3").write_bytes(b"RAWDATA_0010" * 50)
    _make_jpeg(card / "IMG_0011.JPG", "2026:05:01 10:05:00", (40, 50, 60))

    cfg = AppConfig(
        photo_dest_dir=str(dest_dir),
        photo_subfolder_template="{YYYY}/{YYYY}-{MM}-{DD}_{label}",
        photo_filename_template="{orig}_{label}",
        collision_policy="rename",
    )

    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    try:
        source = MediaSource(
            id="folder:card",
            name="SD_CARD",
            subtitle=str(card),
            source_type=SourceType.FOLDER,
            path=tmp_path / "SD_CARD",
        )
        items = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        assert len(items) == 2

        # Select only the paired item to mark as already downloaded
        items[0].selected = True
        items[1].selected = False
        marked = mark_items_as_imported(
            items, history=history, config=cfg, custom_label="Trip"
        )
        assert marked == 2  # CR3 + JPG
        assert items[0].is_duplicate is True
        assert items[0].selected is False
        assert items[1].is_duplicate is False

        # No physical copy happened
        assert not dest_dir.exists()

        expected_jpg = dest_dir / "2026" / "2026-05-01_Trip" / "IMG_0010_Trip.JPG"
        expected_cr3 = dest_dir / "2026" / "2026-05-01_Trip" / "IMG_0010_Trip.CR3"
        recorded_dests = {
            row[0]: row[1]
            for row in history._conn.execute("SELECT orig_name, dest_path FROM imported_files").fetchall()
        }
        assert recorded_dests == {
            "IMG_0010.JPG": str(expected_jpg),
            "IMG_0010.CR3": str(expected_cr3),
        }

        # Collision rules apply cleanly without creating files: existing target yields _1
        expected_colliding = dest_dir / "2026" / "2026-05-01_Trip" / "IMG_0011_Trip.JPG"
        expected_colliding.parent.mkdir(parents=True, exist_ok=True)
        expected_colliding.write_bytes(b"already-there")
        items[1].selected = True
        marked2 = mark_items_as_imported(
            [items[1]], history=history, config=cfg, custom_label="Trip"
        )
        assert marked2 == 1
        expected_renamed = dest_dir / "2026" / "2026-05-01_Trip" / "IMG_0011_Trip_1.JPG"
        assert items[1].duplicate_dest == str(expected_renamed)
        assert not expected_renamed.exists()

        # Re-scanning sees the marked pair and second item as already downloaded
        rescan = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        by_name = {i.stem: i for i in rescan}
        assert by_name["IMG_0010"].is_duplicate is True
        assert by_name["IMG_0010"].duplicate_dest == str(expected_cr3)
        assert by_name["IMG_0010"].companion is not None
        assert by_name["IMG_0010"].companion.duplicate_dest == str(expected_jpg)
        assert by_name["IMG_0010"].selected is False
        assert by_name["IMG_0011"].is_duplicate is True
        assert by_name["IMG_0011"].duplicate_dest == str(expected_renamed)
        assert by_name["IMG_0011"].selected is False
        assert history.count() == 3

        # Re-marking with a different label replaces old rows cleanly (count remains 3)
        by_name["IMG_0011"].selected = True
        mark_items_as_imported(
            [by_name["IMG_0011"]], history=history, config=cfg, custom_label="Final"
        )
        assert history.count() == 3
        expected_remarked = dest_dir / "2026" / "2026-05-01_Final" / "IMG_0011_Final.JPG"
        assert by_name["IMG_0011"].duplicate_dest == str(expected_remarked)

        # Re-importing replaces old row without creating duplicates (count remains 3)
        by_name["IMG_0011"].selected = True
        summary = run_import(
            [by_name["IMG_0011"]],
            config=cfg,
            history=history,
            exiftool=exiftool,
            force_reimport=True,
            custom_label="Copy",
        )
        assert summary.imported_count == 1
        assert history.count() == 3
        expected_copied = dest_dir / "2026" / "2026-05-01_Copy" / "IMG_0011_Copy.JPG"
        assert by_name["IMG_0011"].duplicate_dest == str(expected_copied)
        rescan2 = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        by_name2 = {i.stem: i for i in rescan2}
        assert by_name2["IMG_0011"].duplicate_dest == str(expected_copied)
        # IMG_0011 was copied to disk -> not missing; IMG_0010 was marked without copying -> missing
        assert by_name2["IMG_0011"].is_missing_dest is False
        assert by_name2["IMG_0010"].is_missing_dest is True

        # Removing the copied file on disk flips is_missing_dest to True on scan
        expected_copied.unlink()
        rescan_deleted = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        assert {i.stem: i for i in rescan_deleted}["IMG_0011"].is_missing_dest is True

        # Unmarking clears duplicate state and removes DB rows cleanly (even when require_selected=False)
        unmarked = unmark_items_as_imported(
            [by_name2["IMG_0010"], by_name2["IMG_0011"]],
            history=history,
            require_selected=False,
        )
        assert unmarked == 3
        assert history.count() == 0
        assert not by_name2["IMG_0010"].is_duplicate
        assert by_name2["IMG_0010"].duplicate_dest == ""
        rescan3 = scan_source(source, exiftool=exiftool, history=history, pair_raw_jpeg=True)
        assert all(not item.is_duplicate for item in rescan3)
    finally:
        exiftool.close()
        history.close()


def test_device_camera_folders_and_system_hidden_filters(tmp_path: Path) -> None:
    card = tmp_path / "SD_CARD"
    _make_jpeg(card / "DCIM" / "100MSDCF" / "DSC0001.JPG", "2026:06:01 10:00:00", (10, 20, 30))
    (card / "PRIVATE" / "M4ROOT" / "CLIP").mkdir(parents=True)
    (card / "PRIVATE" / "M4ROOT" / "CLIP" / "C0001.MP4").write_bytes(b"MP4" * 50)
    # System/thumbnail folder inside M4ROOT must be ignored when ignore_system_hidden=True
    _make_jpeg(card / "PRIVATE" / "M4ROOT" / "THMBNL" / "C0001T01.JPG", "2026:06:01 10:00:00", (90, 90, 90))
    # Hidden folder inside DCIM
    _make_jpeg(card / "DCIM" / ".thumbnails" / "thumb.jpg", "2026:06:01 10:00:00", (50, 50, 50))
    # Non-camera folders and system folders at root
    _make_jpeg(card / "Wallpapers" / "wall.jpg", "2026:06:01 10:00:00", (70, 80, 90))
    _make_jpeg(card / ".Trash-1000" / "trashed.jpg", "2026:06:01 10:00:00", (80, 80, 80))
    _make_jpeg(card / "System Volume Information" / "sys.jpg", "2026:06:01 10:00:00", (80, 80, 80))
    _make_jpeg(card / "Android" / "data" / "app.jpg", "2026:06:01 10:00:00", (80, 80, 80))

    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    try:
        mount_src = MediaSource(
            id="mount:card",
            name="SD_CARD",
            subtitle=str(card),
            source_type=SourceType.MOUNT,
            path=card,
        )

        # Default: camera_folders_only=True, ignore_system_hidden=True
        default_items = scan_source(
            mount_src,
            exiftool=exiftool,
            history=history,
            camera_folders_only=True,
            ignore_system_hidden=True,
        )
        assert {i.filename for i in default_items} == {"DSC0001.JPG", "C0001.MP4"}

        # camera_folders_only=False, ignore_system_hidden=True -> includes Wallpapers, still ignores system/hidden
        all_non_sys = scan_source(
            mount_src,
            exiftool=exiftool,
            history=history,
            camera_folders_only=False,
            ignore_system_hidden=True,
        )
        assert {i.filename for i in all_non_sys} == {"DSC0001.JPG", "C0001.MP4", "wall.jpg"}

        # camera_folders_only=False, ignore_system_hidden=False -> includes everything
        everything = scan_source(
            mount_src,
            exiftool=exiftool,
            history=history,
            camera_folders_only=False,
            ignore_system_hidden=False,
        )
        assert {i.filename for i in everything} == {
            "DSC0001.JPG",
            "C0001.MP4",
            "C0001T01.JPG",
            "thumb.jpg",
            "wall.jpg",
            "trashed.jpg",
            "sys.jpg",
            "app.jpg",
        }

        # MTP phone nested storage container ("Internal shared storage/DCIM")
        mtp_root = tmp_path / "MTP_PHONE"
        _make_jpeg(mtp_root / "Internal shared storage" / "DCIM" / "Camera" / "PXL_1.JPG", "2026:06:01 11:00:00")
        _make_jpeg(mtp_root / "Internal shared storage" / "Download" / "meme.jpg", "2026:06:01 11:00:00")
        mtp_src = MediaSource(
            id="gvfs:phone",
            name="Pixel",
            subtitle=str(mtp_root),
            source_type=SourceType.GVFS,
            path=mtp_root,
        )
        mtp_items = scan_source(
            mtp_src,
            exiftool=exiftool,
            history=history,
            camera_folders_only=True,
            ignore_system_hidden=True,
        )
        assert [i.filename for i in mtp_items] == ["PXL_1.JPG"]
    finally:
        exiftool.close()
        history.close()


def test_import_with_custom_label_and_empty_label(tmp_path: Path) -> None:
    card = tmp_path / "CARD"
    _make_jpeg(card / "IMG_1.JPG", "2026:07:15 12:00:00", (10, 20, 30))
    _make_jpeg(card / "IMG_2.JPG", "2026:07:15 12:05:00", (40, 50, 60))

    dest = tmp_path / "Out"
    cfg = AppConfig(
        photo_dest_dir=str(dest),
        photo_subfolder_template="{YYYY}/{YYYY}-{MM}-{DD}_{label}",
        photo_filename_template="{orig}",
    )
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    try:
        src = MediaSource(id="folder:c", name="CARD", subtitle=str(card), source_type=SourceType.FOLDER, path=card)
        items = scan_source(src, exiftool=exiftool, history=history)
        items[1].selected = False

        # Import first file with label
        sum1 = run_import(items, config=cfg, history=history, exiftool=exiftool, custom_label="Кавказ")
        assert sum1.imported_count == 1
        assert (dest / "2026" / "2026-07-15_Кавказ" / "IMG_1.JPG").exists()

        # Import second file with empty label -> separator '_' removed cleanly
        items[1].selected = True
        sum2 = run_import(items, config=cfg, history=history, exiftool=exiftool, custom_label="")
        assert sum2.imported_count == 1
        assert (dest / "2026" / "2026-07-15" / "IMG_2.JPG").exists()
    finally:
        exiftool.close()
        history.close()


def test_import_burst_series_renaming(tmp_path: Path) -> None:
    card = tmp_path / "BURST_CARD"
    _make_jpeg(card / "IMG_2450_1.JPG", "2026:08:01 15:00:00", (10, 10, 10))
    _make_jpeg(card / "IMG_2450_2.JPG", "2026:08:01 15:00:00", (20, 20, 20))
    _make_jpeg(card / "IMG_2450_03.JPG", "2026:08:01 15:00:00", (30, 30, 30))

    dest = tmp_path / "Out"
    cfg = AppConfig(
        photo_dest_dir=str(dest),
        photo_subfolder_template="{YYYY}-{MM}-{DD}",
        photo_filename_template="{YYYY}{MM}{DD}_{HH}{mm}{ss}_{num}",
    )
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    try:
        src = MediaSource(id="folder:b", name="BURST", subtitle=str(card), source_type=SourceType.FOLDER, path=card)
        items = scan_source(src, exiftool=exiftool, history=history)
        progress_events: list[ImportProgress] = []
        summary = run_import(
            items,
            config=cfg,
            history=history,
            exiftool=exiftool,
            on_progress=progress_events.append,
        )
        assert summary.imported_count == 3
        assert (dest / "2026-08-01" / "20260801_150000_2450-1.JPG").exists()
        assert (dest / "2026-08-01" / "20260801_150000_2450-2.JPG").exists()
        assert (dest / "2026-08-01" / "20260801_150000_2450-03.JPG").exists()

        assert progress_events
        last = progress_events[-1]
        assert last.copied_files == 3
        assert last.total_files == 3
        assert last.speed_bps > 0
        assert last.eta_seconds == 0.0
        assert format_eta(None) == "calculating…"
        assert format_eta(12.2) == "12 sec"
        assert format_eta(135.0) == "2 min 15 sec"
        assert format_eta(3665.0) == "1 hr 01 min"
    finally:
        exiftool.close()
        history.close()


def test_post_copy_integrity_verification_marks_errors_and_clears_on_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from just_photo_copier import importer as imp_mod

    card = tmp_path / "CARD"
    _make_jpeg(card / "IMG_OK.JPG", "2026:09:01 10:00:00", (10, 200, 10))
    _make_jpeg(card / "IMG_BAD.JPG", "2026:09:01 10:01:00", (200, 10, 10))

    dest = tmp_path / "Out"
    cfg = AppConfig(
        photo_dest_dir=str(dest),
        photo_subfolder_template="{YYYY}",
        photo_filename_template="{orig}",
        verify_integrity=True,
    )
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession(exiftool_bin="")

    try:
        src = MediaSource(id="folder:c", name="CARD", subtitle=str(card), source_type=SourceType.FOLDER, path=card)
        items = scan_source(src, exiftool=exiftool, history=history)
        by_name = {i.filename: i for i in items}
        assert len(items) == 2

        real_compute = imp_mod._compute_blake2b
        verify_calls: list[str] = []

        def corrupt_on_bad(path: Path, *, cancel=None):
            verify_calls.append(path.name)
            digest, size = real_compute(path, cancel=cancel)
            if "IMG_BAD.JPG" in path.name:
                return ("0" * 64, size)
            return digest, size

        monkeypatch.setattr(imp_mod, "_compute_blake2b", corrupt_on_bad)

        sum1 = imp_mod.run_import(items, config=cfg, history=history, exiftool=exiftool)
        assert sum1.imported_count == 1
        assert sum1.failed_count == 1
        assert len(verify_calls) == 2  # Both files verified when verify_integrity=True

        ok_item = by_name["IMG_OK.JPG"]
        bad_item = by_name["IMG_BAD.JPG"]
        assert not ok_item.copy_failed
        assert not ok_item.has_copy_error
        assert ok_item.is_duplicate is True

        assert bad_item.copy_failed is True
        assert bad_item.has_copy_error is True
        assert "IMG_BAD.JPG" in bad_item.copy_error_message
        assert bad_item.is_duplicate is False
        assert (dest / "2026" / "IMG_OK.JPG").is_file()
        assert not (dest / "2026" / "IMG_BAD.JPG").exists()
        assert not list((dest / "2026").glob(".*.part"))

        # Retry with working verification clears error mark cleanly
        monkeypatch.setattr(imp_mod, "_compute_blake2b", real_compute)
        for it in items:
            it.selected = it.has_copy_error
        sum2 = imp_mod.run_import(items, config=cfg, history=history, exiftool=exiftool)
        assert sum2.imported_count == 1
        assert sum2.failed_count == 0
        assert bad_item.copy_failed is False
        assert bad_item.has_copy_error is False
        assert bad_item.copy_error == ""
        assert bad_item.is_duplicate is True
        assert (dest / "2026" / "IMG_BAD.JPG").is_file()

        # When verify_integrity=False, _compute_blake2b readback is skipped
        _make_jpeg(card / "IMG_FAST.JPG", "2026:09:01 10:02:00", (10, 10, 200))
        items2 = scan_source(src, exiftool=exiftool, history=history)
        cfg.verify_integrity = False
        called_disabled: list[str] = []
        monkeypatch.setattr(
            imp_mod,
            "_compute_blake2b",
            lambda p, **_kw: called_disabled.append(p.name) or real_compute(p),
        )
        sum3 = imp_mod.run_import(items2, config=cfg, history=history, exiftool=exiftool)
        assert sum3.imported_count == 1
        assert called_disabled == []
    finally:
        exiftool.close()
        history.close()


def test_parallel_small_files_import_caches_dirs_batches_db_and_throttles_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multi-file local import copies via worker pool, caches mkdir, batches DB commits, and preserves mtime."""
    import os
    from datetime import datetime
    from just_photo_copier import importer as imp_mod
    from just_photo_copier.models import MediaItem

    card = tmp_path / "CARD"
    card.mkdir()
    dest = tmp_path / "OUT"
    cfg = AppConfig(
        photo_dest_dir=str(dest),
        photo_subfolder_template="{YYYY}/{YYYY}-{MM}",
        photo_filename_template="{orig}",
        verify_integrity=True,
    )
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession(exiftool_bin="")

    try:
        dt = datetime(2026, 10, 12, 9, 30, 0)
        items: list[MediaItem] = []
        for idx in range(45):
            p = card / f"IMG_{idx:04d}.JPG"
            p.write_bytes(f"SMALL_DATA_{idx:04d}_".encode("ascii") * 64)
            os.utime(p, (1700000000.0, 1700000000.0 + idx))
            items.append(
                MediaItem(
                    uid=str(p),
                    filename=p.name,
                    stem=p.stem,
                    ext=p.suffix,
                    media_type=MediaType.PHOTO,
                    size=p.stat().st_size,
                    mtime=p.stat().st_mtime,
                    taken_at=dt,
                    path=p,
                )
            )

        mkdir_calls = 0
        orig_mkdir = Path.mkdir

        def tracked_mkdir(self: Path, mode=0o777, parents=False, exist_ok=False):
            nonlocal mkdir_calls
            if parents and self == dest / "2026" / "2026-10":
                mkdir_calls += 1
            return orig_mkdir(self, mode=mode, parents=parents, exist_ok=exist_ok)

        monkeypatch.setattr(Path, "mkdir", tracked_mkdir)

        batch_commits: list[int] = []
        orig_batch = history.record_imports_batch

        def tracked_batch(rows):
            batch_commits.append(len(rows))
            return orig_batch(rows)

        monkeypatch.setattr(history, "record_imports_batch", tracked_batch)

        progress_events: list[ImportProgress] = []
        summary = imp_mod.run_import(
            items,
            config=cfg,
            history=history,
            exiftool=exiftool,
            on_progress=progress_events.append,
        )

        assert summary.imported_count == 45
        assert summary.failed_count == 0
        assert history.count() == 45
        assert mkdir_calls == 1
        assert sum(batch_commits) == 45
        assert len(batch_commits) == 2  # 32 + 13
        assert progress_events[-1].copied_files == 45
        assert progress_events[-1].total_files == 45
        assert progress_events[-1].eta_seconds == 0.0

        # Destination files match content and preserve original mtime
        sample_dst = dest / "2026" / "2026-10" / "IMG_0017.JPG"
        assert sample_dst.is_file()
        assert int(sample_dst.stat().st_mtime) == int(1700000000.0 + 17)
    finally:
        exiftool.close()
        history.close()


def test_scan_local_folder_subfolders_toggle(tmp_path: Path) -> None:
    root = tmp_path / "PhotosRoot"
    nested = root / "Day1"
    deep = nested / "Extra"
    _make_jpeg(root / "ROOT_01.JPG", "2026:08:01 10:00:00", (10, 20, 30))
    _make_jpeg(nested / "SUB_01.JPG", "2026:08:01 11:00:00", (40, 50, 60))
    _make_jpeg(deep / "DEEP_01.JPG", "2026:08:01 12:00:00", (70, 80, 90))

    card = tmp_path / "CARD"
    _make_jpeg(card / "DCIM" / "100CANON" / "CARD_01.JPG", "2026:08:01 13:00:00", (90, 80, 70))

    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    try:
        folder_src = MediaSource(
            id="folder:root",
            name="PhotosRoot",
            subtitle=str(root),
            source_type=SourceType.FOLDER,
            path=root,
        )
        with_subs = scan_source(
            folder_src,
            exiftool=exiftool,
            history=history,
            include_local_subfolders=True,
        )
        assert sorted(i.filename for i in with_subs) == ["DEEP_01.JPG", "ROOT_01.JPG", "SUB_01.JPG"]

        without_subs = scan_source(
            folder_src,
            exiftool=exiftool,
            history=history,
            include_local_subfolders=False,
        )
        assert [i.filename for i in without_subs] == ["ROOT_01.JPG"]

        # Mounted devices / SD cards always scan camera subfolders regardless of include_local_subfolders
        mount_src = MediaSource(
            id="mount:card",
            name="CARD",
            subtitle=str(card),
            source_type=SourceType.MOUNT,
            path=card,
        )
        mount_items = scan_source(
            mount_src,
            exiftool=exiftool,
            history=history,
            camera_folders_only=True,
            include_local_subfolders=False,
        )
        assert [i.filename for i in mount_items] == ["CARD_01.JPG"]
    finally:
        exiftool.close()
        history.close()
