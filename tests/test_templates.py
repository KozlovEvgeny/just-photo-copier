"""Tests for template rendering, sanitization, presets, and collision resolution."""

from datetime import datetime
from pathlib import Path

from just_photo_copier.config import AppConfig
from just_photo_copier.models import MediaItem, MediaType
from just_photo_copier.templates import (
    build_relative_subfolder,
    build_stem,
    find_unknown_tokens,
    format_example,
    preview_destination,
    resolve_collision_paths,
    template_uses_label,
)


def _sample_item(
    *,
    filename: str = "IMG_1234.CR3",
    media_type: MediaType = MediaType.RAW,
    camera: str = "Canon EOS R6",
) -> MediaItem:
    p = Path(filename)
    return MediaItem(
        uid=filename,
        filename=filename,
        stem=p.stem,
        ext=p.suffix,
        media_type=media_type,
        size=1024,
        mtime=0.0,
        taken_at=datetime(2026, 8, 9, 14, 5, 7),
        camera_model=camera,
    )


def test_subfolder_and_filename_tokens() -> None:
    item = _sample_item()
    sub = build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}/{camera}", item, seq=3)
    assert sub == Path("2026/2026-08-09/Canon EOS R6")

    stem = build_stem("{YYYY}{MM}{DD}_{HH}{mm}{ss}_{orig}_{seq}", item, seq=12)
    assert stem == "20260809_140507_IMG_1234_0012"


def test_path_traversal_and_invalid_chars_sanitized() -> None:
    item = _sample_item(camera="Sony: A7/IV?*")
    sub = build_relative_subfolder("../../{camera}/../{YYYY}", item)
    assert ".." not in sub.parts
    assert sub == Path("Sony_ A7_IV__/2026")

    stem = build_stem("bad/name:here*?", item)
    assert "/" not in stem
    assert ":" not in stem
    assert "*" not in stem


def test_preview_destination_separate_video_dir(tmp_path: Path) -> None:
    cfg = AppConfig(
        photo_dest_dir=str(tmp_path / "Photos"),
        video_dest_dir=str(tmp_path / "Videos"),
        separate_video_dir=True,
        photo_subfolder_template="{YYYY}/{MM}",
        video_subfolder_template="{YYYY}",
        photo_filename_template="{orig}",
        video_filename_template="{YYYY}{MM}{DD}_{orig}",
    )
    photo = _sample_item(filename="DSC001.JPG", media_type=MediaType.PHOTO)
    video = _sample_item(filename="MVI_002.MP4", media_type=MediaType.VIDEO)

    assert preview_destination(photo, cfg) == tmp_path / "Photos" / "2026" / "08" / "DSC001.JPG"
    assert preview_destination(video, cfg) == tmp_path / "Videos" / "2026" / "20260809_MVI_002.MP4"


def test_collision_resolution_keeps_raw_jpg_paired(tmp_path: Path) -> None:
    (tmp_path / "IMG_001.CR3").write_bytes(b"old")
    # Only CR3 exists, JPG does not — pair must still move to _1 together!
    resolved = resolve_collision_paths(tmp_path, "IMG_001", [".CR3", ".JPG"], policy="rename")
    assert resolved == [tmp_path / "IMG_001_1.CR3", tmp_path / "IMG_001_1.JPG"]

    skipped = resolve_collision_paths(tmp_path, "IMG_001", [".CR3", ".JPG"], policy="skip")
    assert skipped is None

    overwritten = resolve_collision_paths(tmp_path, "IMG_001", [".CR3", ".JPG"], policy="overwrite")
    assert overwritten == [tmp_path / "IMG_001.CR3", tmp_path / "IMG_001.JPG"]


def test_format_example() -> None:
    ex = format_example("{YYYY}/{YYYY}-{MM}-{DD}", "{YYYY}{MM}{DD}_{orig}")
    assert ex == "2026/2026-07-15/20260715_IMG_4821.CR3"


def test_extended_exif_tokens_and_unknown_detection() -> None:
    item = MediaItem(
        uid="x",
        filename="DSC01.ARW",
        stem="DSC01",
        ext=".ARW",
        media_type=MediaType.RAW,
        size=100,
        mtime=0.0,
        taken_at=datetime(2026, 7, 15, 18, 42, 9),
        camera_model="Sony ILCE-7M4",
        camera_make="Sony",
        camera_model_short="ILCE-7M4",
        lens_model="FE 35mm F1.4 GM",
        iso="ISO200",
        aperture="f1.4",
        shutter="1-500",
        focal_length="35mm",
        orig_number="0042",
        shutter_count="15420",
    )
    stem = build_stem("{cam}_{camera_short}_{make}_{model}_{lens}_{focal}_{aperture}_{shutter}_{iso}_{num}_{shutter_count}_{orig}", item)
    assert stem == "7M4_7M4_Sony_ILCE-7M4_FE 35mm F1.4 GM_35mm_f1.4_1-500_ISO200_0042_15420_DSC01"
    assert find_unknown_tokens("{YYYY}/{foo}", "{orig}_{bar}") == ["{foo}", "{bar}"]
    assert find_unknown_tokens("{YYYY}/{MM}", "{cam}_{camera_short}_{iso}_{aperture}_{orig}") == []


def test_custom_label_and_empty_label_separator_removal() -> None:
    item = _sample_item(filename="IMG_1234.CR3", media_type=MediaType.RAW)
    assert template_uses_label("{YYYY}/{YYYY}-{MM}-{DD}_{label}") is True
    assert template_uses_label("{YYYY}/{YYYY}-{MM}-{DD}") is False

    # Non-empty label
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}_{label}", item, custom_label="Отпуск") == Path(
        "2026/2026-08-09_Отпуск"
    )
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD} - {label}", item, custom_label="Байкал") == Path(
        "2026/2026-08-09 - Байкал"
    )
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}/{label}", item, custom_label="Спорт") == Path(
        "2026/2026-08-09/Спорт"
    )

    # Empty label: removes {label} AND the separator after the previous field
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}_{label}", item, custom_label="") == Path(
        "2026/2026-08-09"
    )
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}-{label}", item, custom_label="   ") == Path(
        "2026/2026-08-09"
    )
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD} - {label}", item, custom_label="") == Path(
        "2026/2026-08-09"
    )
    assert build_relative_subfolder("{YYYY}/{YYYY}-{MM}-{DD}/{label}", item, custom_label="") == Path(
        "2026/2026-08-09"
    )
    assert build_relative_subfolder("{YYYY}/{label}/{YYYY}-{MM}-{DD}", item, custom_label="") == Path(
        "2026/2026-08-09"
    )
    assert build_relative_subfolder("{label}", item, custom_label="") == Path()
    assert build_stem("{YYYY}{MM}{DD}_{label}_{orig}", item, custom_label="") == "20260809_IMG_1234"
