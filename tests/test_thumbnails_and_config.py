"""Tests for AppConfig persistence and ThumbnailService caching."""

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from just_photo_copier.config import AppConfig
from just_photo_copier.history import HistoryDB
from just_photo_copier.metadata import ExifToolSession
from just_photo_copier.models import MediaItem, MediaType
from just_photo_copier.thumbnails import ThumbnailService, jpeg_bytes_to_tk_ppm


def test_config_roundtrip_and_recent(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(photo_dest_dir="/tmp/pics", collision_policy="skip", theme="dark")
    cfg.add_recent_folder("/media/sd1")
    cfg.add_recent_folder("/media/sd2")
    cfg.add_recent_folder("/media/sd1")
    cfg.save(cfg_path)

    loaded = AppConfig.load(cfg_path)
    assert loaded.photo_dest_dir == "/tmp/pics"
    assert loaded.collision_policy == "skip"
    assert loaded.theme == "dark"
    assert loaded.recent_folders == ["/media/sd1", "/media/sd2"]
    assert loaded.remove_recent_folder("/media/sd1") is True
    assert loaded.remove_recent_folder("/media/missing") is False
    assert loaded.recent_folders == ["/media/sd2"]
    loaded.clear_recent_folders()
    assert loaded.recent_folders == []

    # Custom label history deduplication & reset
    loaded.add_custom_label("Отпуск")
    loaded.add_custom_label("Свадьба")
    loaded.add_custom_label("  отпуск  ")
    loaded.add_custom_label("")
    assert loaded.custom_label_history == ["отпуск", "Свадьба"]
    loaded.save(cfg_path)

    reloaded = AppConfig.load(cfg_path)
    assert reloaded.custom_label_history == ["отпуск", "Свадьба"]

    reloaded.clear_custom_labels()
    assert reloaded.custom_label_history == []
    assert reloaded.last_custom_label == ""


def test_export_import_and_reset_settings_preserves_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    history = HistoryDB()
    try:
        history.record_import(
            quick_hash="qh_keep_me",
            full_hash="fh_keep_me",
            file_size=1234,
            orig_name="IMG_KEEP.JPG",
            taken_at="2026-07-15T18:42:09",
            dest_path="/tmp/out/IMG_KEEP.JPG",
        )
        assert history.count() == 1

        cfg = AppConfig(
            photo_dest_dir="/tmp/custom_photos",
            video_dest_dir="/tmp/custom_videos",
            separate_video_dir=True,
            photo_subfolder_template="{YYYY}/{cam}",
            photo_filename_template="{YYYY}_{num}",
            pair_raw_jpeg=False,
            skip_duplicates=False,
            verify_integrity=False,
            scan_camera_folders_only=False,
            ignore_system_and_hidden_dirs=False,
            include_local_subfolders=True,
            collision_policy="overwrite",
            theme="dark",
            language="de",
            last_custom_label="Trip",
            window_width=1320,
            window_height=810,
            window_x=75,
            window_y=45,
            window_maximized=True,
            sidebar_width=340,
            settings_width=950,
            settings_height=740,
            settings_x=110,
            settings_y=90,
            help_width=920,
            help_height=680,
            help_x=160,
            help_y=120,
        )
        cfg.add_custom_label("Trip")
        cfg.add_recent_folder("/tmp/card_a")

        export_file = tmp_path / "backup" / "my_settings.json"
        cfg.export_settings(export_file)
        assert export_file.is_file()

        # Reset must restore defaults cleanly and persist without touching HistoryDB
        cfg.reset_to_defaults()
        defaults = AppConfig()
        assert cfg.photo_dest_dir == defaults.photo_dest_dir
        assert cfg.separate_video_dir is False
        assert cfg.photo_subfolder_template == "{YYYY}/{YYYY}-{MM}-{DD}"
        assert cfg.collision_policy == "rename"
        assert cfg.verify_integrity is True
        assert cfg.include_local_subfolders is False
        assert cfg.theme == "light"
        assert cfg.language == "en"
        assert cfg.settings_x is None and cfg.help_x is None
        assert cfg.window_x is None and cfg.window_y is None and cfg.window_maximized is False
        assert cfg.sidebar_width == 275
        assert cfg.custom_label_history == []
        assert cfg.recent_folders == []
        assert history.count() == 1

        # Invalid JSON / non-object JSON raises and preserves current settings
        bad_file = tmp_path / "bad.json"
        bad_file.write_text('["not", "an", "object"]', encoding="utf-8")
        with pytest.raises(ValueError):
            cfg.import_settings(bad_file)
        assert cfg.language == "en"

        # Import previously exported settings restores them without touching HistoryDB
        cfg.import_settings(export_file)
        assert cfg.photo_dest_dir == "/tmp/custom_photos"
        assert cfg.separate_video_dir is True
        assert cfg.photo_subfolder_template == "{YYYY}/{cam}"
        assert cfg.photo_filename_template == "{YYYY}_{num}"
        assert cfg.pair_raw_jpeg is False
        assert cfg.skip_duplicates is False
        assert cfg.verify_integrity is False
        assert cfg.include_local_subfolders is True
        assert cfg.collision_policy == "overwrite"
        assert cfg.theme == "dark"
        assert cfg.language == "de"
        assert (cfg.window_width, cfg.window_height, cfg.window_x, cfg.window_y) == (1320, 810, 75, 45)
        assert cfg.window_maximized is True
        assert cfg.sidebar_width == 340
        assert (cfg.settings_width, cfg.settings_height, cfg.settings_x, cfg.settings_y) == (950, 740, 110, 90)
        assert (cfg.help_width, cfg.help_height, cfg.help_x, cfg.help_y) == (920, 680, 160, 120)
        assert cfg.custom_label_history == ["Trip"]
        # Bogus minimized coordinates (-32000) are discarded cleanly
        parsed_bad = AppConfig._from_raw_dict({"window_x": -32000, "settings_x": -32000, "help_y": -32000, "settings_width": 100})
        assert parsed_bad.window_x is None
        assert parsed_bad.settings_x is None
        assert parsed_bad.help_y is None
        assert parsed_bad.settings_width == 640
        assert cfg.recent_folders == ["/tmp/card_a"]
        assert history.count() == 1
        assert AppConfig.load().theme == "dark"

        # Custom subfolder & filename presets round-trip, deduplicate case-insensitively, and reset cleanly
        parsed_presets = AppConfig._from_raw_dict(
            {
                "custom_subfolder_presets": [
                    {"name": "Weddings", "template": "{YYYY}/{YYYY}-{MM} {label}"},
                    {"name": "weddings", "template": "{YYYY}/dup"},
                    {"name": "   ", "template": "ignored"},
                    {"name": "Studio", "template": "{cam}/{YYYY}-{MM}-{DD}"},
                ],
                "custom_filename_presets": [
                    {"name": "Camera + Num", "template": "{YYYY}-{MM}-{DD} {cam} {num}"},
                ],
            }
        )
        assert parsed_presets.custom_subfolder_presets == [
            {"name": "Weddings", "template": "{YYYY}/{YYYY}-{MM} {label}"},
            {"name": "Studio", "template": "{cam}/{YYYY}-{MM}-{DD}"},
        ]
        assert parsed_presets.custom_filename_presets == [
            {"name": "Camera + Num", "template": "{YYYY}-{MM}-{DD} {cam} {num}"},
        ]
        parsed_presets.save()
        reloaded_presets = AppConfig.load()
        assert reloaded_presets.custom_subfolder_presets == parsed_presets.custom_subfolder_presets
        assert reloaded_presets.custom_filename_presets == parsed_presets.custom_filename_presets
        reloaded_presets.reset_to_defaults()
        assert reloaded_presets.custom_subfolder_presets == []
        assert reloaded_presets.custom_filename_presets == []
    finally:
        history.close()


def test_thumbnail_generation_and_cache(tmp_path: Path) -> None:
    img_path = tmp_path / "photo.jpg"
    Image.new("RGB", (800, 600), color=(40, 120, 200)).save(img_path)

    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool=exiftool, cache_dir=tmp_path / "cache")
    try:
        item = MediaItem(
            uid=str(img_path),
            filename="photo.jpg",
            stem="photo",
            ext=".jpg",
            media_type=MediaType.PHOTO,
            size=img_path.stat().st_size,
            mtime=img_path.stat().st_mtime,
            taken_at=datetime.now(),
            path=img_path,
            quick_hash="hash_photo_1",
        )
        data = thumbs.get_thumbnail_bytes(item)
        assert data is not None and data.startswith(b"\xff\xd8")
        ppm = jpeg_bytes_to_tk_ppm(data)
        assert ppm.startswith(b"P6\n")

        cache_files = list((tmp_path / "cache").glob("*.jpg"))
        assert len(cache_files) == 1

        # Remove original; second call must still hit cache
        img_path.unlink()
        item.companion = MediaItem(
            uid="dummy", filename="dummy.jpg", stem="dummy", ext=".jpg",
            media_type=MediaType.PHOTO, size=1, mtime=0.0, taken_at=datetime.now(),
            path=cache_files[0],
        )
        cached = thumbs.get_thumbnail_bytes(item)
        assert cached == data

        # cache_stats and clear_cache inspect and empty the disk cache cleanly
        cnt, total_bytes = thumbs.cache_stats()
        assert cnt == 1
        assert total_bytes == len(data)
        removed = thumbs.clear_cache()
        assert removed == 1
        assert thumbs.cache_stats() == (0, 0)
    finally:
        exiftool.close()
