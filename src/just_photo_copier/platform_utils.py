"""Cross-platform OS helpers for Linux, Windows, and macOS."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path


APP_USER_MODEL_ID = "KozlovEvgeny.JustPhotoCopier"
_WINDOWS_DPI_AWARE_APPLIED = False
_XFT_DPI_RE = re.compile(r"^Xft\.dpi:\s*([0-9]+(?:\.[0-9]+)?)\s*$", re.MULTILINE)


def enable_windows_dpi_awareness() -> bool:
    """Declare process DPI awareness on Windows before creating any Tk window."""
    global _WINDOWS_DPI_AWARE_APPLIED
    if sys.platform != "win32":
        return False
    if _WINDOWS_DPI_AWARE_APPLIED:
        return True
    try:
        import ctypes

        shcore = getattr(getattr(ctypes, "windll", None), "shcore", None)
        set_awareness = getattr(shcore, "SetProcessDpiAwareness", None)
        if set_awareness is not None:
            hr = int(set_awareness(1))  # PROCESS_SYSTEM_DPI_AWARE
            # 0 = S_OK, -2147024891 (0x80070005) = E_ACCESSDENIED (already set)
            if hr in (0, -2147024891):
                _WINDOWS_DPI_AWARE_APPLIED = True
                return True
        user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
        legacy_fn = getattr(user32, "SetProcessDPIAware", None)
        if legacy_fn is not None and int(legacy_fn()) != 0:
            _WINDOWS_DPI_AWARE_APPLIED = True
            return True
    except (OSError, AttributeError, ValueError, TypeError):
        pass
    return False


def get_windows_system_dpi() -> float | None:
    """Return the Windows system DPI (e.g. 96.0, 120.0, 144.0) or None if unavailable."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
        get_dpi = getattr(user32, "GetDpiForSystem", None)
        if get_dpi is not None:
            val = int(get_dpi())
            if val >= 96:
                return float(val)
        gdi32 = getattr(getattr(ctypes, "windll", None), "gdi32", None)
        if user32 is not None and gdi32 is not None:
            dc = user32.GetDC(0)
            if dc:
                try:
                    val = int(gdi32.GetDeviceCaps(dc, 88))  # LOGPIXELSX
                    if val >= 96:
                        return float(val)
                finally:
                    user32.ReleaseDC(0, dc)
    except (OSError, AttributeError, ValueError, TypeError):
        pass
    return None


def detect_linux_xft_dpi() -> float | None:
    """Return explicit X11/desktop DPI scaling (Xft.dpi or env scale factor) on Linux."""
    if not sys.platform.startswith("linux"):
        return None
    xrdb = shutil.which("xrdb")
    if xrdb:
        try:
            res = subprocess.run(
                [xrdb, "-query"],
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                m = _XFT_DPI_RE.search(res.stdout)
                if m:
                    val = float(m.group(1))
                    if val >= 72.0:
                        return val
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    for env_key in ("QT_SCALE_FACTOR", "GDK_SCALE"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            try:
                factor = float(raw)
                if factor >= 1.25:
                    return 96.0 * factor
            except ValueError:
                pass
    return None


def set_windows_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Assign an explicit AppUserModelID on Windows so the taskbar uses our icon instead of pythonw.exe."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        shell32 = getattr(getattr(ctypes, "windll", None), "shell32", None)
        fn = getattr(shell32, "SetCurrentProcessExplicitAppUserModelID", None)
        if fn is None:
            return False
        return int(fn(str(app_id))) == 0
    except (OSError, AttributeError, ValueError, TypeError):
        return False


def subprocess_no_window_kwargs() -> dict[str, int]:
    """Return subprocess kwargs that suppress console windows on Windows GUI runs."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if flags:
            return {"creationflags": flags}
    return {}


def is_windows_hidden_or_system(entry: os.DirEntry[str]) -> bool:
    """Return True if ``entry`` carries Windows Hidden or System file attributes."""
    if sys.platform != "win32":
        return False
    hidden_mask = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0)
    system_mask = getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0)
    mask = hidden_mask | system_mask
    if not mask:
        return False
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & mask)


def _launch_detached(cmd: list[str]) -> bool:
    """Launch a detached GUI command and return False if it immediately fails."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    wait_fn = getattr(proc, "wait", None)
    if wait_fn is None:
        return True
    try:
        return int(wait_fn(timeout=0.25)) == 0
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        return False


def open_in_file_manager(path: Path) -> bool:
    """Open ``path`` in the platform's native file explorer; return True if launched."""
    try:
        if not path.exists():
            return False
    except OSError:
        return False

    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            try:
                startfile(str(path))
                return True
            except OSError:
                pass
        explorer = shutil.which("explorer")
        if explorer:
            # Note: explorer.exe often exits with status 1 even when a window opens cleanly.
            try:
                subprocess.Popen(
                    [explorer, str(path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except OSError:
                return False
        return False
    if sys.platform == "darwin":
        opener = shutil.which("open")
        if not opener and Path("/usr/bin/open").is_file():
            opener = "/usr/bin/open"
        if opener:
            return _launch_detached([opener, str(path)])
        return False

    # Prefer `gio open` on Linux so XFCE/desktop custom-FileManager wrappers
    # (e.g. pointing to nemo-desktop) don't shadow the real inode/directory app.
    gio_bin = shutil.which("gio")
    if gio_bin and _launch_detached([gio_bin, "open", str(path)]):
        return True
    opener = shutil.which("xdg-open")
    if opener and _launch_detached([opener, str(path)]):
        return True
    return False
