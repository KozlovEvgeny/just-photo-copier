"""Tkinter/ttk visual styling (light, dark & gray themes) and tooltip helper for Just Photo Copier."""

from __future__ import annotations

import hashlib
import io
import itertools
import re
import shutil
import struct
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Callable

from ..config import default_cache_dir
from ..i18n import get_locale, tr_for

if TYPE_CHECKING:
    from PIL import Image
    from ..config import AppConfig

# Font family resolution cached per Tk interpreter session.
_UI_FONT_FAMILY: str | None = None
_MONO_FONT_FAMILY: str | None = None


def resolve_font_families(root: tk.Misc | None = None) -> tuple[str, str]:
    """Detect the cleanest modern UI and monospace font families available."""
    global _UI_FONT_FAMILY, _MONO_FONT_FAMILY
    if _UI_FONT_FAMILY is not None and _MONO_FONT_FAMILY is not None:
        return _UI_FONT_FAMILY, _MONO_FONT_FAMILY

    if sys.platform == "win32":
        ui_candidates = ("Segoe UI Variable Text", "Segoe UI", "Arial")
        mono_candidates = ("Cascadia Mono", "Consolas", "Courier New")
    elif sys.platform == "darwin":
        ui_candidates = ("SF Pro Text", "Helvetica Neue", "Helvetica")
        mono_candidates = ("SF Mono", "Menlo", "Monaco")
    else:
        ui_candidates = ("Inter", "Cantarell", "Noto Sans", "Ubuntu", "DejaVu Sans", "Sans")
        mono_candidates = ("JetBrains Mono", "Cascadia Mono", "Noto Sans Mono", "DejaVu Sans Mono", "Monospace")

    try:
        import tkinter.font as tkfont

        available = set(tkfont.families(root))
    except Exception:
        available = set()

    ui_fam = next((f for f in ui_candidates if f in available), ui_candidates[-1])
    mono_fam = next((f for f in mono_candidates if f in available), mono_candidates[-1])
    _UI_FONT_FAMILY = ui_fam
    _MONO_FONT_FAMILY = mono_fam
    return ui_fam, mono_fam


def ui_font(size: int = 10, weight: str = "normal") -> tuple[str, ...]:
    """Return a clean platform-native UI font tuple."""
    fam = _UI_FONT_FAMILY or ("Segoe UI" if sys.platform == "win32" else "Sans")
    if weight and weight != "normal":
        return (fam, size, weight)
    return (fam, size)


def mono_font(size: int = 9, weight: str = "normal") -> tuple[str, ...]:
    """Return a clean platform-native monospace font tuple."""
    fam = _MONO_FONT_FAMILY or ("Consolas" if sys.platform == "win32" else "Monospace")
    if weight and weight != "normal":
        return (fam, size, weight)
    return (fam, size)


LIGHT_PALETTE: dict[str, str] = {
    "bg": "#f4f6f9",
    "surface": "#ffffff",
    "surface_alt": "#eef1f6",
    "sidebar": "#eaedf2",
    "border": "#d6dce6",
    "border_strong": "#bac3d2",
    "text": "#181d27",
    "muted": "#5e677a",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_soft": "#e8f0fe",
    "accent_fg": "#ffffff",
    "accent_text": "#1d4ed8",
    "thumb_bg": "#e6e9ef",
    "entry_bg": "#ffffff",
    "control_bg": "#e6eaf0",
    "control_active": "#d8dee8",
    "disabled_bg": "#cbd5e1",
    "disabled_fg": "#94a3b8",
    "switch_off": "#c4ccd8",
    "badge_jpg": "#374151",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#15803d",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#111827",
    "warning": "#b45309",
    "danger": "#dc2626",
    "danger_active": "#b91c1c",
    "tooltip_bg": "#1e2430",
    "tooltip_fg": "#f5f7fa",
}

LIGHT_GRAY_PALETTE: dict[str, str] = {
    "bg": "#f3f3f3",
    "surface": "#ffffff",
    "surface_alt": "#ebebeb",
    "sidebar": "#e8e8e8",
    "border": "#d4d4d4",
    "border_strong": "#b5b5b5",
    "text": "#1a1a1a",
    "muted": "#616161",
    "accent": "#525252",
    "accent_hover": "#3d3d3d",
    "accent_soft": "#e2e2e2",
    "accent_fg": "#ffffff",
    "accent_text": "#2e2e2e",
    "thumb_bg": "#e5e5e5",
    "entry_bg": "#ffffff",
    "control_bg": "#e6e6e6",
    "control_active": "#d6d6d6",
    "disabled_bg": "#d4d4d4",
    "disabled_fg": "#8c8c8c",
    "switch_off": "#c2c2c2",
    "badge_jpg": "#525252",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#15803d",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#1a1a1a",
    "warning": "#b45309",
    "danger": "#dc2626",
    "danger_active": "#b91c1c",
    "tooltip_bg": "#262626",
    "tooltip_fg": "#f5f5f5",
}

DARK_PALETTE: dict[str, str] = {
    "bg": "#13161b",
    "surface": "#1c2028",
    "surface_alt": "#242933",
    "sidebar": "#171a21",
    "border": "#2d3340",
    "border_strong": "#3e4657",
    "text": "#edf0f5",
    "muted": "#929cad",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_soft": "#1b3152",
    "accent_fg": "#ffffff",
    "accent_text": "#60a5fa",
    "thumb_bg": "#252a34",
    "entry_bg": "#15181f",
    "control_bg": "#262b35",
    "control_active": "#323947",
    "disabled_bg": "#323845",
    "disabled_fg": "#6b7382",
    "switch_off": "#3b4252",
    "badge_jpg": "#4b5563",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#16a34a",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#111827",
    "warning": "#fbbf24",
    "danger": "#ef4444",
    "danger_active": "#dc2626",
    "tooltip_bg": "#2b303b",
    "tooltip_fg": "#f5f7fa",
}

GRAY_PALETTE: dict[str, str] = {
    "bg": "#191919",
    "surface": "#232323",
    "surface_alt": "#2c2c2c",
    "sidebar": "#1e1e1e",
    "border": "#363636",
    "border_strong": "#4c4c4c",
    "text": "#ececec",
    "muted": "#9e9e9e",
    "accent": "#686868",
    "accent_hover": "#7a7a7a",
    "accent_soft": "#343434",
    "accent_fg": "#ffffff",
    "accent_text": "#f0f0f0",
    "thumb_bg": "#2a2a2a",
    "entry_bg": "#1c1c1c",
    "control_bg": "#2f2f2f",
    "control_active": "#3d3d3d",
    "disabled_bg": "#383838",
    "disabled_fg": "#737373",
    "switch_off": "#454545",
    "badge_jpg": "#525252",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#16a34a",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#111827",
    "warning": "#fbbf24",
    "danger": "#ef4444",
    "danger_active": "#dc2626",
    "tooltip_bg": "#2b2b2b",
    "tooltip_fg": "#f2f2f2",
}

LIGHT_ORANGE_PALETTE: dict[str, str] = {
    "bg": "#faf6f2",
    "surface": "#ffffff",
    "surface_alt": "#f5ede4",
    "sidebar": "#f2e8de",
    "border": "#e5d5c5",
    "border_strong": "#d2b9a2",
    "text": "#231a14",
    "muted": "#756355",
    "accent": "#ea580c",
    "accent_hover": "#c2410c",
    "accent_soft": "#ffedd5",
    "accent_fg": "#ffffff",
    "accent_text": "#c2410c",
    "thumb_bg": "#eee4da",
    "entry_bg": "#ffffff",
    "control_bg": "#efe5da",
    "control_active": "#e4d5c6",
    "disabled_bg": "#dfd2c5",
    "disabled_fg": "#a39182",
    "switch_off": "#d5c4b4",
    "badge_jpg": "#57534e",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#15803d",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#1c1917",
    "warning": "#b45309",
    "danger": "#dc2626",
    "danger_active": "#b91c1c",
    "tooltip_bg": "#2a211b",
    "tooltip_fg": "#faf6f2",
}

DARK_ORANGE_PALETTE: dict[str, str] = {
    "bg": "#181411",
    "surface": "#221c18",
    "surface_alt": "#2b241e",
    "sidebar": "#1d1814",
    "border": "#3a3028",
    "border_strong": "#4f4136",
    "text": "#f5efe9",
    "muted": "#ad9c8e",
    "accent": "#ea580c",
    "accent_hover": "#f97316",
    "accent_soft": "#432412",
    "accent_fg": "#ffffff",
    "accent_text": "#fb923c",
    "thumb_bg": "#2c251f",
    "entry_bg": "#1a1512",
    "control_bg": "#2f2720",
    "control_active": "#3d332a",
    "disabled_bg": "#362d26",
    "disabled_fg": "#7a6b5f",
    "switch_off": "#463a30",
    "badge_jpg": "#57534e",
    "badge_raw": "#d97706",
    "badge_pair": "#7c3aed",
    "badge_video": "#0284c7",
    "badge_dup": "#16a34a",
    "badge_warn": "#facc15",
    "badge_warn_fg": "#1c1917",
    "warning": "#fbbf24",
    "danger": "#ef4444",
    "danger_active": "#dc2626",
    "tooltip_bg": "#302822",
    "tooltip_fg": "#f5efe9",
}

from ..platform_utils import detect_linux_xft_dpi, get_windows_system_dpi

_UI_SCALE: float = 1.0
_TTK_INDICATOR_REFS: dict[tuple[int, str], list[object]] = {}
_INTERP_SEQ = itertools.count(1)


def _interp_token(widget: tk.Misc | None) -> int:
    """Return a unique monotonic ID for the current Tk root interpreter."""
    root = widget._root() if (widget is not None and hasattr(widget, "_root")) else tk._default_root
    if root is None:
        return 0
    tok = getattr(root, "_jpc_interp_token", None)
    if tok is None:
        tok = next(_INTERP_SEQ)
        setattr(root, "_jpc_interp_token", tok)
    return int(tok)


def pil_image_to_tk(img: "Image.Image", *, master: tk.Misc | None = None) -> tk.PhotoImage:
    """Convert a PIL Image to a Tkinter PhotoImage without requiring PIL.ImageTk."""
    try:
        from PIL import ImageTk

        return ImageTk.PhotoImage(img, master=master)
    except Exception:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return tk.PhotoImage(data=buf.getvalue(), master=master)


def get_ui_scale() -> float:
    """Return the active UI pixel scale factor (>= 1.0)."""
    return _UI_SCALE


def scale_px(value: int | float, minimum: int = 1) -> int:
    """Scale a baseline 96-DPI pixel measurement by the active UI scale factor."""
    return max(minimum, int(round(value * _UI_SCALE)))


def configure_hidpi(root: tk.Misc) -> float:
    """Configure Tk DPI scaling on Windows/Linux and compute the active pixel scale factor."""
    global _UI_SCALE
    if sys.platform == "darwin":
        _UI_SCALE = 1.0
        return _UI_SCALE

    dpi: float | None = None
    if sys.platform == "win32":
        dpi = get_windows_system_dpi()
        if dpi is None:
            try:
                dpi = float(root.winfo_fpixels("1i"))
            except tk.TclError:
                dpi = 96.0
    elif sys.platform.startswith("linux"):
        dpi = detect_linux_xft_dpi()

    if dpi is not None and dpi > 96.0:
        clamped_dpi = max(96.0, min(384.0, float(dpi)))
        try:
            root.tk.call("tk", "scaling", clamped_dpi / 72.0)
        except tk.TclError:
            pass
        _UI_SCALE = max(1.0, min(3.0, round(clamped_dpi / 96.0, 2)))
    else:
        _UI_SCALE = 1.0
    return _UI_SCALE


THEMES: dict[str, dict[str, str]] = {
    "light": LIGHT_PALETTE,
    "light_gray": LIGHT_GRAY_PALETTE,
    "light_orange": LIGHT_ORANGE_PALETTE,
    "dark": DARK_PALETTE,
    "gray": GRAY_PALETTE,
    "dark_orange": DARK_ORANGE_PALETTE,
}

# Mutated in-place by apply_theme so all modules see updated colors immediately.
PALETTE: dict[str, str] = dict(LIGHT_PALETTE)
_ACTIVE_THEME: str = "light"


def get_active_theme() -> str:
    """Return the currently applied UI theme name."""
    return _ACTIVE_THEME


def apply_windows_titlebar_theme(win: tk.Misc, theme_name: str | None = None) -> None:
    """Hint Windows 10/11 DWM to use a dark or light title bar matching the active theme."""
    if sys.platform != "win32":
        return
    resolved = theme_name or _ACTIVE_THEME
    use_dark = 1 if resolved in ("dark", "gray", "dark_orange") else 0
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


def _hex_rgba(hex_c: str, alpha: int = 255) -> tuple[int, int, int, int]:
    s = hex_c.strip().lstrip("#")
    if len(s) != 6:
        return (128, 128, 128, alpha)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)


def _install_modern_ttk_indicators(style: ttk.Style, palette: dict[str, str]) -> None:
    """Replace ugly default clam checkbox/radio indicators with anti-aliased Pillow images."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return

    px = scale_px(15)
    ss = 4
    s = px * ss
    master = getattr(style, "master", None) or tk._default_root
    interp_id = _interp_token(master)

    def _mk_chk(checked: bool, disabled: bool = False) -> tk.PhotoImage:
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pad = ss
        rad = int(s * 0.24)
        if checked:
            fill = palette["disabled_bg"] if disabled else palette["accent"]
            d.rounded_rectangle((pad, pad, s - pad, s - pad), radius=rad, fill=_hex_rgba(fill))
            ck = palette["disabled_fg"] if disabled else palette["accent_fg"]
            d.line(
                [(int(s * 0.24), int(s * 0.52)), (int(s * 0.43), int(s * 0.72)), (int(s * 0.76), int(s * 0.30))],
                fill=_hex_rgba(ck),
                width=max(ss * 2, int(s * 0.13)),
                joint="curve",
            )
        else:
            fill = palette["surface_alt"] if disabled else palette["entry_bg"]
            bd = palette["border"] if disabled else palette["border_strong"]
            d.rounded_rectangle(
                (pad, pad, s - pad, s - pad),
                radius=rad,
                fill=_hex_rgba(fill),
                outline=_hex_rgba(bd),
                width=max(ss, int(ss * 1.4)),
            )
        return pil_image_to_tk(img.resize((px, px), Image.Resampling.LANCZOS), master=master)

    def _mk_rad(selected: bool, disabled: bool = False) -> tk.PhotoImage:
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pad = ss
        if selected:
            fill = palette["disabled_bg"] if disabled else palette["accent"]
            d.ellipse((pad, pad, s - pad, s - pad), fill=_hex_rgba(fill))
            inner = int(s * 0.30)
            dot = palette["disabled_fg"] if disabled else palette["accent_fg"]
            d.ellipse((inner, inner, s - inner, s - inner), fill=_hex_rgba(dot))
        else:
            fill = palette["surface_alt"] if disabled else palette["entry_bg"]
            bd = palette["border"] if disabled else palette["border_strong"]
            d.ellipse(
                (pad, pad, s - pad, s - pad),
                fill=_hex_rgba(fill),
                outline=_hex_rgba(bd),
                width=max(ss, int(ss * 1.4)),
            )
        return pil_image_to_tk(img.resize((px, px), Image.Resampling.LANCZOS), master=master)

    theme_key = _ACTIVE_THEME
    cache_key = (interp_id, theme_key)
    chk_el = f"ModernCheck_{theme_key}"
    rad_el = f"ModernRadio_{theme_key}"
    if cache_key not in _TTK_INDICATOR_REFS:
        # Prune stale entries from previously destroyed Tk roots
        stale = [k for k in _TTK_INDICATOR_REFS if k[0] != interp_id]
        for k in stale:
            _TTK_INDICATOR_REFS.pop(k, None)
        chk_off = _mk_chk(False)
        chk_on = _mk_chk(True)
        chk_off_d = _mk_chk(False, True)
        chk_on_d = _mk_chk(True, True)
        rad_off = _mk_rad(False)
        rad_on = _mk_rad(True)
        rad_off_d = _mk_rad(False, True)
        rad_on_d = _mk_rad(True, True)
        _TTK_INDICATOR_REFS[cache_key] = [chk_off, chk_on, chk_off_d, chk_on_d, rad_off, rad_on, rad_off_d, rad_on_d]
        try:
            style.element_create(
                chk_el,
                "image",
                chk_off,
                ("selected", "disabled", chk_on_d),
                ("disabled", chk_off_d),
                ("selected", chk_on),
                sticky="w",
            )
        except tk.TclError:
            pass
        try:
            style.element_create(
                rad_el,
                "image",
                rad_off,
                ("selected", "disabled", rad_on_d),
                ("disabled", rad_off_d),
                ("selected", rad_on),
                sticky="w",
            )
        except tk.TclError:
            pass

    for st_name in ("TCheckbutton", "Toolbar.TCheckbutton", "Surface.TCheckbutton"):
        try:
            style.layout(
                st_name,
                [
                    (
                        "Checkbutton.padding",
                        {
                            "sticky": "nswe",
                            "children": [
                                (chk_el, {"side": "left", "sticky": ""}),
                                (
                                    "Checkbutton.focus",
                                    {
                                        "side": "left",
                                        "sticky": "w",
                                        "children": [("Checkbutton.label", {"sticky": "nswe"})],
                                    },
                                ),
                            ],
                        },
                    )
                ],
            )
        except tk.TclError:
            pass

    for st_name in ("TRadiobutton", "Sidebar.TRadiobutton"):
        try:
            style.layout(
                st_name,
                [
                    (
                        "Radiobutton.padding",
                        {
                            "sticky": "nswe",
                            "children": [
                                (rad_el, {"side": "left", "sticky": ""}),
                                (
                                    "Radiobutton.focus",
                                    {
                                        "side": "left",
                                        "sticky": "w",
                                        "children": [("Radiobutton.label", {"sticky": "nswe"})],
                                    },
                                ),
                            ],
                        },
                    )
                ],
            )
        except tk.TclError:
            pass


def apply_theme(root: tk.Misc, theme_name: str = "light") -> None:
    """Configure light, light_gray, dark, or gray ttk styling on top of 'clam' with modern fonts & indicators."""
    global _ACTIVE_THEME
    resolved_name = theme_name if theme_name in THEMES else "light"
    _ACTIVE_THEME = resolved_name
    chosen = THEMES[resolved_name]
    PALETTE.clear()
    PALETTE.update(chosen)
    if isinstance(root, tk.Tk):
        configure_hidpi(root)
    resolve_font_families(root)
    apply_windows_titlebar_theme(root, resolved_name)
    install_text_clipboard_support(root)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    root.configure(background=PALETTE["bg"])
    root.option_add("*TCombobox*Listbox.background", PALETTE["surface"])
    root.option_add("*TCombobox*Listbox.foreground", PALETTE["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", PALETTE["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", PALETTE["accent_fg"])
    root.option_add("*TCombobox*Listbox.font", ui_font(9))
    root.option_add("*TCombobox*Listbox.relief", "flat")
    root.option_add("*TCombobox*Listbox.borderWidth", 1)

    style.configure(
        ".",
        font=ui_font(9),
        background=PALETTE["bg"],
        foreground=PALETTE["text"],
        fieldbackground=PALETTE["entry_bg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        troughcolor=PALETTE["bg"],
        focuscolor=PALETTE["accent"],
    )
    style.configure("TFrame", background=PALETTE["bg"])
    style.configure("Sidebar.TFrame", background=PALETTE["sidebar"])
    style.configure("Card.TFrame", background=PALETTE["surface"])
    style.configure("SurfaceAlt.TFrame", background=PALETTE["surface_alt"])
    style.configure("Toolbar.TFrame", background=PALETTE["surface"])
    style.configure("TPanedwindow", background=PALETTE["border"])
    style.configure("TSeparator", background=PALETTE["border"])

    style.configure("TLabel", background=PALETTE["bg"], foreground=PALETTE["text"], font=ui_font(9))
    style.configure("Sidebar.TLabel", background=PALETTE["sidebar"], foreground=PALETTE["text"], font=ui_font(9))
    style.configure(
        "Section.TLabel",
        background=PALETTE["sidebar"],
        foreground=PALETTE["muted"],
        font=ui_font(8, "bold"),
    )
    style.configure("Muted.TLabel", background=PALETTE["bg"], foreground=PALETTE["muted"], font=ui_font(9))
    style.configure("Surface.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=ui_font(9))
    style.configure("SurfaceMuted.TLabel", background=PALETTE["surface"], foreground=PALETTE["muted"], font=ui_font(9))
    style.configure("Mono.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=mono_font(9))
    style.configure("Warning.TLabel", background=PALETTE["bg"], foreground=PALETTE["warning"], font=ui_font(9))
    style.configure("Link.TLabel", background=PALETTE["surface"], foreground=PALETTE["accent_text"], font=ui_font(9, "underline"))

    style.configure("TLabelframe", background=PALETTE["surface"], bordercolor=PALETTE["border"], relief="solid")
    style.configure("TLabelframe.Label", background=PALETTE["surface"], foreground=PALETTE["text"], font=ui_font(9, "bold"))

    style.configure(
        "TEntry",
        fieldbackground=PALETTE["entry_bg"],
        foreground=PALETTE["text"],
        insertcolor=PALETTE["text"],
        bordercolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        padding=(scale_px(8), scale_px(5)),
        font=ui_font(9),
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", PALETTE["accent"])],
        lightcolor=[("focus", PALETTE["accent"])],
        darkcolor=[("focus", PALETTE["accent"])],
        fieldbackground=[("readonly", PALETTE["surface_alt"]), ("disabled", PALETTE["surface_alt"])],
        foreground=[("disabled", PALETTE["muted"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=PALETTE["entry_bg"],
        background=PALETTE["control_bg"],
        foreground=PALETTE["text"],
        arrowcolor=PALETTE["muted"],
        bordercolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        arrowsize=scale_px(12),
        padding=(scale_px(8), scale_px(4)),
        font=ui_font(9),
    )
    style.map(
        "TCombobox",
        bordercolor=[("focus", PALETTE["accent"]), ("active", PALETTE["border_strong"])],
        lightcolor=[("focus", PALETTE["accent"])],
        darkcolor=[("focus", PALETTE["accent"])],
        fieldbackground=[("readonly", PALETTE["entry_bg"]), ("disabled", PALETTE["surface_alt"])],
        foreground=[("readonly", PALETTE["text"]), ("disabled", PALETTE["muted"])],
        background=[("active", PALETTE["control_active"])],
        arrowcolor=[("active", PALETTE["text"]), ("disabled", PALETTE["disabled_fg"])],
    )

    style.configure(
        "TButton",
        background=PALETTE["control_bg"],
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border"],
        lightcolor=PALETTE["control_bg"],
        darkcolor=PALETTE["control_bg"],
        borderwidth=1,
        relief="flat",
        padding=(scale_px(11), scale_px(5)),
        font=ui_font(9),
    )
    style.map(
        "TButton",
        background=[("disabled", PALETTE["surface_alt"]), ("pressed", PALETTE["control_active"]), ("active", PALETTE["control_active"])],
        foreground=[("disabled", PALETTE["disabled_fg"])],
        bordercolor=[("active", PALETTE["border_strong"]), ("disabled", PALETTE["border"])],
    )

    style.configure(
        "Accent.TButton",
        background=PALETTE["accent"],
        foreground=PALETTE["accent_fg"],
        font=ui_font(9, "bold"),
        padding=(scale_px(14), scale_px(6)),
        borderwidth=0,
        relief="flat",
    )
    style.map(
        "Accent.TButton",
        background=[("disabled", PALETTE["disabled_bg"]), ("pressed", PALETTE["accent_hover"]), ("active", PALETTE["accent_hover"])],
        foreground=[("disabled", PALETTE["disabled_fg"]), ("active", PALETTE["accent_fg"])],
    )

    style.configure(
        "Danger.TButton",
        background=PALETTE["danger"],
        foreground="#ffffff",
        font=ui_font(9, "bold"),
        padding=(scale_px(10), scale_px(5)),
        borderwidth=0,
        relief="flat",
    )
    style.map(
        "Danger.TButton",
        background=[("disabled", PALETTE["disabled_bg"]), ("active", PALETTE["danger_active"])],
        foreground=[("disabled", PALETTE["disabled_fg"])],
    )

    style.configure(
        "Tag.TButton",
        font=mono_font(9, "bold"),
        padding=(scale_px(7), scale_px(3)),
        background=PALETTE["surface_alt"],
        foreground=PALETTE["accent_text"],
        bordercolor=PALETTE["border"],
    )
    style.map(
        "Tag.TButton",
        background=[("active", PALETTE["accent_soft"])],
        bordercolor=[("active", PALETTE["accent"])],
    )

    style.configure(
        "TCheckbutton",
        background=PALETTE["bg"],
        foreground=PALETTE["text"],
        font=ui_font(9),
        padding=(scale_px(2), scale_px(2)),
    )
    style.map("TCheckbutton", background=[("active", PALETTE["bg"])])
    style.configure(
        "Surface.TCheckbutton",
        background=PALETTE["surface"],
        foreground=PALETTE["text"],
        font=ui_font(9),
        padding=(scale_px(2), scale_px(2)),
    )
    style.map("Surface.TCheckbutton", background=[("active", PALETTE["surface"])])
    style.configure(
        "Toolbar.TCheckbutton",
        background=PALETTE["surface"],
        foreground=PALETTE["text"],
        font=ui_font(9),
        padding=(scale_px(2), scale_px(2)),
    )
    style.map("Toolbar.TCheckbutton", background=[("active", PALETTE["surface"])])

    style.configure(
        "Sidebar.TRadiobutton",
        background=PALETTE["sidebar"],
        foreground=PALETTE["text"],
        padding=(scale_px(4), scale_px(3)),
        font=ui_font(9),
    )
    style.map("Sidebar.TRadiobutton", background=[("active", PALETTE["sidebar"])])

    _install_modern_ttk_indicators(style, PALETTE)

    style.configure("TNotebook", background=PALETTE["bg"], bordercolor=PALETTE["border"], borderwidth=0)
    style.configure(
        "TNotebook.Tab",
        background=PALETTE["sidebar"],
        foreground=PALETTE["muted"],
        padding=(scale_px(14), scale_px(7)),
        borderwidth=0,
        font=ui_font(9),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PALETTE["surface"]), ("active", PALETTE["control_bg"])],
        foreground=[("selected", PALETTE["text"]), ("active", PALETTE["text"])],
        font=[("selected", ui_font(9, "bold"))],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=PALETTE["border_strong"],
        troughcolor=PALETTE["bg"],
        arrowcolor=PALETTE["bg"],
        bordercolor=PALETTE["bg"],
        darkcolor=PALETTE["border_strong"],
        lightcolor=PALETTE["border_strong"],
        gripcount=0,
        arrowsize=scale_px(1),
        width=scale_px(10),
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", PALETTE["muted"]), ("pressed", PALETTE["muted"])],
    )
    style.configure(
        "TScrollbar",
        background=PALETTE["border_strong"],
        troughcolor=PALETTE["bg"],
        arrowcolor=PALETTE["bg"],
        bordercolor=PALETTE["bg"],
        gripcount=0,
        arrowsize=scale_px(1),
        width=scale_px(10),
    )
    style.configure(
        "TProgressbar",
        background=PALETTE["accent"],
        troughcolor=PALETTE["surface_alt"],
        bordercolor=PALETTE["surface_alt"],
        lightcolor=PALETTE["accent"],
        darkcolor=PALETTE["accent"],
        thickness=scale_px(6),
    )


class ToolTip:
    """Lightweight hover tooltip for Tkinter widgets (including composite frames)."""

    _DELAY_MS = 840
    _WATCH_MS = 150
    _active_tip: "ToolTip | None" = None

    def __init__(self, widget: tk.Widget, text: str, *, recursive: bool = True) -> None:
        self._widget = widget
        self._text = text
        self._tip_win: tk.Toplevel | None = None
        self._after_id: str | None = None
        self._hide_after_id: str | None = None
        self._watch_after_id: str | None = None
        self._bound_ids: set[str] = set()
        setattr(widget, "_jpc_tooltip", self)
        self.bind_target(widget, recursive=recursive)

    def bind_target(self, target: tk.Widget, *, recursive: bool = True) -> None:
        w_id = str(target)
        if w_id not in self._bound_ids:
            self._bound_ids.add(w_id)
            target.bind("<Enter>", self._schedule, add="+")
            target.bind("<Leave>", self._schedule_hide, add="+")
            target.bind("<ButtonPress>", self._hide, add="+")
            target.bind("<Unmap>", self._hide, add="+")
            if target is self._widget:
                target.bind("<Destroy>", self._hide, add="+")
                try:
                    top = target.winfo_toplevel()
                    top_id = str(top)
                    if not getattr(top, "_jpc_tip_focus_bound", False):
                        setattr(top, "_jpc_tip_focus_bound", True)
                        top.bind("<FocusOut>", lambda _e, t=top: ToolTip._on_toplevel_focus_out(t), add="+")
                except tk.TclError:
                    pass
        if recursive:
            for child in target.winfo_children():
                # Respect nested controls that define their own dedicated ToolTip
                if getattr(child, "_jpc_tooltip", None) is not None and child is not self._widget:
                    continue
                self.bind_target(child, recursive=True)

    @classmethod
    def _on_toplevel_focus_out(cls, top: tk.Misc) -> None:
        active = cls._active_tip
        if active is None:
            return
        try:
            if not top.winfo_exists() or top.focus_displayof() is None:
                active._hide()
        except tk.TclError:
            active._hide()

    def _pointer_inside_owner(self) -> bool:
        try:
            if not self._widget.winfo_exists() or not self._widget.winfo_viewable():
                return False
            px, py = self._widget.winfo_pointerxy()
            under = self._widget.winfo_containing(px, py)
        except tk.TclError:
            return False
        while under is not None:
            # Never treat the tooltip Toplevel itself (whose master is self._widget)
            # or any other Toplevel boundary as being inside the target widget.
            if under is self._tip_win or isinstance(under, tk.Toplevel):
                return False
            tip_owner = getattr(under, "_jpc_tooltip", None)
            if tip_owner is not None and tip_owner is not self:
                return False
            if under is self._widget:
                return True
            under = under.master  # type: ignore[assignment]
        return False

    def _schedule(self, _event: tk.Event) -> None:
        if ToolTip._active_tip is not None and ToolTip._active_tip is not self:
            ToolTip._active_tip._hide()
        self._cancel_hide()
        if self._tip_win is not None:
            return
        self._cancel()
        self._after_id = self._widget.after(self._DELAY_MS, self._on_delay_show)

    def _on_delay_show(self) -> None:
        self._after_id = None
        if self._pointer_inside_owner():
            self._show()

    def _schedule_hide(self, _event: tk.Event | None = None) -> None:
        self._cancel_hide()
        try:
            if self._widget.winfo_exists():
                self._hide_after_id = self._widget.after(15, self._check_leave)
        except tk.TclError:
            self._hide()

    def _check_leave(self) -> None:
        self._hide_after_id = None
        if not self._pointer_inside_owner():
            self._hide()

    def _schedule_watch(self) -> None:
        self._cancel_watch()
        try:
            if self._widget.winfo_exists() and self._tip_win is not None:
                self._watch_after_id = self._widget.after(self._WATCH_MS, self._watch_pointer)
        except tk.TclError:
            self._hide()

    def _watch_pointer(self) -> None:
        self._watch_after_id = None
        if self._tip_win is None:
            return
        if not self._pointer_inside_owner():
            self._hide()
            return
        self._schedule_watch()

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _cancel_hide(self) -> None:
        if self._hide_after_id is not None:
            try:
                self._widget.after_cancel(self._hide_after_id)
            except tk.TclError:
                pass
            self._hide_after_id = None

    def _cancel_watch(self) -> None:
        if self._watch_after_id is not None:
            try:
                self._widget.after_cancel(self._watch_after_id)
            except tk.TclError:
                pass
            self._watch_after_id = None

    def _show(self) -> None:
        self._after_id = None
        if not self._text:
            return
        if ToolTip._active_tip is not None and ToolTip._active_tip is not self:
            ToolTip._active_tip._hide()
        if self._tip_win is not None:
            return
        win = tk.Toplevel(self._widget)
        win.withdraw()
        win.wm_overrideredirect(True)
        lbl = tk.Label(
            win,
            text=self._text,
            background=PALETTE.get("tooltip_bg", "#262626"),
            foreground=PALETTE.get("tooltip_fg", "#f5f5f5"),
            relief="solid",
            borderwidth=1,
            padx=scale_px(9),
            pady=scale_px(5),
            font=ui_font(8),
            justify="left",
            wraplength=scale_px(360),
        )
        lbl.pack()
        win.update_idletasks()

        tw = max(int(win.winfo_reqwidth()), 1)
        th = max(int(win.winfo_reqheight()), 1)
        margin = scale_px(8)
        scr_left = min(0, int(self._widget.winfo_vrootx()))
        scr_top = min(0, int(self._widget.winfo_vrooty()))
        scr_w = max(int(self._widget.winfo_screenwidth()), int(self._widget.winfo_vrootwidth()))
        scr_h = max(int(self._widget.winfo_screenheight()), int(self._widget.winfo_vrootheight()))
        scr_right = scr_left + scr_w
        scr_bottom = scr_top + scr_h

        wx = int(self._widget.winfo_rootx())
        wy = int(self._widget.winfo_rooty())
        wh = int(self._widget.winfo_height())

        x = wx + scale_px(10)
        max_x = max(scr_left + margin, scr_right - tw - margin)
        x = max(scr_left + margin, min(x, max_x))

        y = wy + wh + scale_px(4)
        if y + th > scr_bottom - margin:
            above_y = wy - th - scale_px(4)
            if above_y >= scr_top + margin:
                y = above_y
            else:
                y = max(scr_top + margin, scr_bottom - th - margin)

        win.wm_geometry(f"+{x}+{y}")
        win.deiconify()
        win.bind("<Enter>", lambda _e: self._schedule_hide(), add="+")
        win.bind("<Leave>", self._schedule_hide, add="+")
        self._tip_win = win
        ToolTip._active_tip = self
        self._schedule_watch()

    def _hide(self, _event: tk.Event | None = None) -> None:
        self._cancel()
        self._cancel_hide()
        self._cancel_watch()
        if ToolTip._active_tip is self:
            ToolTip._active_tip = None
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except tk.TclError:
                pass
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


def _ico_has_bmp_entries(path: Path) -> bool:
    """Return True if an .ico file has classic Win32 BMP/DIB icon entries (required by Tk iconbitmap)."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if len(data) < 22:
        return False
    reserved, img_type, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or img_type != 1 or count < 1:
        return False
    if len(data) < 6 + count * 16:
        return False
    bmp_sizes: set[int] = set()
    for idx in range(count):
        w, _h, _cols, _res, _planes, _bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + idx * 16)
        if offset + min(size, 8) > len(data) or size < 40:
            return False
        if data[offset : offset + 8].startswith(b"\x89PNG\r\n\x1a\n"):
            # PNG-compressed ICO entries are rejected by Tk's Win32 iconbitmap loader
            continue
        bmp_sizes.add(w or 256)
    return 16 in bmp_sizes and bool(bmp_sizes & {32, 48, 64})


def load_windows_icon_path(cache_dir: Path | None = None) -> Path | None:
    """Return path to a Tk-compatible multi-resolution BMP/DIB .ico for Windows taskbar/window icons."""
    ui_dir = Path(__file__).parent
    bundled_ico = ui_dir / "camera-photo.ico"
    if bundled_ico.is_file() and _ico_has_bmp_entries(bundled_ico):
        return bundled_ico

    bundled_png = ui_dir / "camera-photo.png"
    if not bundled_png.is_file():
        return bundled_ico if bundled_ico.is_file() else None

    cdir = cache_dir or default_cache_dir()
    cached_ico = cdir / "camera-photo.ico"
    if cached_ico.is_file() and _ico_has_bmp_entries(cached_ico):
        return cached_ico

    try:
        from PIL import Image

        cdir.mkdir(parents=True, exist_ok=True)
        with Image.open(bundled_png) as img:
            img.convert("RGBA").save(
                cached_ico,
                format="ICO",
                bitmap_format="bmp",
                sizes=[(64, 64), (48, 48), (32, 32), (16, 16)],
            )
        if cached_ico.is_file() and _ico_has_bmp_entries(cached_ico):
            return cached_ico
    except Exception:
        pass
    return bundled_ico if bundled_ico.is_file() else None


def apply_windows_window_icon(win: tk.Misc, ico_path: Path | None) -> bool:
    """Explicitly apply ICON_BIG and ICON_SMALL via Win32 WM_SETICON so Windows taskbar shows our icon."""
    if sys.platform != "win32" or ico_path is None or not ico_path.is_file():
        return False
    try:
        import ctypes

        user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
        if user32 is None:
            return False

        win.update_idletasks()
        hwnd = int(win.winfo_id())
        if not hwnd:
            return False

        get_parent = getattr(user32, "GetParent", None)
        if get_parent is not None and hasattr(get_parent, "argtypes"):
            get_parent.argtypes = [ctypes.c_void_p]
            get_parent.restype = ctypes.c_void_p
        parent_hwnd = int(get_parent(ctypes.c_void_p(hwnd)) or 0) if get_parent is not None else 0
        target_hwnd = parent_hwnd or hwnd

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        SM_CXICON = 11
        SM_CYICON = 12
        SM_CXSMICON = 49
        SM_CYSMICON = 50

        load_image = user32.LoadImageW
        if hasattr(load_image, "argtypes"):
            load_image.argtypes = [
                ctypes.c_void_p,
                ctypes.c_wchar_p,
                ctypes.c_uint,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            load_image.restype = ctypes.c_void_p

        send_msg = user32.SendMessageW
        if hasattr(send_msg, "argtypes"):
            send_msg.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
            send_msg.restype = ctypes.c_size_t

        get_metrics = getattr(user32, "GetSystemMetrics", None)
        cx_big = int((get_metrics(SM_CXICON) if get_metrics else 0) or 32)
        cy_big = int((get_metrics(SM_CYICON) if get_metrics else 0) or 32)
        cx_sm = int((get_metrics(SM_CXSMICON) if get_metrics else 0) or 16)
        cy_sm = int((get_metrics(SM_CYSMICON) if get_metrics else 0) or 16)

        hicon_big = load_image(None, str(ico_path), IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
        hicon_small = load_image(None, str(ico_path), IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
        if not hicon_big and not hicon_small:
            return False

        prev_icons = getattr(win, "_jpc_win_hicons", None)
        kept: list[int] = []
        if hicon_big:
            send_msg(ctypes.c_void_p(target_hwnd), WM_SETICON, ICON_BIG, hicon_big)
            kept.append(int(hicon_big))
        if hicon_small:
            send_msg(ctypes.c_void_p(target_hwnd), WM_SETICON, ICON_SMALL, hicon_small)
            kept.append(int(hicon_small))
        setattr(win, "_jpc_win_hicons", kept)

        if prev_icons:
            destroy_icon = getattr(user32, "DestroyIcon", None)
            if destroy_icon is not None:
                if hasattr(destroy_icon, "argtypes"):
                    destroy_icon.argtypes = [ctypes.c_void_p]
                for old_h in prev_icons:
                    try:
                        destroy_icon(ctypes.c_void_p(old_h))
                    except Exception:
                        pass
        return True
    except Exception:
        return False


_SHORTCUT_KEYSYMS: dict[str, str] = {
    "c": "c",
    "C": "c",
    "cyrillic_es": "c",
    "v": "v",
    "V": "v",
    "cyrillic_em": "v",
    "x": "x",
    "X": "x",
    "cyrillic_che": "x",
    "a": "a",
    "A": "a",
    "cyrillic_ef": "a",
    "f": "f",
    "F": "f",
    "cyrillic_a": "f",
}

_SHORTCUT_CHARS: dict[str, str] = {
    "\x03": "c",
    "с": "c",
    "С": "c",
    "\x16": "v",
    "м": "v",
    "М": "v",
    "\x18": "x",
    "ч": "x",
    "Ч": "x",
    "\x01": "a",
    "a": "a",
    "A": "a",
    "ф": "a",
    "Ф": "a",
    "\x06": "f",
    "f": "f",
    "F": "f",
    "а": "f",
    "А": "f",
}

_WIN_VK_SHORTCUTS: dict[int, str] = {
    67: "c",  # VK_C
    86: "v",  # VK_V
    88: "x",  # VK_X
    65: "a",  # VK_A
    70: "f",  # VK_F
}

_LETTER_TO_CLIPBOARD_EVENT: dict[str, str] = {
    "c": "<<Copy>>",
    "v": "<<Paste>>",
    "x": "<<Cut>>",
    "a": "<<SelectAll>>",
}


def resolve_ctrl_shortcut_key(event: tk.Event) -> str | None:
    """Resolve a Ctrl/Cmd KeyPress event to its logical Latin letter across OSes and layouts."""
    state = int(getattr(event, "state", 0))
    # Ignore Alt / AltGr chords per Tk backend:
    # - Win32 Tk: 0x20000 is Alt/AltGr while 0x0008 is Mod1 (NumLock)
    # - macOS Aqua Tk: 0x0008 is Command while 0x0010 is Option
    # - Linux/X11 Tk: 0x0008 is Alt (Mod1) and 0x0080 is AltGr (Mod5)
    if sys.platform == "win32":
        alt_mask = 0x20000
    elif sys.platform == "darwin":
        alt_mask = 0x0010 | 0x20000
    else:
        alt_mask = 0x0008 | 0x0080 | 0x20000
    if state & alt_mask:
        return None
    keysym = str(getattr(event, "keysym", "") or "")
    if keysym:
        hit = _SHORTCUT_KEYSYMS.get(keysym) or _SHORTCUT_KEYSYMS.get(keysym.lower())
        if hit:
            return hit
    ch = str(getattr(event, "char", "") or "")
    if ch in _SHORTCUT_CHARS:
        return _SHORTCUT_CHARS[ch]
    if sys.platform == "win32":
        keycode = int(getattr(event, "keycode", 0) or 0)
        return _WIN_VK_SHORTCUTS.get(keycode)
    return None


def _resolve_clipboard_virtual_event(event: tk.Event) -> str | None:
    """Resolve Ctrl/Cmd key event to Copy/Paste/Cut/SelectAll across Latin & Cyrillic layouts."""
    letter = resolve_ctrl_shortcut_key(event)
    return _LETTER_TO_CLIPBOARD_EVENT.get(letter) if letter else None


def _widget_edit_flags(widget: tk.Widget) -> tuple[bool, bool]:
    """Return (is_disabled, is_readonly) for a Tk or ttk text widget."""
    try:
        if hasattr(widget, "instate"):
            return bool(widget.instate(["disabled"])), bool(widget.instate(["readonly"]))
        state = str(widget.cget("state"))
        return state == "disabled", state == "readonly"
    except tk.TclError:
        return False, False


def _on_text_clipboard_keypress(event: tk.Event) -> str | None:
    virtual_ev = _resolve_clipboard_virtual_event(event)
    if not virtual_ev:
        return None
    widget = event.widget
    disabled, readonly = _widget_edit_flags(widget)
    if disabled:
        return None
    # Readonly comboboxes (Sort / Select dropdowns) should let Ctrl+A / Ctrl+Shift+A bubble to MainWindow
    if readonly and isinstance(widget, ttk.Combobox) and virtual_ev == "<<SelectAll>>":
        return None
    if readonly and virtual_ev in ("<<Paste>>", "<<Cut>>"):
        return "break"
    try:
        widget.event_generate(virtual_ev)
    except tk.TclError:
        return None
    return "break"


_ACTIVE_CONTEXT_MENU: tk.Menu | None = None
_ACTIVE_MENU_WATCH_ID: str | None = None
_ACTIVE_MENU_WATCH_OWNER: tk.Misc | None = None


def _cancel_context_menu_watch() -> None:
    global _ACTIVE_MENU_WATCH_ID, _ACTIVE_MENU_WATCH_OWNER
    watch_id = _ACTIVE_MENU_WATCH_ID
    owner = _ACTIVE_MENU_WATCH_OWNER
    _ACTIVE_MENU_WATCH_ID = None
    _ACTIVE_MENU_WATCH_OWNER = None
    if watch_id and owner is not None:
        try:
            owner.after_cancel(watch_id)
        except tk.TclError:
            pass


def dismiss_active_context_menu() -> None:
    """Close any currently posted Tk context menu and release its grab cleanly."""
    global _ACTIVE_CONTEXT_MENU
    _cancel_context_menu_watch()
    menu = _ACTIVE_CONTEXT_MENU
    _ACTIVE_CONTEXT_MENU = None
    if menu is None:
        return
    try:
        if menu.winfo_exists():
            menu.unpost()
            menu.grab_release()
    except tk.TclError:
        pass


def popup_context_menu(menu: tk.Menu, parent: tk.Misc, x_root: int, y_root: int) -> None:
    """Display a Tk context menu that cleanly dismisses on click-outside, Escape, and focus loss on all OSes."""
    global _ACTIVE_CONTEXT_MENU, _ACTIVE_MENU_WATCH_ID, _ACTIVE_MENU_WATCH_OWNER
    if _ACTIVE_CONTEXT_MENU is not None and _ACTIVE_CONTEXT_MENU is not menu:
        dismiss_active_context_menu()
    else:
        _cancel_context_menu_watch()
    _ACTIVE_CONTEXT_MENU = menu

    # Windows (TrackPopupMenu) and macOS (Aqua NSMenu) run synchronous native menus that
    # block until selection, click-outside, Escape, or app focus loss.
    if sys.platform in ("win32", "darwin"):
        if sys.platform == "win32":
            # Ensure owning window is active before TrackPopupMenu so click-outside dismisses reliably (Win32 KB135788)
            try:
                top_win = parent.winfo_toplevel()
                if top_win.focus_displayof() is None:
                    top_win.focus_set()
            except tk.TclError:
                pass
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            if _ACTIVE_CONTEXT_MENU is menu:
                _ACTIVE_CONTEXT_MENU = None
            try:
                if menu.winfo_exists():
                    menu.grab_release()
            except tk.TclError:
                pass
        return

    # Linux (X11 / XWayland): tk_popup is non-blocking and Tk's Menu class has no <FocusOut> binding.
    # Keep Tk's grab active while posted so click-outside works, and bind FocusOut / Escape / Unmap /
    # window Configure + a lightweight focus watchdog while open so switching apps never leaves it stuck.
    if not getattr(menu, "_jpc_dismiss_bound", False):
        setattr(menu, "_jpc_dismiss_bound", True)

        def _dismiss(_event: tk.Event | None = None, m: tk.Menu = menu) -> None:
            if _ACTIVE_CONTEXT_MENU is m:
                dismiss_active_context_menu()
            else:
                try:
                    if m.winfo_exists():
                        m.unpost()
                        m.grab_release()
                except tk.TclError:
                    pass

        def _check_focus_and_dismiss(m: tk.Menu) -> None:
            try:
                if not m.winfo_exists() or not m.winfo_ismapped():
                    _dismiss(m=m)
                    return
                if m.focus_displayof() is not m:
                    _dismiss(m=m)
            except tk.TclError:
                _dismiss(m=m)

        def _on_focus_out(_event: tk.Event | None = None, m: tk.Menu = menu) -> None:
            try:
                m.after(10, lambda: _check_focus_and_dismiss(m))
            except tk.TclError:
                _dismiss(m=m)

        menu.bind("<FocusOut>", _on_focus_out, add="+")
        menu.bind("<Escape>", _dismiss, add="+")
        menu.bind("<Unmap>", _dismiss, add="+")

    top: tk.Misc | None = None
    try:
        top = parent.winfo_toplevel()
        if not getattr(top, "_jpc_menu_focus_bound", False):
            setattr(top, "_jpc_menu_focus_bound", True)

            def _on_top_focus_out(_event: tk.Event, t: tk.Misc = top) -> None:
                def _check() -> None:
                    active = _ACTIVE_CONTEXT_MENU
                    if active is None:
                        return
                    try:
                        if not active.winfo_exists():
                            dismiss_active_context_menu()
                            return
                        if t.focus_displayof() is None:
                            dismiss_active_context_menu()
                    except tk.TclError:
                        dismiss_active_context_menu()

                try:
                    t.after(15, _check)
                except tk.TclError:
                    dismiss_active_context_menu()

            def _on_top_geometry_or_unmap(_event: tk.Event) -> None:
                if _ACTIVE_CONTEXT_MENU is not None:
                    dismiss_active_context_menu()

            top.bind("<FocusOut>", _on_top_focus_out, add="+")
            top.bind("<Configure>", _on_top_geometry_or_unmap, add="+")
            top.bind("<Unmap>", _on_top_geometry_or_unmap, add="+")
    except tk.TclError:
        top = None

    menu.tk_popup(x_root, y_root)
    try:
        menu.focus_set()
    except tk.TclError:
        pass

    # Lightweight watchdog while menu is open catches Wayland/XWayland/WM focus loss even if FocusOut is dropped
    def _watch_menu() -> None:
        global _ACTIVE_MENU_WATCH_ID, _ACTIVE_MENU_WATCH_OWNER
        _ACTIVE_MENU_WATCH_ID = None
        _ACTIVE_MENU_WATCH_OWNER = None
        if _ACTIVE_CONTEXT_MENU is not menu:
            return
        try:
            if not menu.winfo_exists() or not menu.winfo_ismapped():
                dismiss_active_context_menu()
                return
            if menu.focus_displayof() is None:
                dismiss_active_context_menu()
                return
            if top is not None and (not top.winfo_exists() or not top.winfo_ismapped()):
                dismiss_active_context_menu()
                return
            _ACTIVE_MENU_WATCH_OWNER = menu
            _ACTIVE_MENU_WATCH_ID = menu.after(120, _watch_menu)
        except tk.TclError:
            dismiss_active_context_menu()

    try:
        _ACTIVE_MENU_WATCH_OWNER = menu
        _ACTIVE_MENU_WATCH_ID = menu.after(120, _watch_menu)
    except tk.TclError:
        pass


def _show_text_context_menu(event: tk.Event) -> str | None:
    widget = event.widget
    disabled, readonly = _widget_edit_flags(widget)
    if disabled:
        return None
    try:
        widget.focus_set()
    except tk.TclError:
        pass

    has_sel = False
    try:
        if isinstance(widget, tk.Text):
            has_sel = bool(widget.tag_ranges("sel"))
        elif hasattr(widget, "selection_present"):
            has_sel = bool(widget.selection_present())
    except tk.TclError:
        has_sel = False

    has_clip = False
    try:
        has_clip = bool(widget.clipboard_get())
    except tk.TclError:
        has_clip = False

    has_text = True
    try:
        if isinstance(widget, tk.Text):
            has_text = bool(widget.get("1.0", "end-1c"))
        elif hasattr(widget, "get"):
            has_text = bool(widget.get())
    except tk.TclError:
        pass

    top = widget.winfo_toplevel()
    lang = getattr(top, "_session_lang", None)
    loc = lang if isinstance(lang, str) and lang else get_locale()

    root_win = top._root() if hasattr(top, "_root") else top
    menu: tk.Menu | None = getattr(root_win, "_jpc_text_menu", None)
    if menu is None or not menu.winfo_exists():
        menu = tk.Menu(root_win, tearoff=0)
        setattr(root_win, "_jpc_text_menu", menu)

    menu.delete(0, "end")
    menu.configure(
        background=PALETTE["surface"],
        foreground=PALETTE["text"],
        activebackground=PALETTE["accent"],
        activeforeground="#ffffff",
        disabledforeground=PALETTE["muted"],
    )

    def _emit(ev_name: str) -> None:
        try:
            widget.event_generate(ev_name)
        except tk.TclError:
            pass

    menu.add_command(
        label=tr_for(loc, "common.cut"),
        state="normal" if (not readonly and has_sel) else "disabled",
        command=lambda: _emit("<<Cut>>"),
    )
    menu.add_command(
        label=tr_for(loc, "common.copy"),
        state="normal" if has_sel else "disabled",
        command=lambda: _emit("<<Copy>>"),
    )
    menu.add_command(
        label=tr_for(loc, "common.paste"),
        state="normal" if (not readonly and has_clip) else "disabled",
        command=lambda: _emit("<<Paste>>"),
    )
    menu.add_separator()
    menu.add_command(
        label=tr_for(loc, "common.select_all"),
        state="normal" if has_text else "disabled",
        command=lambda: _emit("<<SelectAll>>"),
    )
    popup_context_menu(menu, widget, event.x_root, event.y_root)
    return "break"


def install_text_clipboard_support(widget: tk.Misc) -> None:
    """Install layout-independent Ctrl/Cmd clipboard shortcuts and context menu on all text inputs."""
    root_win = widget.winfo_toplevel()
    if hasattr(root_win, "_root"):
        root_win = root_win._root()
    if getattr(root_win, "_jpc_clipboard_installed", False):
        return
    setattr(root_win, "_jpc_clipboard_installed", True)

    for cls_name in ("TEntry", "Entry", "TCombobox", "Text"):
        root_win.bind_class(cls_name, "<Control-KeyPress>", _on_text_clipboard_keypress, add="+")
        if sys.platform == "darwin":
            root_win.bind_class(cls_name, "<Command-KeyPress>", _on_text_clipboard_keypress, add="+")
            root_win.bind_class(cls_name, "<Button-2>", _show_text_context_menu, add="+")
            root_win.bind_class(cls_name, "<Control-Button-1>", _show_text_context_menu, add="+")
        root_win.bind_class(cls_name, "<Button-3>", _show_text_context_menu, add="+")


_GEOM_RE = re.compile(r"^(\d+)x(\d+)\+?(-?\d+)\+?(-?\d+)$")


def parse_geometry_string(geom: str) -> tuple[int, int, int, int] | None:
    """Parse Tk geometry 'WxH+X+Y' (supporting negative coordinates) into (w, h, x, y)."""
    m = _GEOM_RE.match(geom.strip())
    if not m:
        return None
    w, h, x, y = (int(m.group(i)) for i in range(1, 5))
    if w <= 1 or h <= 1:
        return None
    if x < -10000 or y < -10000 or x > 20000 or y > 20000:
        return None
    return w, h, x, y


def is_window_maximized(win: tk.Toplevel | tk.Tk) -> bool:
    """Return True when a window is maximized across Windows, macOS, and X11."""
    try:
        if win.state() == "zoomed":
            return True
    except tk.TclError:
        return False
    try:
        return bool(int(win.attributes("-zoomed")))
    except (tk.TclError, TypeError, ValueError):
        return False


def apply_window_maximized(win: tk.Toplevel | tk.Tk) -> None:
    """Maximize a Tk window safely across Windows, macOS, and X11."""
    try:
        if sys.platform in ("win32", "darwin"):
            win.state("zoomed")
            return
        win.attributes("-zoomed", True)
    except tk.TclError:
        try:
            win.state("zoomed")
        except tk.TclError:
            pass


def _resolve_saved_geometry_str(
    win: tk.Toplevel | tk.Tk,
    *,
    width: int,
    height: int,
    x: int | None,
    y: int | None,
    min_width: int,
    min_height: int,
    default_width: int | None = None,
    default_height: int | None = None,
) -> str:
    """Compute a clamped, HiDPI-aware Tk geometry string from saved bounds."""
    w = max(min_width, int(width))
    h = max(min_height, int(height))
    try:
        vw = max(int(win.winfo_screenwidth()), int(win.winfo_vrootwidth()))
        vh = max(int(win.winfo_screenheight()), int(win.winfo_vrootheight()))
        if (
            x is None
            and y is None
            and default_width is not None
            and default_height is not None
            and (int(width), int(height)) == (default_width, default_height)
            and _UI_SCALE > 1.0
        ):
            w = max(min_width, scale_px(default_width))
            h = max(min_height, scale_px(default_height))
        if x is not None and y is not None:
            min_x = -vw + scale_px(80)
            max_x = max(0, vw - scale_px(80))
            min_y = -scale_px(20)
            max_y = max(0, vh - scale_px(60))
            if min_x <= x <= max_x and min_y <= y <= max_y:
                return f"{w}x{h}+{x}+{y}"
        elif vw > min_width and vh > min_height and (w >= vw - scale_px(8) or h >= vh - scale_px(70)):
            # Clamp oversized/scaled default or legacy dimensions so bottom bars stay above taskbar.
            w = min(w, max(min_width, vw - scale_px(40)))
            h = min(h, max(min_height, vh - scale_px(90)))
    except tk.TclError:
        pass
    return f"{w}x{h}"


def apply_saved_window_geometry(
    win: tk.Toplevel | tk.Tk,
    *,
    width: int,
    height: int,
    x: int | None,
    y: int | None,
    min_width: int,
    min_height: int,
    default_width: int | None = None,
    default_height: int | None = None,
) -> None:
    """Restore saved window size and (when on-screen) position."""
    win.geometry(
        _resolve_saved_geometry_str(
            win,
            width=width,
            height=height,
            x=x,
            y=y,
            min_width=min_width,
            min_height=min_height,
            default_width=default_width,
            default_height=default_height,
        )
    )


def pick_directory(
    parent: tk.Toplevel | tk.Tk,
    *,
    config: AppConfig,
    title: str,
    initialdir: str,
) -> str:
    """Open a directory chooser dialog and persist its user-adjusted size and position."""
    if sys.platform in ("win32", "darwin"):
        return str(filedialog.askdirectory(parent=parent, title=title, initialdir=initialdir) or "")

    p_str = str(parent)
    dlg_path = ".__tk_choosedir" if p_str == "." else f"{p_str}.__tk_choosedir"
    min_w = scale_px(360)
    min_h = scale_px(240)
    target_geom = _resolve_saved_geometry_str(
        parent,
        width=config.dir_picker_width,
        height=config.dir_picker_height,
        x=config.dir_picker_x,
        y=config.dir_picker_y,
        min_width=min_w,
        min_height=min_h,
        default_width=720,
        default_height=480,
    )

    root_win = parent._root() if hasattr(parent, "_root") else parent
    session: dict[str, object] = {
        "dlg_path": dlg_path,
        "parent": parent,
        "target_geom": target_geom,
        "min_w": min_w,
        "min_h": min_h,
        "armed": False,
        "apply_after_id": None,
        "arm_after_id": None,
        "latest": None,
    }

    if not getattr(root_win, "_jpc_dir_picker_bound", False):
        setattr(root_win, "_jpc_dir_picker_bound", True)

        def _on_map(event: tk.Event) -> None:
            active = getattr(root_win, "_jpc_dir_picker_session", None)
            if not active or str(event.widget) != active["dlg_path"]:
                return
            par = active["parent"]
            if active["apply_after_id"] is not None:
                try:
                    par.after_cancel(active["apply_after_id"])
                except tk.TclError:
                    pass

            def _apply() -> None:
                active["apply_after_id"] = None
                if getattr(root_win, "_jpc_dir_picker_session", None) is not active:
                    return
                try:
                    if not par.winfo_exists() or not par.tk.call("winfo", "exists", active["dlg_path"]):
                        return
                    par.tk.call("wm", "minsize", active["dlg_path"], active["min_w"], active["min_h"])
                    par.tk.call("wm", "geometry", active["dlg_path"], active["target_geom"])
                except tk.TclError:
                    return

                def _arm() -> None:
                    active["arm_after_id"] = None
                    if getattr(root_win, "_jpc_dir_picker_session", None) is active:
                        active["armed"] = True

                active["arm_after_id"] = par.after(80, _arm)

            active["apply_after_id"] = par.after(20, _apply)

        def _on_configure(event: tk.Event) -> None:
            active = getattr(root_win, "_jpc_dir_picker_session", None)
            if not active or not active["armed"] or str(event.widget) != active["dlg_path"]:
                return
            par = active["parent"]
            try:
                raw_geom = str(par.tk.call("wm", "geometry", active["dlg_path"]))
            except tk.TclError:
                return
            parsed = parse_geometry_string(raw_geom)
            if parsed is not None:
                active["latest"] = parsed

        root_win.bind_class("TkChooseDir", "<Map>", _on_map, add="+")
        root_win.bind_class("TkChooseDir", "<Configure>", _on_configure, add="+")

    setattr(root_win, "_jpc_dir_picker_session", session)
    try:
        picked = filedialog.askdirectory(parent=parent, title=title, initialdir=initialdir)
        return str(picked or "")
    finally:
        for key in ("apply_after_id", "arm_after_id"):
            after_id = session.get(key)
            if after_id is not None:
                try:
                    parent.after_cancel(str(after_id))
                except tk.TclError:
                    pass
                session[key] = None

        final_geom = session.get("latest")
        if final_geom is None and session.get("armed"):
            try:
                if parent.winfo_exists() and parent.tk.call("winfo", "exists", dlg_path):
                    final_geom = parse_geometry_string(str(parent.tk.call("wm", "geometry", dlg_path)))
            except tk.TclError:
                final_geom = None
        setattr(root_win, "_jpc_dir_picker_session", None)

        if isinstance(final_geom, tuple):
            w, h, x, y = final_geom
            if (w, h, x, y) != (
                config.dir_picker_width,
                config.dir_picker_height,
                config.dir_picker_x,
                config.dir_picker_y,
            ):
                config.dir_picker_width = w
                config.dir_picker_height = h
                config.dir_picker_x = x
                config.dir_picker_y = y
                config.save()


class WindowGeometryTracker:
    """Tracks user resize/move events on a window and persists geometry immediately and on close."""

    def __init__(
        self,
        win: tk.Toplevel | tk.Tk,
        *,
        read_saved: Callable[[], tuple[int, int, int | None, int | None]],
        write_saved: Callable[[int, int, int, int], None],
        read_maximized: Callable[[], bool] | None = None,
        write_maximized: Callable[[bool], None] | None = None,
        debounce_ms: int = 250,
    ) -> None:
        self._win = win
        self._read_saved = read_saved
        self._write_saved = write_saved
        self._read_maximized = read_maximized
        self._write_maximized = write_maximized
        self._debounce_ms = debounce_ms
        self._after_id: str | None = None
        self._ready = False
        self._win.bind("<Configure>", self._on_configure, add="+")
        self._arm_after_id: str | None = self._win.after(150, self._arm)

    def _arm(self) -> None:
        self._arm_after_id = None
        try:
            if self._win.winfo_exists():
                self._ready = True
        except tk.TclError:
            pass

    def dispose(self) -> None:
        """Cancel pending geometry debounce and arm timers."""
        for attr in ("_arm_after_id", "_after_id"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self._win.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _on_configure(self, event: tk.Event) -> None:
        if not self._ready or event.widget is not self._win:
            return
        if self._after_id is not None:
            try:
                self._win.after_cancel(self._after_id)
            except tk.TclError:
                pass
        try:
            self._after_id = self._win.after(self._debounce_ms, self.save_now)
        except tk.TclError:
            self._after_id = None

    def save_now(self) -> bool:
        """Persist current window geometry or maximized state if changed. Returns True if written."""
        if self._after_id is not None:
            try:
                self._win.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            if not self._win.winfo_exists():
                return False
            st = self._win.state()
            if st in ("iconic", "withdrawn"):
                return False
            maximized = is_window_maximized(self._win)
        except tk.TclError:
            return False

        if maximized:
            if self._write_maximized is not None and (
                self._read_maximized is None or not self._read_maximized()
            ):
                self._write_maximized(True)
                return True
            return False

        if st != "normal":
            return False
        try:
            parsed = parse_geometry_string(self._win.geometry())
        except tk.TclError:
            return False
        if parsed is None:
            return False
        w, h, x, y = parsed
        geom_changed = self._read_saved() != (w, h, x, y)
        was_max = bool(self._read_maximized()) if self._read_maximized is not None else False
        if not geom_changed and not was_max:
            return False
        if self._write_maximized is not None and was_max:
            self._write_maximized(False)
        if geom_changed:
            self._write_saved(w, h, x, y)
        return True
