"""Tests for AppConfig persistence and ThumbnailService caching."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from just_photo_copier.config import AppConfig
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
    finally:
        exiftool.close()
