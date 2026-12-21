"""Tests for HistoryDB deduplication and ExifTool metadata extraction."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from just_photo_copier.history import HistoryDB, compute_quick_hash
from just_photo_copier.metadata import (
    ExifToolSession,
    extract_orig_number,
    parse_exif_datetime,
    shorten_camera_name,
)


def test_quick_hash_small_and_large_files(tmp_path: Path) -> None:
    small = tmp_path / "small.bin"
    small.write_bytes(b"hello world" * 100)
    h1 = compute_quick_hash(small)
    h2 = compute_quick_hash(small)
    assert h1 == h2

    # Larger than 256 KiB triggers head/mid/tail sampling
    large = tmp_path / "large.bin"
    data = bytearray(b"A" * 400_000)
    large.write_bytes(data)
    hl1 = compute_quick_hash(large)

    # Mutate middle byte -> hash must change
    data[200_000] = ord("Z")
    large.write_bytes(data)
    hl2 = compute_quick_hash(large)
    assert hl1 != hl2


def test_history_db_deduplication_and_clear(tmp_path: Path) -> None:
    db = HistoryDB(tmp_path / "history.db")
    try:
        assert db.count() == 0
        db.record_import(
            quick_hash="abc123",
            full_hash="full999",
            file_size=12345,
            orig_name="IMG_0001.JPG",
            taken_at="2026-05-01T10:00:00",
            dest_path="/photos/2026/IMG_0001.JPG",
        )
        assert db.count() == 1
        assert db.find_duplicate(file_size=12345, quick_hash="abc123") == "/photos/2026/IMG_0001.JPG"
        assert db.find_duplicate(file_size=999, full_hash="full999") == "/photos/2026/IMG_0001.JPG"
        assert db.find_duplicate(file_size=12345, quick_hash="other") is None

        # Re-importing same file replaces old entry instead of adding a duplicate row
        db.record_import(
            quick_hash="abc123",
            full_hash="full999",
            file_size=12345,
            orig_name="IMG_0001.JPG",
            taken_at="2026-05-01T10:00:00",
            dest_path="/photos/2026/2026-07 zzz/IMG_0001_1.JPG",
        )
        assert db.count() == 1
        assert db.find_duplicate(file_size=12345, quick_hash="abc123") == "/photos/2026/2026-07 zzz/IMG_0001_1.JPG"
        assert db.find_duplicate(file_size=999, full_hash="full999") == "/photos/2026/2026-07 zzz/IMG_0001_1.JPG"
        assert (
            db.find_duplicate(file_size=12345, orig_name="IMG_0001.JPG", taken_at="2026-05-01T10:00:00")
            == "/photos/2026/2026-07 zzz/IMG_0001_1.JPG"
        )

        # Deleting a record removes it cleanly while preserving other rows
        db.record_import(
            quick_hash="other999",
            full_hash="full_other",
            file_size=555,
            orig_name="IMG_0002.JPG",
            taken_at="2026-05-02T10:00:00",
            dest_path="/photos/2026/IMG_0002.JPG",
        )
        assert db.count() == 2
        deleted = db.delete_import(
            quick_hash="abc123",
            file_size=12345,
            orig_name="IMG_0001.JPG",
            taken_at="2026-05-01T10:00:00",
        )
        assert deleted == 1
        assert db.count() == 1
        assert db.find_duplicate(file_size=12345, quick_hash="abc123") is None
        assert db.find_duplicate(file_size=555, quick_hash="other999") == "/photos/2026/IMG_0002.JPG"

        db.clear()
        assert db.count() == 0
    finally:
        db.close()


def test_parse_exif_datetime() -> None:
    assert parse_exif_datetime("2026:11:29 20:15:30") == datetime(2026, 11, 29, 20, 15, 30)
    assert parse_exif_datetime("2026-11-29T20:15:30+03:00") == datetime(2026, 11, 29, 20, 15, 30)
    assert parse_exif_datetime("0000:00:00 00:00:00") is None
    assert parse_exif_datetime(None) is None


def test_exiftool_extract_batch_jpeg(tmp_path: Path) -> None:
    img_path = tmp_path / "sample.jpg"
    img = Image.new("RGB", (64, 48), color=(120, 180, 220))
    exif = img.getexif()
    exif[36867] = "2025:04:12 09:30:45"  # DateTimeOriginal
    exif[271] = "Fujifilm"
    exif[272] = "X-T5"
    img.save(img_path, exif=exif)

    session = ExifToolSession()
    try:
        meta = session.extract_batch([img_path])[img_path]
        assert meta.date_from_exif is True
        assert meta.taken_at == datetime(2025, 4, 12, 9, 30, 45)
        assert "X-T5" in meta.camera_model
        assert meta.camera_make == "Fujifilm"
        assert meta.camera_model_short == "X-T5"
        assert meta.orig_number == ""

        # Regression test: binary tag extraction must not hang when stream lacks trailing newline
        import subprocess
        thumb_path = tmp_path / "thumb.jpg"
        Image.new("RGB", (40, 30), color=(200, 100, 50)).save(thumb_path)
        subprocess.run(
            ["exiftool", "-q", "-overwrite_original", f"-ThumbnailImage<={thumb_path}", str(img_path)],
            check=True,
        )
        raw_thumb = session.extract_binary_tag(img_path, "ThumbnailImage")
        assert raw_thumb.startswith(b"\xff\xd8")
        # Session remains synchronized for subsequent metadata calls
        meta2 = session.extract_batch([img_path])[img_path]
        assert meta2.date_from_exif is True
    finally:
        session.close()


def test_extract_orig_number_variants() -> None:
    assert extract_orig_number("IMG_4821") == "4821"
    assert extract_orig_number("DSC_0042") == "0042"
    assert extract_orig_number("100-2450") == "2450"
    assert extract_orig_number("2026-11-30") == "30"
    assert extract_orig_number("IMG_2450", exif_file_number="100-2450") == "2450"
    assert extract_orig_number("IMG_2450", exif_file_number="100_2450") == "2450"
    assert extract_orig_number("IMG_2450", exif_file_number=1002450) == "2450"
    # Burst shooting counters at end of filename -> appended with hyphen
    assert extract_orig_number("IMG_2450_1") == "2450-1"
    assert extract_orig_number("IMG_2450_02") == "2450-02"
    assert extract_orig_number("DSC_0042-3") == "0042-3"
    assert extract_orig_number("IMG_4821_1", exif_file_number="100-4821") == "4821-1"
    assert extract_orig_number("PXL_20261130_120000123_BURST02_COVER") == "120000123-02"
    assert extract_orig_number("renamed_shot", exif_image_number=15420) == "15420"
    assert extract_orig_number("no_digits_here") == ""


def test_shorten_camera_name_variants() -> None:
    assert shorten_camera_name("Canon", "Canon EOS R6") == "R6"
    assert shorten_camera_name("NIKON CORPORATION", "NIKON D850") == "D850"
    assert shorten_camera_name("NIKON CORPORATION", "NIKON Z 6_2") == "Z6_2"
    assert shorten_camera_name("SONY", "ILCE-7M4") == "7M4"
    assert shorten_camera_name("FUJIFILM", "X-T5") == "X-T5"
    assert shorten_camera_name("Panasonic", "DC-GH6") == "GH6"
    # Phone models
    assert shorten_camera_name("Apple", "iPhone 15 Pro") == "iP15Pro"
    assert shorten_camera_name("Apple", "iPhone 15 Pro Max") == "iP15ProMax"
    assert shorten_camera_name("Apple", "iPhone SE (3rd generation)") == "iPSE3"
    assert shorten_camera_name("Samsung", "Galaxy S24 Ultra 5G") == "S24Ultra"
    assert shorten_camera_name("Samsung", "SM-S928B") == "S928B"
    assert shorten_camera_name("Google", "Pixel 8 Pro") == "Pixel8Pro"
    assert shorten_camera_name("Xiaomi", "Redmi Note 13 Pro 5G") == "RedmiNote13Pro"
    assert shorten_camera_name("Xiaomi", "Xiaomi 14") == "Mi14"
    assert shorten_camera_name("OnePlus", "OnePlus 12 5G") == "OP12"
    assert shorten_camera_name("HUAWEI", "HUAWEI P60 Pro") == "P60Pro"
