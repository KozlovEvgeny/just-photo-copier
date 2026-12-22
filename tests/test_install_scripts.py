"""Tests for install.sh, uninstall.sh, and run.sh launcher/dependency handling."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _prepare_temp_app(tmp_path: Path) -> tuple[Path, Path]:
    app_dir = tmp_path / "app"
    ui_dir = app_dir / "src" / "just_photo_copier" / "ui"
    ui_dir.mkdir(parents=True)

    for fname in ("install.sh", "uninstall.sh", "run.sh", "just-photo-copier.desktop"):
        shutil.copy2(REPO_ROOT / fname, app_dir / fname)
    shutil.copy2(
        REPO_ROOT / "src" / "just_photo_copier" / "ui" / "camera-photo.png",
        ui_dir / "camera-photo.png",
    )
    return app_dir, ui_dir


def test_install_and_uninstall_scripts(tmp_path: Path) -> None:
    app_dir, ui_dir = _prepare_temp_app(tmp_path)

    desktop_src = app_dir / "just-photo-copier.desktop"
    stale_text = desktop_src.read_text(encoding="utf-8")
    stale_text = stale_text.replace(
        "Exec=/home/zheka/Projects/Python/just-photo-copier/run.sh %f",
        "Exec=/old/path/run.sh %f",
    ).replace(
        "Icon=camera-photo",
        "Icon=/old/path/old-icon.png",
    )
    desktop_src.write_text(stale_text, encoding="utf-8")
    desktop_src.chmod(0o644)

    fake_home = tmp_path / "home"
    apps_dir = fake_home / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True)
    target_desktop = apps_dir / "just-photo-copier.desktop"
    target_desktop.write_text("[Desktop Entry]\nName=Old\n", encoding="utf-8")

    env = {**os.environ, "HOME": str(fake_home)}

    help_res = subprocess.run(
        ["bash", str(app_dir / "install.sh"), "--help"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--skip-deps" in help_res.stdout

    res = subprocess.run(
        ["bash", str(app_dir / "install.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert str(target_desktop) in res.stdout

    expected_exec = f"Exec={app_dir / 'run.sh'} %f"
    expected_icon = f"Icon={ui_dir / 'camera-photo.png'}"

    updated_src = desktop_src.read_text(encoding="utf-8")
    assert expected_exec in updated_src
    assert expected_icon in updated_src
    assert "/old/path/" not in updated_src
    assert desktop_src.stat().st_mode & stat.S_IXUSR
    assert (app_dir / "run.sh").stat().st_mode & stat.S_IXUSR

    assert target_desktop.is_file()
    installed_text = target_desktop.read_text(encoding="utf-8")
    assert installed_text == updated_src
    assert target_desktop.stat().st_mode & stat.S_IXUSR

    # Re-running with --skip-deps updates cleanly as well
    subprocess.run(["bash", str(app_dir / "install.sh"), "--skip-deps"], env=env, check=True)
    assert target_desktop.read_text(encoding="utf-8") == updated_src

    # uninstall.sh removes registered desktop file and succeeds idempotently
    subprocess.run(["bash", str(app_dir / "uninstall.sh")], env=env, check=True)
    assert not target_desktop.exists()
    subprocess.run(["bash", str(app_dir / "uninstall.sh")], env=env, check=True)


def test_run_sh_prefers_venv_when_present(tmp_path: Path) -> None:
    app_dir, _ = _prepare_temp_app(tmp_path)
    venv_bin = app_dir / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    stub_py = venv_bin / "python3"
    stub_py.write_text("#!/usr/bin/env bash\necho \"VENV_OK:$*\"\n", encoding="utf-8")
    stub_py.chmod(0o755)

    res = subprocess.run(
        ["bash", str(app_dir / "run.sh"), "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "VENV_OK:-m just_photo_copier.main --version" in res.stdout


def test_install_reports_missing_system_dependency(tmp_path: Path) -> None:
    app_dir, _ = _prepare_temp_app(tmp_path)
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()

    # Expose basic utilities + python3 + apt-get, omit exiftool intentionally
    for tool in ("bash", "chmod", "cp", "mkdir", "rm", "dirname", "uname", "python3"):
        found = shutil.which(tool)
        if found:
            (fake_bin / tool).symlink_to(found)
    fake_apt = fake_bin / "apt-get"
    fake_apt.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    fake_apt.chmod(0o755)

    env = {"HOME": str(tmp_path / "home"), "PATH": str(fake_bin)}
    res = subprocess.run(
        ["bash", str(app_dir / "install.sh")],
        env=env,
        input="",
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode != 0
    assert "exiftool" in res.stdout
    assert "libimage-exiftool-perl" in res.stderr


def test_install_ps1_native_helpers_do_not_leak_stdout() -> None:
    """Invoke-Native / Invoke-Py must pipe stdout to Out-Host so return values are pure int exit codes."""
    import re

    ps1 = (REPO_ROOT / "install.ps1").read_text(encoding="utf-8")

    # Verify Invoke-Native and Invoke-Py send native stdout to Out-Host and cast $LASTEXITCODE
    native_match = re.search(
        r"function Invoke-Native\([^\)]*\)\s*\{(?P<body>.*?)\n\}",
        ps1,
        re.DOTALL,
    )
    py_match = re.search(
        r"function Invoke-Py\([^\)]*\)\s*\{(?P<body>.*?)\n\}",
        ps1,
        re.DOTALL,
    )
    quiet_match = re.search(
        r"function Invoke-NativeQuiet\([^\)]*\)\s*\{(?P<body>.*?)\n\}",
        ps1,
        re.DOTALL,
    )
    assert native_match and py_match and quiet_match

    assert "& $Block | Out-Host" in native_match.group("body")
    assert "return [int]$LASTEXITCODE" in native_match.group("body")

    assert "& py -3 @PyArgs | Out-Host" in py_match.group("body")
    assert "& $PyCmd @PyArgs | Out-Host" in py_match.group("body")
    assert "return [int]$LASTEXITCODE" in py_match.group("body")

    assert "$null = & $Block 2>&1" in quiet_match.group("body")
    assert "return [int]$LASTEXITCODE" in quiet_match.group("body")


def test_install_ps1_downloads_latest_python_and_exiftool_and_cleans_up() -> None:
    """Windows installer offers latest stable Python & ExifTool downloads and removes temp files."""
    ps1 = (REPO_ROOT / "install.ps1").read_text(encoding="utf-8")

    # Queries python.org dynamically (not a hardcoded Python 3.12 pin) with Tcl/Tk and PATH enabled
    assert "function Get-LatestPythonInstaller" in ps1
    assert "https://www.python.org/downloads/windows/" in ps1
    assert "Latest Python 3 Release - Python" in ps1
    assert '"Include_tcltk=1"' in ps1
    assert '"PrependPath=1"' in ps1
    assert '"InstallAllUsers=0"' in ps1

    # Queries exiftool.org dynamically, verifies ZIP magic header, installs exiftool.exe + exiftool_files
    assert "function Get-LatestExifToolArchive" in ps1
    assert "https://exiftool.org/" in ps1
    assert "https://exiftool.org/ver.txt" in ps1
    assert 'Download-InstallerFile -Url $info.Url -OutFile $zipPath -UserAgent "curl/8.0"' in ps1
    assert "0x50" in ps1 and "0x4B" in ps1
    assert "exiftool_files" in ps1
    assert 'Join-Path $targetDir "exiftool.exe"' in ps1

    # Prompts interactively for both missing components and always removes downloaded staging directory
    assert "Download and install the latest stable Python from python.org?" in ps1
    assert "Download and install the latest stable ExifTool from exiftool.org?" in ps1
    assert "$tempWorkDir = Join-Path $env:TEMP" in ps1
    assert "} finally {" in ps1
    assert "Remove-Item -Recurse -Force $tempWorkDir" in ps1
