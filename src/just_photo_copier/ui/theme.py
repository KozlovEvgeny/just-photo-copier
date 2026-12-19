"""Tkinter/ttk visual styling (light & dark themes) and tooltip helper for Just Photo Copier."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ..config import default_cache_dir

LIGHT_PALETTE: dict[str, str] = {
    "bg": "#f4f5f7",
    "surface": "#ffffff",
    "sidebar": "#eef0f4",
    "border": "#d6dae2",
    "text": "#1f2430",
    "muted": "#5c6475",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_soft": "#e8f0fe",
    "thumb_bg": "#e5e7eb",
    "entry_bg": "#ffffff",
    "control_bg": "#e6e9ef",
    "control_active": "#d6dbe4",
    "disabled_bg": "#94a3b8",
    "disabled_fg": "#e2e8f0",
    "badge_jpg": "#374151",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#16a34a",
    "warning": "#b45309",
    "danger": "#dc2626",
    "danger_active": "#b91c1c",
}

DARK_PALETTE: dict[str, str] = {
    "bg": "#181a1f",
    "surface": "#22262e",
    "sidebar": "#1c1f26",
    "border": "#333945",
    "text": "#e5e7eb",
    "muted": "#9ca3af",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_soft": "#1e3a5f",
    "thumb_bg": "#2b303b",
    "entry_bg": "#2a2f3a",
    "control_bg": "#2e3440",
    "control_active": "#3b4252",
    "disabled_bg": "#4b5563",
    "disabled_fg": "#9ca3af",
    "badge_jpg": "#4b5563",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#16a34a",
    "warning": "#fbbf24",
    "danger": "#ef4444",
    "danger_active": "#dc2626",
}

THEMES: dict[str, dict[str, str]] = {
    "light": LIGHT_PALETTE,
    "dark": DARK_PALETTE,
}

# Mutated in-place by apply_theme so all modules see updated colors immediately.
PALETTE: dict[str, str] = dict(LIGHT_PALETTE)
_ACTIVE_THEME: str = "light"


def get_active_theme() -> str:
    """Return the currently applied UI theme name ('light' or 'dark')."""
    return _ACTIVE_THEME


def apply_windows_titlebar_theme(win: tk.Misc, theme_name: str | None = None) -> None:
    """Hint Windows 10/11 DWM to use a dark or light title bar matching the active theme."""
    if sys.platform != "win32":
        return
    resolved = theme_name or _ACTIVE_THEME
    use_dark = 1 if resolved == "dark" else 0
    try:
        import ctypes

        win.update_idletasks()
        hwnd = int(win.winfo_id())
        if not hwnd:
            return
        parent_hwnd = ctypes.windll.user32.GetParent(hwnd)
        target_hwnd = parent_hwnd or hwnd
        value = ctypes.c_int(use_dark)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11/Win10 20H1+, 1903/1909)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(target_hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
    except Exception:
        pass


def apply_theme(root: tk.Misc, theme_name: str = "light") -> None:
    """Configure light or dark ttk styling on top of 'clam'."""
    global _ACTIVE_THEME
    resolved_name = theme_name if theme_name in THEMES else "light"
    _ACTIVE_THEME = resolved_name
    chosen = THEMES[resolved_name]
    PALETTE.clear()
    PALETTE.update(chosen)
    apply_windows_titlebar_theme(root, resolved_name)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    root.configure(background=PALETTE["bg"])
    root.option_add("*TCombobox*Listbox.background", PALETTE["surface"])
    root.option_add("*TCombobox*Listbox.foreground", PALETTE["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", PALETTE["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    style.configure(
        ".",
        font=("Sans", 10),
        background=PALETTE["bg"],
        foreground=PALETTE["text"],
        fieldbackground=PALETTE["entry_bg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        troughcolor=PALETTE["sidebar"],
    )
    style.configure("TFrame", background=PALETTE["bg"])
    style.configure("Sidebar.TFrame", background=PALETTE["sidebar"])
    style.configure("Card.TFrame", background=PALETTE["surface"])
    style.configure("Toolbar.TFrame", background=PALETTE["surface"])
    style.configure("TPanedwindow", background=PALETTE["border"])
    style.configure("TSeparator", background=PALETTE["border"])

    style.configure("TLabel", background=PALETTE["bg"], foreground=PALETTE["text"])
    style.configure("Sidebar.TLabel", background=PALETTE["sidebar"], foreground=PALETTE["text"])
    style.configure("Section.TLabel", background=PALETTE["sidebar"], foreground=PALETTE["muted"], font=("Sans", 8, "bold"))
    style.configure("Muted.TLabel", background=PALETTE["bg"], foreground=PALETTE["muted"], font=("Sans", 9))
    style.configure("Surface.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"])
    style.configure("SurfaceMuted.TLabel", background=PALETTE["surface"], foreground=PALETTE["muted"], font=("Sans", 9))
    style.configure("Mono.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=("Monospace", 9))
    style.configure("Warning.TLabel", background=PALETTE["bg"], foreground=PALETTE["warning"], font=("Sans", 9))
    style.configure("Link.TLabel", background=PALETTE["bg"], foreground=PALETTE["accent"], font=("Sans", 10, "underline"))

    style.configure("TLabelframe", background=PALETTE["bg"], bordercolor=PALETTE["border"])
    style.configure("TLabelframe.Label", background=PALETTE["bg"], foreground=PALETTE["text"], font=("Sans", 9, "bold"))

    style.configure(
        "TEntry",
        fieldbackground=PALETTE["entry_bg"],
        foreground=PALETTE["text"],
        insertcolor=PALETTE["text"],
        bordercolor=PALETTE["border"],
    )
    style.map(
        "TEntry",
        fieldbackground=[("readonly", PALETTE["sidebar"]), ("disabled", PALETTE["sidebar"])],
        foreground=[("disabled", PALETTE["muted"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=PALETTE["entry_bg"],
        background=PALETTE["control_bg"],
        foreground=PALETTE["text"],
        arrowcolor=PALETTE["text"],
        bordercolor=PALETTE["border"],
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", PALETTE["entry_bg"]), ("disabled", PALETTE["sidebar"])],
        foreground=[("readonly", PALETTE["text"]), ("disabled", PALETTE["muted"])],
        background=[("active", PALETTE["control_active"])],
    )

    style.configure(
        "TButton",
        background=PALETTE["control_bg"],
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border"],
        padding=(10, 5),
    )
    style.map(
        "TButton",
        background=[("disabled", PALETTE["sidebar"]), ("active", PALETTE["control_active"])],
        foreground=[("disabled", PALETTE["muted"])],
    )

    style.configure(
        "Accent.TButton",
        background=PALETTE["accent"],
        foreground="#ffffff",
        font=("Sans", 10, "bold"),
        padding=(14, 6),
        borderwidth=0,
    )
    style.map(
        "Accent.TButton",
        background=[("disabled", PALETTE["disabled_bg"]), ("active", PALETTE["accent_hover"])],
        foreground=[("disabled", PALETTE["disabled_fg"]), ("active", "#ffffff")],
    )

    style.configure(
        "Danger.TButton",
        background=PALETTE["danger"],
        foreground="#ffffff",
        padding=(10, 5),
        borderwidth=0,
    )
    style.map("Danger.TButton", background=[("active", PALETTE["danger_active"])])

    style.configure("Tag.TButton", font=("Monospace", 9, "bold"), padding=(6, 3))

    style.configure("TCheckbutton", background=PALETTE["bg"], foreground=PALETTE["text"])
    style.map("TCheckbutton", background=[("active", PALETTE["bg"])])
    style.configure("Toolbar.TCheckbutton", background=PALETTE["surface"], foreground=PALETTE["text"])
    style.map("Toolbar.TCheckbutton", background=[("active", PALETTE["surface"])])

    style.configure("Sidebar.TRadiobutton", background=PALETTE["sidebar"], foreground=PALETTE["text"], padding=(4, 3))
    style.map("Sidebar.TRadiobutton", background=[("active", PALETTE["sidebar"])])

    style.configure("TNotebook", background=PALETTE["bg"], bordercolor=PALETTE["border"])
    style.configure(
        "TNotebook.Tab",
        background=PALETTE["sidebar"],
        foreground=PALETTE["muted"],
        padding=(12, 6),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PALETTE["surface"]), ("active", PALETTE["control_bg"])],
        foreground=[("selected", PALETTE["text"]), ("active", PALETTE["text"])],
    )

    style.configure(
        "TScrollbar",
        background=PALETTE["control_bg"],
        troughcolor=PALETTE["bg"],
        arrowcolor=PALETTE["text"],
        bordercolor=PALETTE["border"],
    )
    style.configure(
        "TProgressbar",
        background=PALETTE["accent"],
        troughcolor=PALETTE["control_bg"],
        bordercolor=PALETTE["border"],
    )


class ToolTip:
    """Lightweight hover tooltip for Tkinter widgets."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self._widget = widget
        self._text = text
        self._tip_win: tk.Toplevel | None = None
        self._after_id: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: tk.Event) -> None:
        self._cancel()
        self._after_id = self._widget.after(450, self._show)

    def _cancel(self) -> None:
        if self._after_id is not None:
            self._widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self) -> None:
        if self._tip_win is not None or not self._text:
            return
        x = self._widget.winfo_rootx() + 12
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        win = tk.Toplevel(self._widget)
        win.wm_overrideredirect(True)
        win.wm_geometry(f"+{x}+{y}")
        lbl = tk.Label(
            win,
            text=self._text,
            background="#111827",
            foreground="#f9fafb",
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=4,
            font=("Sans", 9),
            justify="left",
            wraplength=320,
        )
        lbl.pack()
        self._tip_win = win

    def _hide(self, _event: tk.Event | None = None) -> None:
        self._cancel()
        if self._tip_win is not None:
            self._tip_win.destroy()
            self._tip_win = None


def _detect_icon_themes() -> list[str]:
    themes: list[str] = []
    xfconf = shutil.which("xfconf-query")
    if xfconf:
        try:
            res = subprocess.run(
                [xfconf, "-c", "xsettings", "-p", "/Net/IconThemeName"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                themes.append(res.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass

    gsettings = shutil.which("gsettings")
    if not themes and gsettings:
        try:
            res = subprocess.run(
                [gsettings, "get", "org.gnome.desktop.interface", "icon-theme"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                themes.append(res.stdout.strip().strip("'\""))
        except (OSError, subprocess.TimeoutExpired):
            pass

    for fallback in ("Papirus", "Adwaita", "breeze", "gnome", "hicolor"):
        if fallback not in themes:
            themes.append(fallback)
    return themes


def _find_theme_icon(icon_name: str = "camera-photo") -> Path | None:
    roots = [Path.home() / ".local" / "share" / "icons", Path("/usr/share/icons")]
    sizes = ("64x64", "48x48", "32x32", "scalable")
    categories = ("devices", "apps", "categories")
    exts = (".png", ".svg")

    for theme in _detect_icon_themes():
        for root in roots:
            theme_dir = root / theme
            if not theme_dir.is_dir():
                continue
            for size in sizes:
                for cat in categories:
                    for ext in exts:
                        cand = theme_dir / size / cat / f"{icon_name}{ext}"
                        if cand.is_file():
                            return cand
    return None


def _rasterize_svg_to_png(svg_path: Path, cache_dir: Path, size: int = 64) -> Path | None:
    key = hashlib.blake2b(f"{svg_path}:{svg_path.stat().st_mtime_ns}:{size}".encode("utf-8"), digest_size=12).hexdigest()
    cached = cache_dir / f"app_icon_{key}.png"
    if cached.is_file():
        return cached

    cache_dir.mkdir(parents=True, exist_ok=True)
    rsvg = shutil.which("rsvg-convert")
    magick = shutil.which("magick") or shutil.which("convert")
    inkscape = shutil.which("inkscape")

    cmd: list[str] | None = None
    if rsvg:
        cmd = [rsvg, "-w", str(size), "-h", str(size), "-o", str(cached), str(svg_path)]
    elif magick:
        cmd = [magick, "-background", "none", str(svg_path), "-resize", f"{size}x{size}", f"PNG32:{cached}"]
    elif inkscape:
        cmd = [inkscape, str(svg_path), f"--export-filename={cached}", f"--export-width={size}", f"--export-height={size}"]

    if not cmd:
        return None
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=5, check=False)
        if res.returncode == 0 and cached.is_file():
            return cached
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def load_app_icons(cache_dir: Path | None = None) -> list[tk.PhotoImage]:
    """Load the 'camera-photo' icon matching the .desktop file for window/taskbar iconphoto."""
    cdir = cache_dir or default_cache_dir()
    candidates: list[Path] = []

    theme_icon = _find_theme_icon("camera-photo")
    if theme_icon is not None:
        if theme_icon.suffix.lower() == ".png":
            candidates.append(theme_icon)
        elif theme_icon.suffix.lower() == ".svg":
            png = _rasterize_svg_to_png(theme_icon, cdir, size=64)
            if png is not None:
                candidates.append(png)

    bundled = Path(__file__).parent / "camera-photo.png"
    if bundled.is_file() and bundled not in candidates:
        candidates.append(bundled)

    icons: list[tk.PhotoImage] = []
    for path in candidates:
        try:
            icons.append(tk.PhotoImage(file=str(path)))
            break
        except tk.TclError:
            continue
    return icons


def load_windows_icon_path(cache_dir: Path | None = None) -> Path | None:
    """Return path to a multi-resolution .ico for Windows taskbar/window iconbitmap."""
    ui_dir = Path(__file__).parent
    bundled_ico = ui_dir / "camera-photo.ico"
    if bundled_ico.is_file():
        return bundled_ico

    bundled_png = ui_dir / "camera-photo.png"
    if not bundled_png.is_file():
        return None

    cdir = cache_dir or default_cache_dir()
    cached_ico = cdir / "camera-photo.ico"
    if cached_ico.is_file():
        return cached_ico

    try:
        from PIL import Image

        cdir.mkdir(parents=True, exist_ok=True)
        with Image.open(bundled_png) as img:
            img.save(
                cached_ico,
                format="ICO",
                sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)],
            )
        if cached_ico.is_file():
            return cached_ico
    except Exception:
        pass
    return None
