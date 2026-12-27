"""Cross-platform unit tests for Windows, macOS, and Linux behavior."""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from just_photo_copier import config as cfg_mod
from just_photo_copier import devices as dev_mod
from just_photo_copier import importer as imp_mod
from just_photo_copier import metadata as meta_mod
from just_photo_copier import platform_utils as plat_mod
from just_photo_copier import scanner as scan_mod
from just_photo_copier import wpd as wpd_mod
from just_photo_copier.models import MediaSource, SourceType
from just_photo_copier.scanner import scan_source
from just_photo_copier.templates import build_stem, sanitize_component


def test_sanitize_component_windows_reserved_and_dots_spaces() -> None:
    assert sanitize_component("Vacation . .") == "Vacation"
    assert sanitize_component("CON") == "CON_"
    assert sanitize_component("nul") == "nul_"
    assert sanitize_component("COM1.backup") == "COM1_.backup"
    assert sanitize_component("LPT9") == "LPT9_"
    assert sanitize_component("a:b*c?d<e>f|g") == "a_b_c_d_e_f_g"

    dummy = SimpleNamespace(
        stem="CON",
        ext=".JPG",
        filename="CON.JPG",
        media_type=SimpleNamespace(),
        taken_at=__import__("datetime").datetime(2026, 7, 15, 10, 0, 0),
        camera_model="Sony A7",
        camera_make="Sony",
        camera_model_short="A7",
        camera_short="A7",
        lens_model="",
        iso="",
        aperture="",
        shutter="",
        focal_length="",
        orig_number="0001",
        shutter_count="",
    )
    from just_photo_copier.models import MediaType

    dummy.media_type = MediaType.PHOTO
    assert build_stem("{orig}", dummy) == "CON_"  # type: ignore[arg-type]


def test_platform_config_data_and_cache_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    # Windows paths
    monkeypatch.setattr(cfg_mod.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    assert cfg_mod.default_config_path() == tmp_path / "AppData" / "Roaming" / "just-photo-copier" / "config.json"
    assert cfg_mod.default_data_dir() == tmp_path / "AppData" / "Roaming" / "just-photo-copier"
    assert cfg_mod.default_cache_dir() == tmp_path / "AppData" / "Local" / "just-photo-copier" / "Cache"

    # macOS paths
    monkeypatch.setattr(cfg_mod.sys, "platform", "darwin")
    assert cfg_mod.default_config_path() == (
        tmp_path / "Library" / "Application Support" / "just-photo-copier" / "config.json"
    )
    assert cfg_mod.default_data_dir() == tmp_path / "Library" / "Application Support" / "just-photo-copier"
    assert cfg_mod.default_cache_dir() == tmp_path / "Library" / "Caches" / "just-photo-copier"

    # Linux paths
    monkeypatch.setattr(cfg_mod.sys, "platform", "linux")
    assert cfg_mod.default_config_path() == tmp_path / ".config" / "just-photo-copier" / "config.json"
    assert cfg_mod.default_data_dir() == tmp_path / ".local" / "share" / "just-photo-copier"
    assert cfg_mod.default_cache_dir() == tmp_path / ".cache" / "just-photo-copier"


def test_macos_volumes_discovery(tmp_path: Path) -> None:
    vols = tmp_path / "Volumes"
    (vols / "EOS_DIGITAL" / "DCIM").mkdir(parents=True)
    (vols / "USB_DRIVE").mkdir(parents=True)
    (vols / ".Trashes").mkdir(parents=True)
    (vols / "Macintosh HD").symlink_to("/")

    found = dev_mod._discover_macos_sources(volumes_dir=vols)
    names = {s.name: s for s in found}
    assert set(names) == {"EOS_DIGITAL", "USB_DRIVE"}
    assert names["EOS_DIGITAL"].has_dcim is True
    assert names["USB_DRIVE"].has_dcim is False


def test_windows_drive_discovery_without_getuid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Drive C (bit 2, FIXED system drive), Drive E (bit 4, REMOVABLE), Drive F (bit 5, FIXED w/ DCIM)
    c_root = tmp_path / "C"
    e_root = tmp_path / "E"
    f_root = tmp_path / "F"
    (c_root / "Windows").mkdir(parents=True)
    (e_root / "DCIM").mkdir(parents=True)
    (f_root / "DCIM").mkdir(parents=True)

    drive_map = {"C:\\": c_root, "E:\\": e_root, "F:\\": f_root}

    class FakePath:
        def __init__(self, p: str | Path) -> None:
            key = str(p)
            self._real = drive_map.get(key, Path(p))

        def __getattr__(self, item: str) -> object:
            return getattr(self._real, item)

        def __truediv__(self, other: str) -> Path:
            return self._real / other

        def __str__(self) -> str:
            return str(self._real)

    class FakeKernel32:
        def GetLogicalDrives(self) -> int:
            return (1 << 2) | (1 << 4) | (1 << 5)

        def GetDriveTypeW(self, root: str) -> int:
            return {"C:\\": 3, "E:\\": 2, "F:\\": 3}.get(root, 1)

        def GetVolumeInformationW(self, root: str, buf, _size, *_rest) -> int:
            labels = {"C:\\": "System", "E:\\": "SD_CARD", "F:\\": "PHOTO_SSD"}
            buf.value = labels.get(root, "")
            return 1

    monkeypatch.setattr(dev_mod.sys, "platform", "win32")
    monkeypatch.setenv("SystemDrive", "C:")
    monkeypatch.delattr(os, "getuid", raising=False)
    monkeypatch.setattr(dev_mod, "discover_wpd_devices", lambda: [{"id": "wpd:za25", "name": "zA25", "type": "MTP"}])
    monkeypatch.setattr(
        dev_mod,
        "ctypes",
        SimpleNamespace(
            windll=SimpleNamespace(kernel32=FakeKernel32()),
            create_unicode_buffer=__import__("ctypes").create_unicode_buffer,
        ),
    )
    monkeypatch.setattr(dev_mod, "Path", FakePath)

    found = dev_mod.discover_all_sources()
    assert [s.name for s in found] == ["PHOTO_SSD (F:)", "SD_CARD (E:)", "zA25"]
    assert all(s.has_dcim for s in found)


def test_open_in_file_manager_per_os(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []

    missing_dir = tmp_path / "does_not_exist"
    assert plat_mod.open_in_file_manager(missing_dir) is False

    monkeypatch.setattr(plat_mod.sys, "platform", "win32")
    monkeypatch.setattr(plat_mod.os, "startfile", lambda p: calls.append(("startfile", p)), raising=False)
    assert plat_mod.open_in_file_manager(tmp_path) is True
    assert calls[-1] == ("startfile", str(tmp_path))

    class _ExplorerProc:
        def wait(self, **_kw) -> int:
            return 1  # explorer.exe commonly returns 1 on Windows even on success

    monkeypatch.setattr(
        plat_mod.subprocess,
        "Popen",
        lambda cmd, **_kw: calls.append(("popen", cmd)) or _ExplorerProc(),
    )
    monkeypatch.setattr(plat_mod.sys, "platform", "win32")
    monkeypatch.setattr(plat_mod.os, "startfile", lambda p: (_ for _ in ()).throw(OSError("denied")), raising=False)
    monkeypatch.setattr(plat_mod.shutil, "which", lambda name: f"C:/Windows/{name}.exe" if name == "explorer" else None)
    assert plat_mod.open_in_file_manager(tmp_path) is True
    assert calls[-1] == ("popen", ["C:/Windows/explorer.exe", str(tmp_path)])

    monkeypatch.setattr(plat_mod.subprocess, "Popen", lambda cmd, **_kw: calls.append(("popen", cmd)))
    monkeypatch.setattr(plat_mod.sys, "platform", "darwin")
    monkeypatch.setattr(plat_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "open" else None)
    assert plat_mod.open_in_file_manager(tmp_path) is True
    assert calls[-1] == ("popen", ["/usr/bin/open", str(tmp_path)])

    monkeypatch.setattr(plat_mod.sys, "platform", "linux")
    # Prefers `gio open` on Linux when available
    monkeypatch.setattr(plat_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("gio", "xdg-open") else None)
    assert plat_mod.open_in_file_manager(tmp_path) is True
    assert calls[-1] == ("popen", ["/usr/bin/gio", "open", str(tmp_path)])

    # Falls back to `xdg-open` if `gio` is missing or exits non-zero
    class _FailProc:
        def wait(self, **_kw) -> int:
            return 1

    class _OkProc:
        def wait(self, **_kw) -> int:
            return 0

    def fake_popen(cmd: list[str], **_kw):
        calls.append(("popen", cmd))
        return _FailProc() if cmd[0].endswith("gio") else _OkProc()

    monkeypatch.setattr(plat_mod.subprocess, "Popen", fake_popen)
    assert plat_mod.open_in_file_manager(tmp_path) is True
    assert calls[-2:] == [
        ("popen", ["/usr/bin/gio", "open", str(tmp_path)]),
        ("popen", ["/usr/bin/xdg-open", str(tmp_path)]),
    ]


def test_scanner_skips_macos_appledouble_and_macosx_dir(tmp_path: Path) -> None:
    from PIL import Image
    from just_photo_copier.history import HistoryDB
    from just_photo_copier.metadata import ExifToolSession

    card = tmp_path / "MAC_SD"
    dcim = card / "DCIM" / "100TEST"
    dcim.mkdir(parents=True)
    Image.new("RGB", (40, 30), color=(10, 20, 30)).save(dcim / "IMG_0001.JPG")
    (dcim / "._IMG_0001.JPG").write_bytes(b"appledouble")
    (card / "__MACOSX").mkdir()
    (card / "__MACOSX" / "IMG_FAKE.JPG").write_bytes(b"fake")

    history = HistoryDB(tmp_path / "h.db")
    exif = ExifToolSession(exiftool_bin="")
    try:
        src = MediaSource(id="mount:mac", name="MAC_SD", subtitle=str(card), source_type=SourceType.MOUNT, path=card)
        items = scan_source(src, exiftool=exif, history=history, cancel=threading.Event())
        assert [it.filename for it in items] == ["IMG_0001.JPG"]
    finally:
        exif.close()
        history.close()


def test_install_sh_macos_app_bundle_branch(tmp_path: Path) -> None:
    import shutil

    repo_root = Path(__file__).resolve().parent.parent
    app_dir = tmp_path / "app"
    ui_dir = app_dir / "src" / "just_photo_copier" / "ui"
    ui_dir.mkdir(parents=True)
    pkg_init = app_dir / "src" / "just_photo_copier" / "__init__.py"
    shutil.copy2(repo_root / "src" / "just_photo_copier" / "__init__.py", pkg_init)
    shutil.copy2(repo_root / "install.sh", app_dir / "install.sh")
    shutil.copy2(repo_root / "uninstall.sh", app_dir / "uninstall.sh")
    shutil.copy2(repo_root / "run.sh", app_dir / "run.sh")
    shutil.copy2(repo_root / "src" / "just_photo_copier" / "ui" / "camera-photo.png", ui_dir / "camera-photo.png")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in ("bash", "chmod", "cp", "mkdir", "rm", "dirname", "cat", "python3"):
        found = shutil.which(tool)
        if found:
            (fake_bin / tool).symlink_to(found)
    fake_uname = fake_bin / "uname"
    fake_uname.write_text("#!/usr/bin/env bash\necho Darwin\n", encoding="utf-8")
    fake_uname.chmod(0o755)

    fake_home = tmp_path / "home"
    env = {"HOME": str(fake_home), "PATH": str(fake_bin)}

    subprocess.run(["bash", str(app_dir / "install.sh"), "--skip-deps"], env=env, check=True)
    mac_app = fake_home / "Applications" / "Just Photo Copier.app"
    assert (mac_app / "Contents" / "Info.plist").is_file()
    assert (mac_app / "Contents" / "MacOS" / "just-photo-copier").is_file()
    assert (mac_app / "Contents" / "Resources" / "camera-photo.png").is_file()

    subprocess.run(["bash", str(app_dir / "uninstall.sh")], env=env, check=True)
    assert not mac_app.exists()


def test_windows_exiftool_fallback_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prog_files = tmp_path / "Program Files"
    et_dir = prog_files / "exiftool"
    et_dir.mkdir(parents=True)
    et_k = et_dir / "exiftool(-k).exe"
    et_k.write_bytes(b"exe")

    monkeypatch.setattr(meta_mod.sys, "platform", "win32")
    monkeypatch.setattr(meta_mod.shutil, "which", lambda _name: None)
    monkeypatch.setenv("ProgramFiles", str(prog_files))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert meta_mod._find_exiftool_binary() == str(et_k)

    et_std = et_dir / "exiftool.exe"
    et_std.write_bytes(b"exe")
    assert meta_mod._find_exiftool_binary() == str(et_std)


def test_wpd_parse_scan_pair_and_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image
    from just_photo_copier.config import AppConfig
    from just_photo_copier.history import HistoryDB
    from just_photo_copier.metadata import ExifToolSession

    import json

    # PowerShell 5.1 can emit a single JSON object instead of a 1-element array, with UTF-8 BOM
    raw_single = "\ufeff" + json.dumps(
        {"id": r"\\?\usb#vid_04e8&pid_6860#123", "name": "zA25", "type": "Мобильное устройство"},
        ensure_ascii=False,
    )
    devs = wpd_mod.parse_wpd_devices_json(raw_single)
    assert len(devs) == 1
    assert devs[0]["name"] == "zA25"

    # Built PowerShell scan script must not place variable assignments before param()
    built_script = wpd_mod._build_scan_script(
        r"\\?\usb#vid_04e8&pid_6860#123'test",
        camera_folders_only=True,
        ignore_system_hidden=True,
    )
    assert "param(" not in built_script
    assert "''test'" in built_script

    # Windows Explorer often hides extensions on MTP Shell items -> infer from MIME / item_type
    assert scan_mod._infer_ext_from_wpd_record("IMG_1234", {"mime_type": "image/jpeg"}) == ".jpg"
    assert scan_mod._infer_ext_from_wpd_record("VID_0001", {"mime_type": "", "item_type": "Видео MP4"}) == ".mp4"
    assert scan_mod._infer_ext_from_wpd_record("IMG_9999.HEIC", {}) == ".HEIC"

    buf_jpg = __import__("io").BytesIO()
    Image.new("RGB", (32, 24), color=(100, 150, 200)).save(buf_jpg, format="JPEG")
    dummy_bytes = buf_jpg.getvalue()

    fake_records = [
        {
            "filename": "IMG_9001.DNG",
            "shell_name": "IMG_9001",
            "item_path": "wpd://9001.dng",
            "folder_parts": ["Внутренний накопитель", "DCIM", "Camera"],
            "size": len(dummy_bytes),
            "taken_at": "2026-12-19T14:30:00",
            "make": "Samsung",
            "model": "Galaxy A25",
        },
        {
            "filename": "IMG_9001.JPG",
            "shell_name": "IMG_9001",
            "item_path": "wpd://9001.jpg",
            "folder_parts": ["Внутренний накопитель", "DCIM", "Camera"],
            "size": len(dummy_bytes),
            "taken_at": "2026-12-19T14:30:00",
            "make": "Samsung",
            "model": "Galaxy A25",
        },
    ]
    monkeypatch.setattr(scan_mod, "scan_wpd_device", lambda *_a, **_kw: fake_records)

    class DummyWpdTransferSession:
        def copy_file(self, *, filename: str, dest_dir: Path, **_kw) -> Path:
            out = dest_dir / filename
            out.write_bytes(dummy_bytes)
            return out

        def close(self) -> None:
            pass

    monkeypatch.setattr(imp_mod, "WpdTransferSession", DummyWpdTransferSession)

    history = HistoryDB(tmp_path / "hist.db")
    exif = ExifToolSession(exiftool_bin="")
    try:
        src = MediaSource(
            id="wpd:zA25",
            name="zA25",
            subtitle="Мобильное устройство",
            source_type=SourceType.WPD,
            wpd_device_path=devs[0]["id"],
            has_dcim=True,
        )
        items = scan_source(src, exiftool=exif, history=history, pair_raw_jpeg=True)
        assert len(items) == 1
        assert items[0].is_paired
        assert items[0].filename == "IMG_9001.DNG"
        assert items[0].companion and items[0].companion.filename == "IMG_9001.JPG"

        out_dir = tmp_path / "Out"
        cfg = AppConfig(
            photo_dest_dir=str(out_dir),
            photo_subfolder_template="{YYYY}/{YYYY}-{MM}-{DD}",
            photo_filename_template="{orig}",
        )
        summary = imp_mod.run_import(items, config=cfg, history=history, exiftool=exif)
        assert summary.imported_count == 2
        assert summary.failed_count == 0
        assert (out_dir / "2026" / "2026-12-19" / "IMG_9001.DNG").is_file()
        assert (out_dir / "2026" / "2026-12-19" / "IMG_9001.JPG").is_file()
    finally:
        exif.close()
        history.close()


def test_wpd_thumbnail_extraction_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    from PIL import Image
    from just_photo_copier import thumbnails as thumbs_mod
    from just_photo_copier.metadata import ExifToolSession
    from just_photo_copier.models import MediaItem, MediaType

    buf = io.BytesIO()
    Image.new("RGB", (120, 80), color=(30, 160, 90)).save(buf, format="JPEG")
    sample_jpeg = buf.getvalue()

    class FakeWpdSession:
        def __init__(self, *, return_shell_thumb: bool) -> None:
            self.return_shell_thumb = return_shell_thumb
            self.copy_calls = 0

        def extract_thumbnail_bytes(self, **_kw) -> bytes | None:
            return sample_jpeg if self.return_shell_thumb else None

        def copy_file(self, *, filename: str, dest_dir: Path, **_kw) -> Path:
            self.copy_calls += 1
            out = dest_dir / filename
            out.write_bytes(sample_jpeg)
            return out

        def close(self) -> None:
            pass

    exif = ExifToolSession(exiftool_bin="")
    thumbs = thumbs_mod.ThumbnailService(exiftool=exif, cache_dir=tmp_path / "tcache")
    try:
        # 1) Fast IShellItemImageFactory path (no full copy needed)
        fake1 = FakeWpdSession(return_shell_thumb=True)
        thumbs._wpd_session = fake1  # type: ignore[assignment]
        item1 = MediaItem(
            uid="wpd:dev:img1",
            filename="IMG_1.JPG",
            stem="IMG_1",
            ext=".JPG",
            media_type=MediaType.PHOTO,
            size=5_000_000,
            mtime=100.0,
            taken_at=__import__("datetime").datetime(2026, 12, 19, 12, 0, 0),
            wpd_device_path="wpd:dev",
            wpd_folder_parts=("DCIM", "Camera"),
        )
        data1 = thumbs.get_thumbnail_bytes(item1)
        assert data1 is not None and data1.startswith(b"\xff\xd8")
        assert fake1.copy_calls == 0

        # 2) Fallback temp copy path when IShellItemImageFactory returns None
        fake2 = FakeWpdSession(return_shell_thumb=False)
        thumbs._wpd_session = fake2  # type: ignore[assignment]
        item2 = MediaItem(
            uid="wpd:dev:img2",
            filename="IMG_2.JPG",
            stem="IMG_2",
            ext=".JPG",
            media_type=MediaType.PHOTO,
            size=5_000_000,
            mtime=101.0,
            taken_at=__import__("datetime").datetime(2026, 12, 19, 12, 1, 0),
            wpd_device_path="wpd:dev",
            wpd_folder_parts=("DCIM", "Camera"),
        )
        data2 = thumbs.get_thumbnail_bytes(item2)
        assert data2 is not None and data2.startswith(b"\xff\xd8")
        assert fake2.copy_calls == 1

        # Second call hits disk cache without calling WPD again
        data2_cached = thumbs.get_thumbnail_bytes(item2)
        assert data2_cached == data2
        assert fake2.copy_calls == 1
    finally:
        thumbs.close()
        exif.close()


def test_wpd_thumbnail_pause_waits_for_inflight_and_shares_import_session(tmp_path: Path) -> None:
    import datetime
    import io
    import threading
    from PIL import Image
    from just_photo_copier import importer as imp_mod
    from just_photo_copier import thumbnails as thumbs_mod
    from just_photo_copier.config import AppConfig
    from just_photo_copier.history import HistoryDB
    from just_photo_copier.metadata import ExifToolSession
    from just_photo_copier.models import MediaItem, MediaType

    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color=(40, 80, 120)).save(buf, format="JPEG")
    sample_jpeg = buf.getvalue()

    entered_thumb = threading.Event()
    allow_thumb_finish = threading.Event()

    class CoordinatedWpdSession:
        def __init__(self) -> None:
            self.closed = False
            self.thumb_copy_calls = 0
            self.import_copy_calls = 0

        def extract_thumbnail_bytes(self, **_kw) -> bytes | None:
            entered_thumb.set()
            allow_thumb_finish.wait(timeout=3.0)
            return None  # Would trigger fallback copy unless paused

        def copy_file(self, *, filename: str, dest_dir: Path, **_kw) -> Path:
            if "thumbs" in str(dest_dir) or "tmp" in str(dest_dir):
                self.thumb_copy_calls += 1
            self.import_copy_calls += 1
            out = dest_dir / filename
            out.write_bytes(sample_jpeg)
            return out

        def close(self) -> None:
            self.closed = True

    exif = ExifToolSession(exiftool_bin="")
    history = HistoryDB(tmp_path / "hist.db")
    thumbs = thumbs_mod.ThumbnailService(exiftool=exif, cache_dir=tmp_path / "tcache")
    session = CoordinatedWpdSession()
    thumbs._wpd_session = session  # type: ignore[assignment]

    item_thumb = MediaItem(
        uid="wpd:dev:thumb",
        filename="IMG_10.JPG",
        stem="IMG_10",
        ext=".JPG",
        media_type=MediaType.PHOTO,
        size=1024,
        mtime=100.0,
        taken_at=datetime.datetime(2026, 12, 19, 14, 0, 0),
        wpd_device_path="wpd:dev",
        wpd_folder_parts=("DCIM", "Camera"),
    )
    item_import = MediaItem(
        uid="wpd:dev:imp",
        filename="IMG_11.JPG",
        stem="IMG_11",
        ext=".JPG",
        media_type=MediaType.PHOTO,
        size=len(sample_jpeg),
        mtime=101.0,
        taken_at=datetime.datetime(2026, 12, 19, 14, 1, 0),
        wpd_device_path="wpd:dev",
        wpd_folder_parts=("DCIM", "Camera"),
        selected=True,
    )

    try:
        # Start an uncached WPD thumbnail request in a background thread
        t = threading.Thread(target=thumbs.get_thumbnail_bytes, args=(item_thumb,), daemon=True)
        t.start()
        assert entered_thumb.wait(timeout=2.0)

        # Pausing blocks wait_until_wpd_idle until the in-flight request returns,
        # and prevents it from falling back to a full copy_file download.
        thumbs.pause()
        assert not thumbs.wait_until_wpd_idle(timeout=0.05)

        allow_thumb_finish.set()
        assert thumbs.wait_until_wpd_idle(timeout=2.0)
        t.join(timeout=2.0)
        assert session.import_copy_calls == 0

        # Subsequent thumbnail requests while paused do not touch WPD
        assert thumbs.get_thumbnail_bytes(item_import) is None
        assert session.import_copy_calls == 0

        # Importing with shared wpd_session reuses it and leaves it open afterward
        cfg = AppConfig(
            photo_dest_dir=str(tmp_path / "Out"),
            photo_subfolder_template="{YYYY}",
            photo_filename_template="{orig}",
        )
        summary = imp_mod.run_import(
            [item_import],
            config=cfg,
            history=history,
            exiftool=exif,
            wpd_session=thumbs.get_wpd_session(),
        )
        assert summary.imported_count == 1
        assert summary.failed_count == 0
        assert session.import_copy_calls == 1
        assert not session.closed

        thumbs.resume()
        assert not thumbs.is_paused
    finally:
        thumbs.close()
        history.close()
        exif.close()
    assert session.closed


def test_wpd_copy_file_retries_transient_busy_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from just_photo_copier import wpd as wpd_mod

    assert "CopyHere($targetItem, 1044)" in wpd_mod._PS_TRANSFER_WORKER

    dest_file = tmp_path / "IMG_55.JPG"
    dest_file.write_bytes(b"\xff\xd8\xff\xe0")

    sess = wpd_mod.WpdTransferSession(ps_bin="")
    attempts = {"n": 0}

    def fake_send(_req: dict, *, label: str) -> dict:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return {"ok": False, "error": "Запрашиваемый ресурс используется (0x800700AA)"}
        return {"ok": True, "file": str(dest_file)}

    monkeypatch.setattr(sess, "_send_request", fake_send)
    monkeypatch.setattr(wpd_mod.time, "sleep", lambda _s: None)

    out = sess.copy_file(
        device_path="wpd:dev",
        folder_parts=("DCIM",),
        item_path="",
        shell_name="IMG_55.JPG",
        filename="IMG_55.JPG",
        dest_dir=tmp_path,
    )
    assert out == dest_file
    assert attempts["n"] == 3


def test_windows_app_user_model_id_and_ico_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types
    from PIL import Image
    from just_photo_copier import platform_utils
    from just_photo_copier.ui import theme as theme_mod

    # Non-Windows returns False safely
    monkeypatch.setattr(platform_utils.sys, "platform", "linux")
    assert platform_utils.set_windows_app_user_model_id() is False

    # Windows calls SetCurrentProcessExplicitAppUserModelID with app ID
    called: list[str] = []
    fake_ctypes = types.SimpleNamespace(
        windll=types.SimpleNamespace(
            shell32=types.SimpleNamespace(
                SetCurrentProcessExplicitAppUserModelID=lambda aid: called.append(aid) or 0
            )
        )
    )
    monkeypatch.setattr(platform_utils.sys, "platform", "win32")
    monkeypatch.setitem(__import__("sys").modules, "ctypes", fake_ctypes)
    assert platform_utils.set_windows_app_user_model_id() is True
    assert called == [platform_utils.APP_USER_MODEL_ID]

    # Cache-fallback generates a valid multi-size BMP/DIB ICO (required by Tk iconbitmap)
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    Image.new("RGBA", (64, 64), color=(10, 120, 220, 255)).save(ui_dir / "camera-photo.png")
    fake_theme_file = ui_dir / "theme.py"
    fake_theme_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(theme_mod, "__file__", str(fake_theme_file))

    ico = theme_mod.load_windows_icon_path(cache_dir=tmp_path / "cache")
    assert ico is not None and ico.is_file() and ico.suffix == ".ico"
    assert theme_mod._ico_has_bmp_entries(ico) is True
    with Image.open(ico) as im:
        assert im.format == "ICO"

    # Legacy PNG-compressed bundled .ico is rejected in favor of regenerated BMP/DIB cached .ico
    png_ico = ui_dir / "camera-photo.ico"
    Image.new("RGBA", (64, 64), color=(20, 80, 160, 255)).save(
        png_ico, format="ICO", bitmap_format="png", sizes=[(64, 64), (32, 32), (16, 16)]
    )
    assert theme_mod._ico_has_bmp_entries(png_ico) is False
    regen_ico = theme_mod.load_windows_icon_path(cache_dir=tmp_path / "cache2")
    assert regen_ico is not None and regen_ico != png_ico
    assert theme_mod._ico_has_bmp_entries(regen_ico) is True

    # apply_windows_window_icon dispatches WM_SETICON for both ICON_BIG and ICON_SMALL
    sent_msgs: list[tuple[int, int, int, int]] = []
    fake_user32 = types.SimpleNamespace(
        GetParent=lambda hwnd: 9999,
        GetSystemMetrics=lambda metric: 32 if metric in (11, 12) else 16,
        LoadImageW=lambda _h, _p, _t, cx, _cy, _f: 1001 if cx >= 32 else 1002,
        SendMessageW=lambda hwnd, msg, wparam, lparam: sent_msgs.append((int(hwnd.value), msg, int(wparam), int(lparam))) or 0,
        DestroyIcon=lambda _h: 1,
    )
    fake_win_ctypes = types.SimpleNamespace(
        windll=types.SimpleNamespace(user32=fake_user32),
        c_void_p=lambda v: types.SimpleNamespace(value=v),
        c_wchar_p=object,
        c_uint=int,
        c_int=int,
        c_size_t=int,
    )
    monkeypatch.setattr(theme_mod.sys, "platform", "win32")
    monkeypatch.setitem(__import__("sys").modules, "ctypes", fake_win_ctypes)
    fake_win = types.SimpleNamespace(update_idletasks=lambda: None, winfo_id=lambda: 1234)
    assert theme_mod.apply_windows_window_icon(fake_win, regen_ico) is True
    assert sent_msgs == [(9999, 0x0080, 1, 1001), (9999, 0x0080, 0, 1002)]


def test_windows_dpi_awareness_and_linux_xft_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    import types
    from just_photo_copier import platform_utils

    # Non-Windows returns False / None
    monkeypatch.setattr(platform_utils, "_WINDOWS_DPI_AWARE_APPLIED", False)
    monkeypatch.setattr(platform_utils.sys, "platform", "linux")
    assert platform_utils.enable_windows_dpi_awareness() is False
    assert platform_utils.get_windows_system_dpi() is None

    # Linux Xft.dpi detection via xrdb and env fallback
    monkeypatch.setattr(platform_utils.shutil, "which", lambda _cmd: "/usr/bin/xrdb")
    monkeypatch.setattr(
        platform_utils.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=["xrdb", "-query"],
            returncode=0,
            stdout="*customization:\t-color\nXft.dpi:\t144\n",
            stderr="",
        ),
    )
    assert platform_utils.detect_linux_xft_dpi() == 144.0

    monkeypatch.setattr(platform_utils.shutil, "which", lambda _cmd: None)
    monkeypatch.setenv("GDK_SCALE", "2")
    monkeypatch.delenv("QT_SCALE_FACTOR", raising=False)
    assert platform_utils.detect_linux_xft_dpi() == 192.0

    # Windows DPI awareness calls shcore.SetProcessDpiAwareness(1) and reads GetDpiForSystem()
    calls: list[int] = []
    fake_ctypes = types.SimpleNamespace(
        windll=types.SimpleNamespace(
            shcore=types.SimpleNamespace(
                SetProcessDpiAwareness=lambda level: calls.append(level) or 0
            ),
            user32=types.SimpleNamespace(
                GetDpiForSystem=lambda: 120,
                SetProcessDPIAware=lambda: 1,
            ),
        )
    )
    monkeypatch.setattr(platform_utils.sys, "platform", "win32")
    monkeypatch.setitem(__import__("sys").modules, "ctypes", fake_ctypes)
    assert platform_utils.enable_windows_dpi_awareness() is True
    assert calls == [1]
    assert platform_utils.get_windows_system_dpi() == 120.0

    # Legacy fallback when shcore is unavailable
    legacy_calls: list[str] = []
    monkeypatch.setattr(platform_utils, "_WINDOWS_DPI_AWARE_APPLIED", False)
    fake_ctypes_legacy = types.SimpleNamespace(
        windll=types.SimpleNamespace(
            user32=types.SimpleNamespace(
                SetProcessDPIAware=lambda: legacy_calls.append("legacy") or 1
            ),
        )
    )
    monkeypatch.setitem(__import__("sys").modules, "ctypes", fake_ctypes_legacy)
    assert platform_utils.enable_windows_dpi_awareness() is True
    assert legacy_calls == ["legacy"]


def test_linux_gvfs_hides_duplicate_gphoto2_source_only_for_matching_usb_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    from just_photo_copier import devices as dev_mod
    from just_photo_copier.models import MediaSource, SourceType

    # 1) Direct URL-encoded USB port in GVFS directory name
    gvfs_dir_src = MediaSource(
        id="gvfs:/run/user/1000/gvfs/gphoto2:host=%5Busb%3A001%2C005%5D",
        name="[usb:001,005]",
        subtitle="Camera (MTP/PTP)",
        source_type=SourceType.GVFS,
        path=tmp_path / "gphoto2:host=%5Busb%3A001%2C005%5D",
        is_mounted=True,
        has_dcim=True,
    )
    assert dev_mod._gvfs_mounted_usb_ports([gvfs_dir_src], sysfs_usb_dir=tmp_path / "no_sysfs") == {"usb:001,005"}

    # 2) Sysfs serial/product match (e.g. Samsung MTP phone) hides only that USB port, keeping another gphoto2 camera
    sysfs = tmp_path / "usb_devices"
    phone_dev = sysfs / "3-2"
    phone_dev.mkdir(parents=True)
    (phone_dev / "busnum").write_text("3\n", encoding="utf-8")
    (phone_dev / "devnum").write_text("6\n", encoding="utf-8")
    (phone_dev / "manufacturer").write_text("SAMSUNG\n", encoding="utf-8")
    (phone_dev / "product").write_text("SAMSUNG_Android\n", encoding="utf-8")
    (phone_dev / "serial").write_text("R5CX825PV0N\n", encoding="utf-8")

    gvfs_phone = MediaSource(
        id="gvfs:/run/user/1000/gvfs/mtp:host=SAMSUNG_SAMSUNG_Android_R5CX825PV0N",
        name="SAMSUNG SAMSUNG Android R5CX825PV0N",
        subtitle="Camera (MTP/PTP)",
        source_type=SourceType.GVFS,
        path=tmp_path / "mtp:host=SAMSUNG_SAMSUNG_Android_R5CX825PV0N",
        is_mounted=True,
        has_dcim=True,
    )
    ports = dev_mod._gvfs_mounted_usb_ports([gvfs_phone], sysfs_usb_dir=sysfs)
    assert ports == {"usb:003,006"}

    gphoto_out = (
        "Model                          Port\n"
        "----------------------------------------------------------\n"
        "Samsung Galaxy models (MTP)    usb:003,006\n"
        "Canon EOS R6                   usb:003,009\n"
    )
    monkeypatch.setattr(dev_mod.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd == "gphoto2" else None)
    monkeypatch.setattr(
        dev_mod.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(args=[], returncode=0, stdout=gphoto_out, stderr=""),
    )
    gphoto_sources = dev_mod.discover_gphoto2_sources(already_mounted_gvfs=False, skip_usb_ports=ports)
    assert [s.name for s in gphoto_sources] == ["Canon EOS R6"]
    assert [s.gphoto_port for s in gphoto_sources] == ["usb:003,009"]

    # 3) Fallback to `gio mount -li` when sysfs has no match
    gio_out = (
        "Volume(0): SAMSUNG Android\n"
        "  ids:\n"
        "   unix-device: '/dev/bus/usb/004/012'\n"
        "  Mount(0): SAMSUNG Android -> mtp://SAMSUNG_SAMSUNG_Android_OTHER/\n"
    )
    monkeypatch.setattr(dev_mod.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd == "gio" else None)
    monkeypatch.setattr(
        dev_mod.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(args=[], returncode=0, stdout=gio_out, stderr=""),
    )
    assert dev_mod._gvfs_mounted_usb_ports([gvfs_phone], sysfs_usb_dir=tmp_path / "empty_sysfs") == {"usb:004,012"}


def test_linux_unmounted_gvfs_mtp_volume_discovery_dedup_and_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    from just_photo_copier import devices as dev_mod
    from just_photo_copier.models import MediaSource, SourceType

    gio_unmounted = (
        "Drive(0): KBG50ZNT256G LS KIOXIA\n"
        "  ids:\n"
        "   unix-device: '/dev/nvme0n1'\n"
        "Volume(0): SAMSUNG Android\n"
        "  Type: GProxyVolume (GProxyVolumeMonitorMTP)\n"
        "  ids:\n"
        "   unix-device: '/dev/bus/usb/003/009'\n"
        "  activation_root=mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/\n"
        "  can_mount=1\n"
        "  can_eject=0\n"
    )
    unmounted, claimed_ports = dev_mod._parse_gio_unmounted_camera_volumes(gio_unmounted, [])
    assert len(unmounted) == 1
    src = unmounted[0]
    assert src.name == "SAMSUNG Android"
    assert src.source_type == SourceType.GVFS
    assert src.is_mounted is False
    assert src.uri == "mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/"
    assert src.gphoto_port == "usb:003,009"
    assert claimed_ports == {"usb:003,009"}

    # Once mounted in gio output, it is NOT returned as unmounted again
    gio_mounted = (
        gio_unmounted
        + "  Mount(0): SAMSUNG Android -> mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/\n"
    )
    unmounted_after, claimed_after = dev_mod._parse_gio_unmounted_camera_volumes(gio_mounted, [])
    assert unmounted_after == []
    assert claimed_after == {"usb:003,009"}

    # Full discover_all_sources on Linux shows unmounted GVFS phone and hides duplicate gphoto2 entry
    monkeypatch.setattr(dev_mod.sys, "platform", "linux")
    monkeypatch.setattr(dev_mod, "_discover_gvfs_sources", lambda: [])
    monkeypatch.setattr(dev_mod, "_discover_block_sources", lambda: [])
    monkeypatch.setattr(dev_mod, "_run_gio_mount_list", lambda: gio_unmounted)
    gphoto_out = (
        "Model                          Port\n"
        "----------------------------------------------------------\n"
        "Samsung Galaxy models (MTP)    usb:003,009\n"
    )
    monkeypatch.setattr(dev_mod.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd == "gphoto2" else None)
    monkeypatch.setattr(
        dev_mod.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(args=[], returncode=0, stdout=gphoto_out, stderr=""),
    )
    discovered = dev_mod.discover_all_sources()
    assert len(discovered) == 1
    assert discovered[0].name == "SAMSUNG Android"
    assert discovered[0].source_type == SourceType.GVFS
    assert discovered[0].is_mounted is False

    # mount_gvfs_uri runs `gio mount <uri>` and resolves the FUSE directory
    gvfs_dir = tmp_path / "gvfs"
    gvfs_dir.mkdir()
    mounted_fuse = gvfs_dir / "mtp:host=SAMSUNG_SAMSUNG_Android_R5CX825PV0N"
    mount_cmds: list[list[str]] = []

    def fake_run(cmd, **_kw):
        mount_cmds.append(list(cmd))
        if cmd[1] == "mount":
            mounted_fuse.mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="unexpected")

    monkeypatch.setattr(dev_mod.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd == "gio" else None)
    monkeypatch.setattr(dev_mod.subprocess, "run", fake_run)
    resolved = dev_mod.mount_gvfs_uri(
        "mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/",
        gvfs_dir=gvfs_dir,
        wait_timeout=0.5,
    )
    assert resolved == mounted_fuse
    assert mount_cmds == [["/usr/bin/gio", "mount", "mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/"]]


def test_wpd_and_gphoto2_exact_storage_access_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import subprocess
    from just_photo_copier import scanner as scan_mod, wpd as wpd_mod
    from just_photo_copier.history import HistoryDB
    from just_photo_copier.metadata import ExifToolSession
    from just_photo_copier.models import MediaSource, SourceType
    from just_photo_copier.ui.window import _is_device_usb_access_missing

    assert "'root_status'" in wpd_mod._PS_SCAN_SCRIPT
    assert "has_storage" in wpd_mod._PS_SCAN_SCRIPT

    class _FakeProc:
        def __init__(self, stdout_text: str, returncode: int = 0) -> None:
            self.stdout = io.BytesIO(stdout_text.encode("utf-8"))
            self.stderr = io.BytesIO(b"")
            self.returncode = returncode

        def wait(self, timeout: float | None = None) -> int:
            return self.returncode

        def kill(self) -> None:
            pass

    wpd_src = MediaSource(
        id="wpd:dev1",
        name="Galaxy A25",
        subtitle="Mobile Phone",
        source_type=SourceType.WPD,
        wpd_device_path=r"\\?\usb#vid_04e8&pid_6860#1234",
        is_mounted=True,
        has_dcim=True,
    )
    history = HistoryDB(tmp_path / "hist.db")
    exif = ExifToolSession(exiftool_bin="")
    try:
        monkeypatch.setattr(wpd_mod, "_powershell_bin", lambda: "powershell.exe")

        # 1) WPD locked / Charging-only: PowerShell reports has_storage=false -> reminder triggered
        monkeypatch.setattr(
            wpd_mod.subprocess,
            "Popen",
            lambda *_a, **_kw: _FakeProc('{"_meta":"root_status","has_storage":false}\n'),
        )
        meta_locked: dict[str, object] = {}
        items_locked = scan_mod.scan_source(wpd_src, exiftool=exif, history=history, scan_meta=meta_locked)
        assert items_locked == []
        assert meta_locked["has_storage"] is False
        assert _is_device_usb_access_missing(wpd_src, items_locked, meta_locked) is True

        # 2) WPD unlocked with accessible Internal storage that simply has 0 photos -> NO false reminder
        monkeypatch.setattr(
            wpd_mod.subprocess,
            "Popen",
            lambda *_a, **_kw: _FakeProc('{"_meta":"root_status","has_storage":true}\n'),
        )
        meta_unlocked: dict[str, object] = {}
        items_unlocked = scan_mod.scan_source(wpd_src, exiftool=exif, history=history, scan_meta=meta_unlocked)
        assert items_unlocked == []
        assert meta_unlocked["has_storage"] is True
        assert _is_device_usb_access_missing(wpd_src, items_unlocked, meta_unlocked) is False

        # 3) gphoto2 with accessible /DCIM (0 files) vs inaccessible root-only output
        gp_src = MediaSource(
            id="gphoto2:usb:003,009",
            name="Samsung Galaxy",
            subtitle="USB PTP",
            source_type=SourceType.GPHOTO2,
            gphoto_port="usb:003,009",
            is_mounted=True,
            has_dcim=True,
        )
        monkeypatch.setattr(scan_mod.shutil, "which", lambda cmd: "/usr/bin/gphoto2" if cmd == "gphoto2" else None)

        monkeypatch.setattr(
            scan_mod.subprocess,
            "run",
            lambda *_a, **_kw: subprocess.CompletedProcess(
                args=[], returncode=0, stdout="There are 0 files in folder '/'.\n", stderr=""
            ),
        )
        gp_meta_locked: dict[str, object] = {}
        gp_items_locked = scan_mod.scan_source(gp_src, exiftool=exif, history=history, scan_meta=gp_meta_locked)
        assert gp_items_locked == []
        assert gp_meta_locked["has_storage"] is False
        assert _is_device_usb_access_missing(gp_src, gp_items_locked, gp_meta_locked) is True

        monkeypatch.setattr(
            scan_mod.subprocess,
            "run",
            lambda *_a, **_kw: subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="There are 0 files in folder '/'.\nThere are 0 files in folder '/store_00010001/DCIM'.\n",
                stderr="",
            ),
        )
        gp_meta_unlocked: dict[str, object] = {}
        gp_items_unlocked = scan_mod.scan_source(gp_src, exiftool=exif, history=history, scan_meta=gp_meta_unlocked)
        assert gp_items_unlocked == []
        assert gp_meta_unlocked["has_storage"] is True
        assert _is_device_usb_access_missing(gp_src, gp_items_unlocked, gp_meta_unlocked) is False
    finally:
        exif.close()
        history.close()




