"""Cross-platform OS helpers for Linux, Windows, and macOS."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path


APP_USER_MODEL_ID = "KozlovEvgeny.JustPhotoCopier"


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


def open_in_file_manager(path: Path) -> bool:
    """Open ``path`` in the platform's native file explorer; return True if launched."""
    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            startfile(str(path))
            return True
        return False
    if sys.platform == "darwin":
        opener = shutil.which("open")
        if opener:
            subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        return False
    opener = shutil.which("xdg-open")
    if opener:
        subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    return False
