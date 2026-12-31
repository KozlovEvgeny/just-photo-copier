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
        REPO_ROOT / "src" / "just_photo_copier" / "__init__.py",
        app_dir / "src" / "just_photo_copier" / "__init__.py",
    )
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


def test_install_ps1_checks_updates_prompts_and_restarts() -> None:
    """Windows installer checks GitHub Releases (API + Atom), prompts user, validates ZIP, and restarts."""
    ps1 = (REPO_ROOT / "install.ps1").read_text(encoding="utf-8")

    assert "[switch]$SkipUpdateCheck" in ps1
    assert "function Get-LocalAppVersion" in ps1
    assert "function Compare-SemVer" in ps1
    assert "function Test-DirtyGitRepo" in ps1
    assert "function Get-LatestAppRelease" in ps1
    assert "https://github.com/$repoSlug/releases.atom" in ps1
    assert "function Install-AppReleaseUpdate" in ps1
    assert "Unsafe archive entry path" in ps1
    assert '".venv"' in ps1 and '".git"' in ps1
    assert "function Invoke-InstallerUpdateCheck" in ps1
    assert "Download and install the latest version" in ps1
    assert '"-SkipUpdateCheck"' in ps1
    assert '"-SkipLocationConfirm"' in ps1
    assert "& powershell.exe @relaunchArgs" in ps1
    assert "Remove-Item -Recurse -Force $updWork" in ps1

    # Location confirmation prompt (EN + RU), ReadKey exit, and UTF-8 BOM for PowerShell 5.1
    assert (REPO_ROOT / "install.ps1").read_bytes().startswith(b"\xef\xbb\xbf")
    assert "[switch]$SkipLocationConfirm" in ps1
    assert "function Confirm-InstallLocation" in ps1
    assert "Переместите файлы в желаемое расположение и запустите установку оттуда." in ps1
    assert "Move the files to your desired location and run the installer from there." in ps1
    assert "[System.Console]::ReadKey($true)" in ps1
    assert "Confirm-InstallLocation -AppRoot $RootDir" in ps1
    assert "function Invoke-WebBootstrapIfMissing" in ps1
    assert "Invoke-WebBootstrapIfMissing -AppRoot $RootDir" in ps1

    # install.bat standalone web bootstrap (no BOM for cmd.exe, parenthesized block, UTF-8 PS payload)
    bat_raw = (REPO_ROOT / "install.bat").read_bytes()
    assert not bat_raw.startswith(b"\xef\xbb\xbf")
    bat = bat_raw.decode("utf-8")
    assert "#===POWERSHELL_BOOTSTRAP===" in bat
    assert "ReadAllText($env:JPC_BAT,[System.Text.Encoding]::UTF8)" in bat
    assert "Переместите файлы в желаемое расположение и запустите установку оттуда." in bat
    assert "Скачать архив последней версии с GitHub" in bat
    assert "Unsafe archive entry path" in bat
    assert "-SkipUpdateCheck -SkipLocationConfirm" in bat

    # uninstall.ps1 UTF-8 BOM + RU/EN localization
    uninst_ps1_raw = (REPO_ROOT / "uninstall.ps1").read_bytes()
    assert uninst_ps1_raw.startswith(b"\xef\xbb\xbf")
    uninst_ps1 = uninst_ps1_raw.decode("utf-8-sig")
    assert "function Test-RuLocale" in uninst_ps1
    assert "Удалён ярлык:" in uninst_ps1
    assert "Removed shortcut:" in uninst_ps1


def test_install_sh_checks_updates_prompts_and_restarts_updated_installer(tmp_path: Path) -> None:
    """install.sh checks for updates, honors decline/accept/offline/skip/dirty-git, and relaunches updated script."""
    import http.server
    import json
    import threading
    import zipfile

    def _build_full_temp_app(base: Path, version: str = "0.1.0") -> Path:
        app_dir, _ui = _prepare_temp_app(base)
        pkg_dir = app_dir / "src" / "just_photo_copier"
        for mod in ("__init__.py", "config.py", "i18n.py", "updates.py"):
            shutil.copy2(REPO_ROOT / "src" / "just_photo_copier" / mod, pkg_dir / mod)
        init_path = pkg_dir / "__init__.py"
        init_text = init_path.read_text(encoding="utf-8")
        init_path.write_text(
            init_text.replace(
                init_text.splitlines()[6],
                f'__version__ = "{version}"',
            ),
            encoding="utf-8",
        )
        return app_dir

    # Build a valid v99.0.0 release ZIP archive
    release_zip = tmp_path / "v99.0.0.zip"
    with zipfile.ZipFile(release_zip, "w") as zf:
        zf.writestr(
            "just-photo-copier-99.0.0/src/just_photo_copier/__init__.py",
            '__version__ = "99.0.0"\nAPP_REPO_URL = "https://github.com/KozlovEvgeny/just-photo-copier"\n',
        )
        zf.writestr(
            "just-photo-copier-99.0.0/install.sh",
            '#!/usr/bin/env bash\necho "UPDATED_INSTALLER_RAN:99.0.0:$*"\n',
        )
        zf.writestr("just-photo-copier-99.0.0/run.sh", "#!/usr/bin/env bash\n")
        zf.writestr(
            "just-photo-copier-99.0.0/just-photo-copier.desktop",
            "[Desktop Entry]\nName=Just Photo Copier\nExec=run.sh\nIcon=camera-photo\n",
        )
        zf.write(
            REPO_ROOT / "src" / "just_photo_copier" / "ui" / "camera-photo.png",
            "just-photo-copier-99.0.0/src/just_photo_copier/ui/camera-photo.png",
        )

    zip_bytes = release_zip.read_bytes()
    request_paths: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            request_paths.append(self.path)
            if self.path == "/releases":
                payload = json.dumps([
                    {
                        "tag_name": "v99.0.0",
                        "name": "v99.0.0 — Future Release",
                        "body": "Test release",
                        "html_url": "https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v99.0.0",
                        "published_at": "2026-12-30T10:00:00Z",
                        "draft": False,
                        "prerelease": False,
                        "zipball_url": f"http://127.0.0.1:{self.server.server_port}/v99.0.0.zip",
                    }
                ]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path == "/v99.0.0.zip":
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.end_headers()
                self.wfile.write(zip_bytes)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api_url = f"http://127.0.0.1:{port}/releases"

        # 1) User declines update ('n') in English locale -> notifies about v99.0.0, keeps local 0.1.0, completes install
        en_env = {**os.environ, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "JPC_UPDATE_API_URL": api_url}
        ru_env = {**os.environ, "LANG": "ru_RU.UTF-8", "LC_ALL": "ru_RU.UTF-8", "JPC_UPDATE_API_URL": api_url}

        app_decline = _build_full_temp_app(tmp_path / "decline")
        home_decline = tmp_path / "home_decline"
        res_decline = subprocess.run(
            ["bash", str(app_decline / "install.sh"), "--skip-deps"],
            env={**en_env, "HOME": str(home_decline)},
            input="y\nn\n",
            capture_output=True,
            text=True,
            check=True,
        )
        assert str(app_decline) in res_decline.stdout
        assert "v99.0.0" in res_decline.stdout
        assert "Continuing installation of current version (0.1.0)" in res_decline.stdout
        assert '0.1.0' in (app_decline / "src" / "just_photo_copier" / "__init__.py").read_text(encoding="utf-8")

        # 2) User accepts update ('д' in Russian locale) -> downloads ZIP, updates files, preserves .venv, restarts updated install.sh
        app_accept = _build_full_temp_app(tmp_path / "accept")
        venv_sentinel = app_accept / ".venv" / "keep.txt"
        venv_sentinel.parent.mkdir(parents=True)
        venv_sentinel.write_text("preserved", encoding="utf-8")
        home_accept = tmp_path / "home_accept"
        res_accept = subprocess.run(
            ["bash", str(app_accept / "install.sh"), "--skip-deps"],
            env={**ru_env, "HOME": str(home_accept)},
            input="д\nд\n",
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Доступна новая версия Just Photo Copier: v99.0.0" in res_accept.stdout
        assert "Just Photo Copier обновлён до v99.0.0" in res_accept.stdout
        assert "UPDATED_INSTALLER_RAN:99.0.0:--skip-deps --skip-update-check --skip-location-confirm" in res_accept.stdout
        assert '99.0.0' in (app_accept / "src" / "just_photo_copier" / "__init__.py").read_text(encoding="utf-8")
        assert venv_sentinel.read_text(encoding="utf-8") == "preserved"

        # 2b) User declines install location -> prints move instruction + press-any-key and exits 0 without installing
        app_loc_decline = _build_full_temp_app(tmp_path / "loc_decline")
        home_loc_decline = tmp_path / "home_loc_decline"
        res_loc_ru = subprocess.run(
            ["bash", str(app_loc_decline / "install.sh"), "--skip-deps", "--skip-update-check"],
            env={**os.environ, "HOME": str(home_loc_decline), "LANG": "ru_RU.UTF-8", "LC_ALL": "ru_RU.UTF-8"},
            input="n\nx",
            capture_output=True,
            text=True,
            check=True,
        )
        assert str(app_loc_decline) in res_loc_ru.stdout
        assert "Переместите файлы в желаемое расположение и запустите установку оттуда." in res_loc_ru.stdout
        assert "Нажмите любую клавишу для завершения..." in res_loc_ru.stdout
        assert not (home_loc_decline / ".local" / "share" / "applications" / "just-photo-copier.desktop").exists()

        res_loc_en = subprocess.run(
            ["bash", str(app_loc_decline / "install.sh"), "--skip-deps", "--skip-update-check"],
            env={**os.environ, "HOME": str(home_loc_decline), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
            input="n\nx",
            capture_output=True,
            text=True,
            check=True,
        )
        assert str(app_loc_decline) in res_loc_en.stdout
        assert "Move the files to your desired location and run the installer from there." in res_loc_en.stdout
        assert "Press any key to exit..." in res_loc_en.stdout
        assert not (home_loc_decline / ".local" / "share" / "applications" / "just-photo-copier.desktop").exists()

        # 3) --skip-update-check makes zero HTTP requests
        before_count = len(request_paths)
        app_skip = _build_full_temp_app(tmp_path / "skip")
        subprocess.run(
            ["bash", str(app_skip / "install.sh"), "--skip-deps", "--skip-update-check"],
            env={**os.environ, "HOME": str(tmp_path / "home_skip"), "JPC_UPDATE_API_URL": api_url},
            capture_output=True,
            text=True,
            check=True,
        )
        assert len(request_paths) == before_count

        # 4) Offline / unreachable server continues local installation cleanly
        app_offline = _build_full_temp_app(tmp_path / "offline")
        res_offline = subprocess.run(
            ["bash", str(app_offline / "install.sh"), "--skip-deps"],
            env={**en_env, "HOME": str(tmp_path / "home_offline"), "JPC_UPDATE_API_URL": "http://127.0.0.1:1/releases"},
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Installed desktop entry" in res_offline.stdout

        # 5) Dirty git repo refuses automatic update even with --yes
        app_git = _build_full_temp_app(tmp_path / "dirty_git")
        subprocess.run(["git", "init", "-q"], cwd=app_git, check=True)
        res_git = subprocess.run(
            ["bash", str(app_git / "install.sh"), "--skip-deps", "--yes"],
            env={**en_env, "HOME": str(tmp_path / "home_git")},
            capture_output=True,
            text=True,
            check=True,
        )
        assert "uncommitted changes" in res_git.stdout
        assert '0.1.0' in (app_git / "src" / "just_photo_copier" / "__init__.py").read_text(encoding="utf-8")

        # 6) Standalone web install with ONLY install.sh present (RU decline + RU accept + relaunch)
        web_decline_dir = tmp_path / "web_decline"
        web_decline_dir.mkdir()
        shutil.copy2(REPO_ROOT / "install.sh", web_decline_dir / "install.sh")
        res_web_dec = subprocess.run(
            ["bash", str(web_decline_dir / "install.sh"), "--skip-deps"],
            env={**ru_env, "HOME": str(tmp_path / "home_web_dec")},
            input="д\nн\nx",
            capture_output=True,
            text=True,
            check=True,
        )
        assert "отсутствуют необходимые локальные файлы" in res_web_dec.stdout
        assert "Веб-установка отменена." in res_web_dec.stdout
        assert not (web_decline_dir / "src" / "just_photo_copier" / "__init__.py").exists()

        web_accept_dir = tmp_path / "web_accept"
        web_accept_dir.mkdir()
        shutil.copy2(REPO_ROOT / "install.sh", web_accept_dir / "install.sh")
        res_web_acc = subprocess.run(
            ["bash", str(web_accept_dir / "install.sh"), "--skip-deps"],
            env={**ru_env, "HOME": str(tmp_path / "home_web_acc")},
            input="д\nд\n",
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Скачивание Just Photo Copier (v99.0.0)" in res_web_acc.stdout
        assert "UPDATED_INSTALLER_RAN:99.0.0:--skip-deps --skip-update-check --skip-location-confirm" in res_web_acc.stdout
        assert '99.0.0' in (web_accept_dir / "src" / "just_photo_copier" / "__init__.py").read_text(encoding="utf-8")

        # 7) uninstall.sh localization (RU + EN)
        uninst_home = tmp_path / "home_uninst"
        res_uninst_ru = subprocess.run(
            ["bash", str(REPO_ROOT / "uninstall.sh")],
            env={**ru_env, "HOME": str(uninst_home)},
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Ярлык приложения не найден" in res_uninst_ru.stdout
        assert "настройки и история импорта сохранены" in res_uninst_ru.stdout
        res_uninst_en = subprocess.run(
            ["bash", str(REPO_ROOT / "uninstall.sh")],
            env={**en_env, "HOME": str(uninst_home)},
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Desktop entry not found" in res_uninst_en.stdout
        assert "settings and import history were preserved" in res_uninst_en.stdout
    finally:
        server.shutdown()
        server.server_close()
