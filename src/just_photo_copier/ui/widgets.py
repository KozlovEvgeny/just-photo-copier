"""Custom Pillow-rendered icons and modern Tkinter widgets for Just Photo Copier."""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Sequence

from PIL import Image, ImageDraw

from .theme import PALETTE, ToolTip, _interp_token, mono_font, pil_image_to_tk, scale_px, ui_font

_SS = 4  # Supersampling factor for crisp anti-aliased icons and controls.

# Cache of generated PhotoImage objects keyed by Tk interpreter token so sequential roots never collide.
_IMG_CACHE: dict[tuple[object, ...], tk.PhotoImage] = {}


def clear_widget_image_cache() -> None:
    """Drop cached images (e.g., on full teardown)."""
    _IMG_CACHE.clear()


def _cache_get(key: tuple[object, ...]) -> tk.PhotoImage | None:
    photo = _IMG_CACHE.get(key)
    if photo is None:
        return None
    try:
        photo.width()
        return photo
    except (tk.TclError, AttributeError, RuntimeError):
        _IMG_CACHE.pop(key, None)
        return None


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (128, 128, 128, alpha)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)


def _finalize(img: Image.Image, target_w: int, target_h: int) -> tk.PhotoImage:
    resized = img.resize((max(1, target_w), max(1, target_h)), Image.Resampling.LANCZOS)
    return pil_image_to_tk(resized)


# --------------------------------------------------------------------------- Icons


def _render_icon_rgba(
    name: str,
    color: str,
    s: int,
    base_rgba: tuple[int, int, int, int],
) -> Image.Image:
    """Draw a supersampled vector-style icon into an RGBA Pillow image."""
    img = Image.new("RGBA", (s, s), base_rgba)
    d = ImageDraw.Draw(img)
    c = _hex_to_rgba(color, 255)
    lw = max(_SS, int(round(s * 0.095)))

    if name == "search":
        r = int(s * 0.27)
        cx, cy = int(s * 0.43), int(s * 0.43)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=c, width=lw)
        x0 = cx + int(r * 0.72)
        y0 = cy + int(r * 0.72)
        x1 = int(s * 0.84)
        y1 = int(s * 0.84)
        d.line((x0, y0, x1, y1), fill=c, width=lw)
        d.ellipse((x1 - lw // 2, y1 - lw // 2, x1 + lw // 2, y1 + lw // 2), fill=c)

    elif name == "close" or name == "clear":
        pad = int(s * 0.26)
        d.line((pad, pad, s - pad, s - pad), fill=c, width=lw)
        d.line((s - pad, pad, pad, s - pad), fill=c, width=lw)

    elif name == "filter":
        p = int(s * 0.16)
        y_top = int(s * 0.24)
        y_mid = int(s * 0.50)
        y_bot = int(s * 0.76)
        for y, inset in ((y_top, 0), (y_mid, int(s * 0.13)), (y_bot, int(s * 0.26))):
            d.rounded_rectangle(
                (p + inset, y - lw // 2, s - p - inset, y + lw // 2 + 1),
                radius=max(1, lw // 2),
                fill=c,
            )

    elif name == "folder":
        pad_x = int(s * 0.12)
        y_top = int(s * 0.22)
        y_bot = int(s * 0.80)
        tab_w = int(s * 0.36)
        tab_h = int(s * 0.14)
        d.rounded_rectangle(
            (pad_x, y_top, pad_x + tab_w, y_top + tab_h + _SS * 2),
            radius=max(2, int(s * 0.07)),
            outline=c,
            width=lw,
        )
        d.rounded_rectangle(
            (pad_x, y_top + tab_h, s - pad_x, y_bot),
            radius=max(2, int(s * 0.09)),
            fill=base_rgba,
            outline=c,
            width=lw,
        )

    elif name == "folder_plus":
        pad_x = int(s * 0.10)
        y_top = int(s * 0.22)
        y_bot = int(s * 0.80)
        tab_w = int(s * 0.34)
        tab_h = int(s * 0.13)
        d.rounded_rectangle(
            (pad_x, y_top, pad_x + tab_w, y_top + tab_h + _SS * 2),
            radius=max(2, int(s * 0.06)),
            outline=c,
            width=lw,
        )
        d.rounded_rectangle(
            (pad_x, y_top + tab_h, s - pad_x, y_bot),
            radius=max(2, int(s * 0.08)),
            fill=base_rgba,
            outline=c,
            width=lw,
        )
        cx, cy = s // 2, int((y_top + tab_h + y_bot) / 2)
        arm = int(s * 0.13)
        d.line((cx - arm, cy, cx + arm, cy), fill=c, width=lw)
        d.line((cx, cy - arm, cx, cy + arm), fill=c, width=lw)

    elif name == "open":
        p = int(s * 0.18)
        d.rounded_rectangle(
            (p, int(s * 0.28), int(s * 0.72), s - p),
            radius=max(2, int(s * 0.08)),
            outline=c,
            width=lw,
        )
        # Clear top-right corner for arrow
        d.rectangle((int(s * 0.46), int(s * 0.14), s - int(s * 0.10), int(s * 0.54)), fill=base_rgba)
        ax1, ay1 = int(s * 0.82), int(s * 0.18)
        d.line((int(s * 0.48), int(s * 0.52), ax1, ay1), fill=c, width=lw)
        d.line((int(s * 0.56), ay1, ax1, ay1), fill=c, width=lw)
        d.line((ax1, ay1, ax1, int(s * 0.44)), fill=c, width=lw)

    elif name == "copy":
        d.rounded_rectangle(
            (int(s * 0.32), int(s * 0.16), int(s * 0.82), int(s * 0.70)),
            radius=max(2, int(s * 0.07)),
            outline=c,
            width=lw,
        )
        d.rounded_rectangle(
            (int(s * 0.18), int(s * 0.32), int(s * 0.68), int(s * 0.86)),
            radius=max(2, int(s * 0.07)),
            fill=base_rgba,
            outline=c,
            width=lw,
        )

    elif name == "refresh":
        pad = int(s * 0.20)
        d.arc((pad, pad, s - pad, s - pad), start=35, end=325, fill=c, width=lw)
        # Arrow head near top-right (325 deg)
        tx, ty = int(s * 0.75), int(s * 0.33)
        d.polygon(
            [
                (tx + int(s * 0.04), ty + int(s * 0.12)),
                (tx + int(s * 0.10), ty - int(s * 0.12)),
                (tx - int(s * 0.16), ty - int(s * 0.02)),
            ],
            fill=c,
        )

    elif name == "settings":
        cx = cy = s // 2
        r_out = int(s * 0.29)
        r_in = int(s * 0.12)

        for i in range(8):
            ang = math.radians(i * 45)
            x1 = cx + math.cos(ang) * int(s * 0.40)
            y1 = cy + math.sin(ang) * int(s * 0.40)
            x0 = cx + math.cos(ang) * int(s * 0.22)
            y0 = cy + math.sin(ang) * int(s * 0.22)
            d.line((x0, y0, x1, y1), fill=c, width=int(s * 0.16))
        d.ellipse((cx - r_out, cy - r_out, cx + r_out, cy + r_out), fill=c)
        d.ellipse((cx - r_in, cy - r_in, cx + r_in, cy + r_in), fill=base_rgba)

    elif name == "help":
        pad = int(s * 0.14)
        d.ellipse((pad, pad, s - pad, s - pad), outline=c, width=lw)
        # Simple question mark
        qx0, qy0 = int(s * 0.37), int(s * 0.28)
        qx1, qy1 = int(s * 0.63), int(s * 0.50)
        d.arc((qx0, qy0, qx1, qy1), start=185, end=45, fill=c, width=lw)
        d.line((s // 2, int(s * 0.48), s // 2, int(s * 0.60)), fill=c, width=lw)
        dot_r = max(1, int(s * 0.055))
        d.ellipse((s // 2 - dot_r, int(s * 0.69) - dot_r, s // 2 + dot_r, int(s * 0.69) + dot_r), fill=c)

    elif name == "sun":
        cx = cy = s // 2
        r = int(s * 0.19)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c)

        for i in range(8):
            ang = math.radians(i * 45)
            x0 = cx + math.cos(ang) * int(s * 0.29)
            y0 = cy + math.sin(ang) * int(s * 0.29)
            x1 = cx + math.cos(ang) * int(s * 0.42)
            y1 = cy + math.sin(ang) * int(s * 0.42)
            d.line((x0, y0, x1, y1), fill=c, width=lw)

    elif name == "moon":
        cx = cy = s // 2
        r = int(s * 0.34)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c)
        cut_r = int(s * 0.28)
        ox, oy = int(s * 0.16), -int(s * 0.10)
        d.ellipse((cx + ox - cut_r, cy + oy - cut_r, cx + ox + cut_r, cy + oy + cut_r), fill=base_rgba)

    elif name == "contrast":
        pad = int(s * 0.16)
        d.ellipse((pad, pad, s - pad, s - pad), outline=c, width=lw)
        d.pieslice((pad, pad, s - pad, s - pad), start=90, end=270, fill=c)

    elif name == "check":
        d.line(
            [
                (int(s * 0.20), int(s * 0.52)),
                (int(s * 0.42), int(s * 0.74)),
                (int(s * 0.80), int(s * 0.28)),
            ],
            fill=c,
            width=max(_SS, int(round(s * 0.13))),
            joint="curve",
        )

    elif name == "chevron_down":
        d.line(
            [
                (int(s * 0.24), int(s * 0.38)),
                (int(s * 0.50), int(s * 0.64)),
                (int(s * 0.76), int(s * 0.38)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "chevron_up":
        d.line(
            [
                (int(s * 0.24), int(s * 0.62)),
                (int(s * 0.50), int(s * 0.36)),
                (int(s * 0.76), int(s * 0.62)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "palette":
        pad = int(s * 0.15)
        d.ellipse((pad, pad, s - pad, s - pad), outline=c, width=lw)
        for dx, dy in ((-0.15, -0.10), (0.04, -0.18), (0.17, -0.02), (0.06, 0.16)):
            cx = int(s * (0.5 + dx))
            cy = int(s * (0.5 + dy))
            rr = max(1, int(s * 0.065))
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=c)

    elif name == "rules":
        for idx, frac in enumerate((0.28, 0.50, 0.72)):
            y = int(s * frac)
            d.line((int(s * 0.18), y, int(s * 0.82), y), fill=c, width=lw)
            kx = int(s * (0.38 if idx != 1 else 0.64))
            kr = int(s * 0.09)
            d.ellipse((kx - kr, y - kr, kx + kr, y + kr), fill=base_rgba, outline=c, width=lw)

    elif name == "database":
        p = int(s * 0.20)
        d.ellipse((p, int(s * 0.18), s - p, int(s * 0.38)), outline=c, width=lw)
        d.line((p, int(s * 0.28), p, int(s * 0.72)), fill=c, width=lw)
        d.line((s - p, int(s * 0.28), s - p, int(s * 0.72)), fill=c, width=lw)
        d.arc((p, int(s * 0.42), s - p, int(s * 0.62)), start=0, end=180, fill=c, width=lw)
        d.arc((p, int(s * 0.62), s - p, int(s * 0.82)), start=0, end=180, fill=c, width=lw)

    elif name == "template":
        p = int(s * 0.16)
        d.rounded_rectangle((p, p, s - p, s - p), radius=max(2, int(s * 0.10)), outline=c, width=lw)
        d.line((int(s * 0.30), int(s * 0.36), int(s * 0.70), int(s * 0.36)), fill=c, width=lw)
        d.line((int(s * 0.30), int(s * 0.52), int(s * 0.62), int(s * 0.52)), fill=c, width=lw)
        d.line((int(s * 0.30), int(s * 0.68), int(s * 0.54), int(s * 0.68)), fill=c, width=lw)

    elif name == "info":
        pad = int(s * 0.14)
        d.ellipse((pad, pad, s - pad, s - pad), outline=c, width=lw)
        dot_r = max(1, int(s * 0.055))
        d.ellipse((s // 2 - dot_r, int(s * 0.32) - dot_r, s // 2 + dot_r, int(s * 0.32) + dot_r), fill=c)
        d.line((s // 2, int(s * 0.45), s // 2, int(s * 0.70)), fill=c, width=lw)

    elif name == "drive":
        p = int(s * 0.14)
        d.rounded_rectangle(
            (p, int(s * 0.28), s - p, int(s * 0.76)),
            radius=max(2, int(s * 0.10)),
            outline=c,
            width=lw,
        )
        d.line((p, int(s * 0.56), s - p, int(s * 0.56)), fill=c, width=lw)
        rr = max(1, int(s * 0.045))
        d.ellipse((int(s * 0.70) - rr, int(s * 0.66) - rr, int(s * 0.70) + rr, int(s * 0.66) + rr), fill=c)

    elif name == "camera":
        p = int(s * 0.12)
        d.rounded_rectangle(
            (p, int(s * 0.30), s - p, int(s * 0.80)),
            radius=max(2, int(s * 0.10)),
            outline=c,
            width=lw,
        )
        d.rounded_rectangle(
            (int(s * 0.33), int(s * 0.19), int(s * 0.67), int(s * 0.34)),
            radius=max(2, int(s * 0.05)),
            fill=base_rgba,
            outline=c,
            width=lw,
        )
        r = int(s * 0.14)
        cx, cy = s // 2, int(s * 0.55)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=c, width=lw)

    elif name == "alert":
        d.polygon(
            [(s // 2, int(s * 0.14)), (int(s * 0.88), int(s * 0.82)), (int(s * 0.12), int(s * 0.82))],
            outline=c,
            width=lw,
        )
        d.line((s // 2, int(s * 0.38), s // 2, int(s * 0.60)), fill=c, width=lw)
        rr = max(1, int(s * 0.045))
        d.ellipse((s // 2 - rr, int(s * 0.71) - rr, s // 2 + rr, int(s * 0.71) + rr), fill=c)

    elif name == "import":
        cx = s // 2
        d.line((cx, int(s * 0.16), cx, int(s * 0.64)), fill=c, width=lw)
        d.line(
            [(int(s * 0.30), int(s * 0.45)), (cx, int(s * 0.66)), (int(s * 0.70), int(s * 0.45))],
            fill=c,
            width=lw,
            joint="curve",
        )
        d.line(
            [
                (int(s * 0.18), int(s * 0.66)),
                (int(s * 0.18), int(s * 0.82)),
                (int(s * 0.82), int(s * 0.82)),
                (int(s * 0.82), int(s * 0.66)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "checkbox_empty":
        p = int(s * 0.16)
        d.rounded_rectangle(
            (p, p, s - p, s - p),
            radius=max(2, int(s * 0.14)),
            outline=c,
            width=lw,
        )

    elif name == "checkbox_checked":
        p = int(s * 0.16)
        d.rounded_rectangle(
            (p, p, s - p, s - p),
            radius=max(2, int(s * 0.14)),
            outline=c,
            width=lw,
        )
        d.line(
            [
                (int(s * 0.30), int(s * 0.52)),
                (int(s * 0.45), int(s * 0.67)),
                (int(s * 0.72), int(s * 0.35)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "checkbox_crossed":
        p = int(s * 0.16)
        d.rounded_rectangle(
            (p, p, s - p, s - p),
            radius=max(2, int(s * 0.14)),
            outline=c,
            width=lw,
        )
        # Diagonal strikethrough across the checkbox (with subtle halo cutout for sharpness)
        halo_w = lw + max(2, _SS * 2)
        d.line((int(s * 0.12), int(s * 0.88), int(s * 0.88), int(s * 0.12)), fill=base_rgba, width=halo_w)
        d.line((int(s * 0.12), int(s * 0.88), int(s * 0.88), int(s * 0.12)), fill=c, width=lw)

    elif name == "media_photo":
        d.rounded_rectangle(
            (int(s * 0.12), int(s * 0.18), int(s * 0.88), int(s * 0.82)),
            radius=max(2, int(s * 0.11)),
            outline=c,
            width=lw,
        )
        sun_r = max(2, int(s * 0.065))
        sx, sy = int(s * 0.32), int(s * 0.37)
        d.ellipse((sx - sun_r, sy - sun_r, sx + sun_r, sy + sun_r), fill=c)
        d.line(
            [
                (int(s * 0.17), int(s * 0.74)),
                (int(s * 0.42), int(s * 0.48)),
                (int(s * 0.57), int(s * 0.63)),
                (int(s * 0.69), int(s * 0.52)),
                (int(s * 0.84), int(s * 0.74)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "media_raw":
        cx = cy = s // 2
        r_out = int(s * 0.38)
        r_in = int(s * 0.15)
        d.ellipse((cx - r_out, cy - r_out, cx + r_out, cy + r_out), outline=c, width=lw)
        d.ellipse((cx - r_in, cy - r_in, cx + r_in, cy + r_in), outline=c, width=max(_SS, lw - _SS // 2))
        blade_w = max(_SS, int(round(lw * 0.85)))
        for idx in range(6):
            ang = idx * (math.pi / 3.0)
            x1 = cx + int(round(math.cos(ang) * r_in))
            y1 = cy + int(round(math.sin(ang) * r_in))
            ang2 = ang + 0.65
            x2 = cx + int(round(math.cos(ang2) * r_out))
            y2 = cy + int(round(math.sin(ang2) * r_out))
            d.line((x1, y1, x2, y2), fill=c, width=blade_w)

    elif name == "media_pair":
        rad = max(2, int(s * 0.10))
        # Back frame (top-right)
        d.rounded_rectangle(
            (int(s * 0.28), int(s * 0.14), int(s * 0.88), int(s * 0.68)),
            radius=rad,
            outline=c,
            width=lw,
        )
        # Front frame (bottom-left), masking overlap cleanly
        d.rounded_rectangle(
            (int(s * 0.12), int(s * 0.30), int(s * 0.72), int(s * 0.86)),
            radius=rad,
            fill=base_rgba,
            outline=c,
            width=lw,
        )
        d.line(
            [
                (int(s * 0.18), int(s * 0.78)),
                (int(s * 0.36), int(s * 0.56)),
                (int(s * 0.49), int(s * 0.69)),
                (int(s * 0.58), int(s * 0.60)),
                (int(s * 0.67), int(s * 0.78)),
            ],
            fill=c,
            width=max(_SS, int(round(lw * 0.9))),
            joint="curve",
        )

    elif name == "media_video":
        d.rounded_rectangle(
            (int(s * 0.10), int(s * 0.20), int(s * 0.90), int(s * 0.80)),
            radius=max(2, int(s * 0.12)),
            outline=c,
            width=lw,
        )
        d.polygon(
            [
                (int(s * 0.40), int(s * 0.35)),
                (int(s * 0.40), int(s * 0.65)),
                (int(s * 0.67), int(s * 0.50)),
            ],
            fill=c,
        )

    elif name == "sort":
        x1 = int(s * 0.32)
        x2 = int(s * 0.68)
        y_top = int(s * 0.21)
        y_bot = int(s * 0.79)
        wing = int(s * 0.14)
        # Up arrow (left)
        d.line((x1, y_top + _SS, x1, y_bot), fill=c, width=lw)
        d.line(
            [(x1 - wing, y_top + wing + _SS), (x1, y_top), (x1 + wing, y_top + wing + _SS)],
            fill=c,
            width=lw,
            joint="curve",
        )
        # Down arrow (right)
        d.line((x2, y_top, x2, y_bot - _SS), fill=c, width=lw)
        d.line(
            [(x2 - wing, y_bot - wing - _SS), (x2, y_bot), (x2 + wing, y_bot - wing - _SS)],
            fill=c,
            width=lw,
            joint="curve",
        )

    elif name == "plus":
        d.line((int(s * 0.22), s // 2, int(s * 0.78), s // 2), fill=c, width=lw)
        d.line((s // 2, int(s * 0.22), s // 2, int(s * 0.78)), fill=c, width=lw)

    elif name == "edit":
        # Pencil outline pointing down-left
        d.polygon(
            [
                (int(s * 0.16), int(s * 0.84)),
                (int(s * 0.22), int(s * 0.60)),
                (int(s * 0.66), int(s * 0.16)),
                (int(s * 0.84), int(s * 0.34)),
                (int(s * 0.40), int(s * 0.78)),
            ],
            outline=c,
            width=lw,
        )
        d.line((int(s * 0.56), int(s * 0.26), int(s * 0.74), int(s * 0.44)), fill=c, width=lw)

    elif name == "trash":
        # Crisp trash bin icon
        d.line((int(s * 0.18), int(s * 0.28), int(s * 0.82), int(s * 0.28)), fill=c, width=lw)
        d.line(
            [
                (int(s * 0.38), int(s * 0.28)),
                (int(s * 0.38), int(s * 0.16)),
                (int(s * 0.62), int(s * 0.16)),
                (int(s * 0.62), int(s * 0.28)),
            ],
            fill=c,
            width=lw,
            joint="curve",
        )
        d.polygon(
            [
                (int(s * 0.24), int(s * 0.28)),
                (int(s * 0.76), int(s * 0.28)),
                (int(s * 0.70), int(s * 0.84)),
                (int(s * 0.30), int(s * 0.84)),
            ],
            outline=c,
            width=lw,
        )
        d.line((int(s * 0.42), int(s * 0.43), int(s * 0.44), int(s * 0.71)), fill=c, width=max(_SS, int(lw * 0.85)))
        d.line((int(s * 0.58), int(s * 0.43), int(s * 0.56), int(s * 0.71)), fill=c, width=max(_SS, int(lw * 0.85)))

    else:
        pad = int(s * 0.22)
        d.ellipse((pad, pad, s - pad, s - pad), fill=c)

    return img


def make_icon(
    name: str,
    color: str,
    size: int = 16,
    *,
    bg: str | None = None,
) -> tk.PhotoImage:
    """Render a crisp anti-aliased vector-style icon via Pillow."""
    px = scale_px(size)
    key = (_interp_token(None), "icon", name, color, px, bg)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    base_rgba = _hex_to_rgba(bg, 255) if bg else (0, 0, 0, 0)
    img = _render_icon_rgba(name, color, px * _SS, base_rgba)
    photo = _finalize(img, px, px)
    _IMG_CACHE[key] = photo
    return photo


def make_icon_pair(
    names: Sequence[str],
    color: str,
    size: int = 16,
    gap: int = 3,
    *,
    bg: str | None = None,
) -> tk.PhotoImage:
    """Render two or more outline icons side-by-side into one crisp PhotoImage."""
    icon_names = tuple(names)
    px = scale_px(size)
    gap_px = scale_px(gap) if gap > 0 else 0
    key = (_interp_token(None), "icon_pair", icon_names, color, px, gap_px, bg)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    s = px * _SS
    gap_s = gap_px * _SS
    count = max(1, len(icon_names))
    total_s = s * count + gap_s * (count - 1)
    base_rgba = _hex_to_rgba(bg, 255) if bg else (0, 0, 0, 0)
    canvas = Image.new("RGBA", (total_s, s), base_rgba)
    for idx, name in enumerate(icon_names):
        part = _render_icon_rgba(name, color, s, base_rgba)
        canvas.paste(part, (idx * (s + gap_s), 0))

    total_w = px * count + gap_px * (count - 1)
    photo = _finalize(canvas, total_w, px)
    _IMG_CACHE[key] = photo
    return photo


def make_checkbox_image(
    checked: bool,
    *,
    bg: str,
    fill: str,
    border: str,
    check_color: str = "#ffffff",
    size: int = 16,
    hover: bool = False,
) -> tk.PhotoImage:
    """Render a crisp anti-aliased rounded checkbox."""
    px = scale_px(size)
    key = (_interp_token(None), "chk", checked, bg, fill, border, check_color, px, hover)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    s = px * _SS
    img = Image.new("RGBA", (s, s), _hex_to_rgba(bg, 255))
    d = ImageDraw.Draw(img)
    pad = _SS
    radius = int(s * 0.24)
    bw = max(_SS, int(round(_SS * 1.4)))

    if checked:
        d.rounded_rectangle((pad, pad, s - pad, s - pad), radius=radius, fill=_hex_to_rgba(fill))
        d.line(
            [
                (int(s * 0.24), int(s * 0.52)),
                (int(s * 0.43), int(s * 0.72)),
                (int(s * 0.76), int(s * 0.30)),
            ],
            fill=_hex_to_rgba(check_color),
            width=max(_SS * 2, int(round(s * 0.13))),
            joint="curve",
        )
    else:
        d.rounded_rectangle(
            (pad, pad, s - pad, s - pad),
            radius=radius,
            fill=_hex_to_rgba(fill),
            outline=_hex_to_rgba(border),
            width=bw,
        )

    photo = _finalize(img, px, px)
    _IMG_CACHE[key] = photo
    return photo


def make_switch_image(
    on: bool,
    *,
    bg: str,
    track_color: str,
    knob_color: str = "#ffffff",
    width: int = 34,
    height: int = 18,
    disabled: bool = False,
) -> tk.PhotoImage:
    """Render a crisp anti-aliased pill toggle switch."""
    pw, ph = scale_px(width), scale_px(height)
    key = (_interp_token(None), "sw", on, bg, track_color, knob_color, pw, ph, disabled)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    sw, sh = pw * _SS, ph * _SS
    img = Image.new("RGBA", (sw, sh), _hex_to_rgba(bg, 255))
    d = ImageDraw.Draw(img)
    pad = max(1, _SS // 2)
    r = (sh - pad * 2) // 2
    alpha = 140 if disabled else 255
    d.rounded_rectangle(
        (pad, pad, sw - pad, sh - pad),
        radius=r,
        fill=_hex_to_rgba(track_color, alpha),
    )

    knob_margin = int(sh * 0.16)
    knob_d = sh - knob_margin * 2
    if on:
        kx0 = sw - knob_margin - knob_d
    else:
        kx0 = knob_margin
    ky0 = knob_margin
    d.ellipse(
        (kx0, ky0, kx0 + knob_d, ky0 + knob_d),
        fill=_hex_to_rgba(knob_color, 220 if disabled else 255),
    )

    photo = _finalize(img, pw, ph)
    _IMG_CACHE[key] = photo
    return photo


# --------------------------------------------------------------------------- Widgets


class ModernCheckbox(tk.Label):
    """Crisp anti-aliased checkbox using Pillow rendering instead of default Tk boxes."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        bg: str | None = None,
        size: int = 16,
    ) -> None:
        self._var = variable
        self._command = command
        self._bg_override = bg
        self._size = size
        self._hover = False
        super().__init__(
            parent,
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="hand2",
        )
        self._trace_id = self._var.trace_add("write", lambda *_: self.refresh())
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()

    def _on_destroy(self, _event: tk.Event) -> None:
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _set_hover(self, state: bool) -> None:
        self._hover = state
        self.refresh()

    def _toggle(self, _event: tk.Event | None = None) -> str:
        self._var.set(not self._var.get())
        if self._command is not None:
            self._command()
        return "break"

    def refresh(self, *, bg: str | None = None) -> None:
        if not self.winfo_exists():
            return
        if bg is not None:
            self._bg_override = bg
        bg_c = self._bg_override or PALETTE["surface"]
        checked = bool(self._var.get())
        if checked:
            fill = PALETTE["accent_hover"] if self._hover else PALETTE["accent"]
            border = fill
        else:
            fill = PALETTE["surface_alt"] if self._hover else PALETTE["entry_bg"]
            border = PALETTE["accent"] if self._hover else PALETTE["border_strong"]
        img = make_checkbox_image(
            checked,
            bg=bg_c,
            fill=fill,
            border=border,
            check_color=PALETTE.get("accent_fg", "#ffffff"),
            size=self._size,
            hover=self._hover,
        )
        self.configure(image=img, background=bg_c, activebackground=bg_c)
        self._img_ref = img


class ToggleSwitch(tk.Frame):
    """Modern pill toggle switch with optional label and helper text."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        variable: tk.BooleanVar,
        text: str = "",
        description: str = "",
        command: Callable[[], None] | None = None,
        bg: str | None = None,
        switch_side: str = "left",
        font_weight: str = "normal",
        font_size: int | None = None,
        wraplength: int = 0,
    ) -> None:
        self._var = variable
        self._command = command
        self._bg_override = bg
        self._switch_side = switch_side
        self._font_weight = font_weight
        self._font_size = font_size
        self._wraplength = wraplength
        self._disabled = False
        self._hover = False
        super().__init__(parent, background=bg or PALETTE["bg"], cursor="hand2")

        self._switch_lbl = tk.Label(self, borderwidth=0, highlightthickness=0, cursor="hand2")
        self._text_lbl: tk.Label | None = None
        self._desc_lbl: tk.Label | None = None

        if switch_side == "right":
            self._switch_lbl.pack(side="right", padx=(scale_px(10), 0), anchor="center")
        else:
            gap_px = scale_px(6 if "\n" in text else 8) if text else 0
            self._switch_lbl.pack(side="left", padx=(0, gap_px), anchor="center")

        if text or description:
            txt_wrap = tk.Frame(self, background=bg or PALETTE["bg"], cursor="hand2")
            txt_wrap.pack(side="left", fill="x", expand=True)
            self._txt_wrap = txt_wrap
            if text:
                kw: dict[str, object] = {}
                if wraplength > 0:
                    kw["wraplength"] = scale_px(wraplength)
                multiline_compact = not description and "\n" in text
                eff_size = font_size if font_size is not None else (
                    10 if description else (7 if multiline_compact else 9)
                )
                if multiline_compact:
                    kw["pady"] = 0
                self._text_lbl = tk.Label(
                    txt_wrap,
                    text=text,
                    anchor="w",
                    justify="left",
                    font=ui_font(eff_size, font_weight),
                    cursor="hand2",
                    **kw,
                )
                self._text_lbl.pack(fill="x", anchor="w")
            if description:
                dkw: dict[str, object] = {}
                if wraplength > 0:
                    dkw["wraplength"] = scale_px(wraplength)
                self._desc_lbl = tk.Label(
                    txt_wrap,
                    text=description,
                    anchor="w",
                    justify="left",
                    font=ui_font(9),
                    cursor="hand2",
                    **dkw,
                )
                self._desc_lbl.pack(fill="x", anchor="w", pady=(scale_px(1), 0))
            if wraplength > 0:
                def _dyn_wrap(ev: tk.Event) -> None:
                    w = max(scale_px(120), int(ev.width) - scale_px(6))
                    if self._text_lbl is not None:
                        self._text_lbl.configure(wraplength=w)
                    if self._desc_lbl is not None:
                        self._desc_lbl.configure(wraplength=w)

                txt_wrap.bind("<Configure>", _dyn_wrap, add="+")
            for w in (txt_wrap, self._text_lbl, self._desc_lbl):
                if w is not None:
                    w.bind("<Button-1>", self._toggle)
                    w.bind("<Enter>", lambda _e: self._set_hover(True))
                    w.bind("<Leave>", lambda _e: self._set_hover(False))
        else:
            self._txt_wrap = None

        self._trace_id = self._var.trace_add("write", lambda *_: self.refresh())
        for w in (self, self._switch_lbl):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", lambda _e: self._set_hover(True))
            w.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()

    def _on_destroy(self, _event: tk.Event) -> None:
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _set_hover(self, state: bool) -> None:
        self._hover = state
        self.refresh()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        cur = "arrow" if disabled else "hand2"
        self.configure(cursor=cur)
        self._switch_lbl.configure(cursor=cur)
        self.refresh()

    def invoke(self) -> None:
        self._toggle()

    def _toggle(self, _event: tk.Event | None = None) -> None:
        if self._disabled:
            return
        self._var.set(not self._var.get())
        if self._command is not None:
            self._command()

    def refresh(self, *, bg: str | None = None) -> None:
        if not self.winfo_exists():
            return
        if bg is not None:
            self._bg_override = bg
        bg_c = self._bg_override or PALETTE["bg"]
        on = bool(self._var.get())
        if on:
            track = PALETTE["accent_hover"] if (self._hover and not self._disabled) else PALETTE["accent"]
        else:
            track = PALETTE["border_strong"] if (self._hover and not self._disabled) else PALETTE.get("switch_off", PALETTE["border_strong"])
        img = make_switch_image(
            on,
            bg=bg_c,
            track_color=track,
            knob_color="#ffffff",
            disabled=self._disabled,
        )
        self.configure(background=bg_c)
        self._switch_lbl.configure(image=img, background=bg_c)
        self._img_ref = img
        if self._txt_wrap is not None:
            self._txt_wrap.configure(background=bg_c)
        if self._text_lbl is not None:
            self._text_lbl.configure(
                background=bg_c,
                foreground=PALETTE["muted"] if self._disabled else PALETTE["text"],
            )
        if self._desc_lbl is not None:
            self._desc_lbl.configure(
                background=bg_c,
                foreground=PALETTE["muted"],
            )


class SegmentedControl(tk.Frame):
    """Compact horizontal segmented pill switcher (e.g. Light / Dark / Gray theme switch)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        options: Sequence[tuple[str, str, str | None]],
        value: str,
        on_change: Callable[[str], None],
        bg: str | None = None,
        icon_only: bool = False,
        compact: bool = True,
    ) -> None:
        """``options`` is a sequence of (code, label, icon_name_or_None)."""
        self._items = list(options)
        self._value = value
        self._on_change = on_change
        self._bg_override = bg
        self._icon_only = icon_only
        self._compact = compact
        self._hover_code: str | None = None
        self._btns: dict[str, tk.Label] = {}
        self._img_refs: dict[str, tk.PhotoImage] = {}
        super().__init__(parent, padx=scale_px(2), pady=scale_px(2), highlightthickness=1)

        for code, label, icon_name in self._items:
            lbl = tk.Label(
                self,
                text="" if icon_only else label,
                compound="left" if icon_name and not icon_only else "none",
                padx=scale_px(7 if compact else 10),
                pady=scale_px(3 if compact else 5),
                font=ui_font(8 if compact else 9, "bold"),
                cursor="hand2",
                borderwidth=0,
            )
            lbl.pack(side="left", padx=scale_px(1))
            lbl.bind("<Button-1>", lambda _e, c=code: self._select(c))
            lbl.bind("<Enter>", lambda _e, c=code: self._set_hover(c))
            lbl.bind("<Leave>", lambda _e: self._set_hover(None))
            if icon_only:
                ToolTip(lbl, label)
            self._btns[code] = lbl

        self.refresh()

    def _set_hover(self, code: str | None) -> None:
        self._hover_code = code
        self.refresh()

    def _select(self, code: str) -> None:
        if code == self._value:
            return
        self._value = code
        self.refresh()
        self._on_change(code)

    def set_value(self, code: str) -> None:
        self._value = code
        self.refresh()

    def refresh(self, *, bg: str | None = None) -> None:
        if not self.winfo_exists():
            return
        if bg is not None:
            self._bg_override = bg
        container_bg = PALETTE["surface_alt"]
        self.configure(background=container_bg, highlightbackground=PALETTE["border"])
        for code, label, icon_name in self._items:
            btn = self._btns[code]
            active = code == self._value
            hover = code == self._hover_code and not active
            btn_bg = PALETTE["surface"] if active else (PALETTE["control_bg"] if hover else container_bg)
            fg = PALETTE["text"] if (active or hover) else PALETTE["muted"]
            kw: dict[str, object] = {"background": btn_bg, "foreground": fg}
            if icon_name:
                icon_fg = PALETTE["accent_text"] if active else fg
                img = make_icon(icon_name, icon_fg, size=13 if self._compact else 14, bg=btn_bg)
                kw["image"] = img
                self._img_refs[code] = img
            if not self._icon_only:
                kw["text"] = f" {label}" if icon_name else label
            btn.configure(**kw)


class IconButton(tk.Label):
    """Flat modern icon (or icon + text) button with smooth hover styling."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        text: str = "",
        icon: str | Sequence[str] | None = None,
        command: Callable[[], None] | None = None,
        tooltip: str = "",
        variant: str = "ghost",  # "ghost" | "surface" | "subtle" | "accent" | "danger"
        bg: str | None = None,
        padx: int = 8,
        pady: int = 4,
        icon_size: int = 14,
        icon_gap: int = 3,
        font_size: int = 9,
        bold: bool = False,
        anchor: str = "center",
    ) -> None:
        self._text = text
        self._icon = icon
        self._command = command
        self._variant = variant
        self._bg_override = bg
        self._icon_size = icon_size
        self._icon_gap = icon_gap
        self._padx = scale_px(padx)
        self._pady = scale_px(pady)
        self._font_size = font_size
        self._bold = bold
        self._hover = False
        self._disabled = False
        self._active = False
        super().__init__(
            parent,
            text=text,
            compound="left" if icon and text else "none",
            padx=self._padx,
            pady=self._pady,
            font=ui_font(font_size, "bold" if bold else "normal"),
            anchor=anchor,
            cursor="hand2",
            highlightthickness=1,
            borderwidth=0,
        )
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        if tooltip:
            self._tooltip = ToolTip(self, tooltip)
        else:
            self._tooltip = None
        self.refresh()

    def set_text(self, text: str) -> None:
        self._text = text
        self.refresh()

    def set_icon(self, icon: str | Sequence[str] | None) -> None:
        self._icon = icon
        self.refresh()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        self.configure(cursor="arrow" if disabled else "hand2")
        self.refresh()

    def set_active(self, active: bool) -> None:
        self._active = active
        self.refresh()

    def set_tooltip(self, text: str) -> None:
        if self._tooltip is None:
            self._tooltip = ToolTip(self, text)
        else:
            self._tooltip._text = text

    def _set_hover(self, state: bool) -> None:
        self._hover = state
        self.refresh()

    def invoke(self) -> None:
        """Programmatically activate the button when enabled."""
        self._on_click()

    def _on_click(self, _event: tk.Event | None = None) -> None:
        if not self._disabled and self._command is not None:
            self._command()

    def refresh(self, *, bg: str | None = None) -> None:
        if not self.winfo_exists():
            return
        if bg is not None:
            self._bg_override = bg
        parent_bg = self._bg_override or PALETTE["surface"]
        v = self._variant

        if self._disabled:
            if v in ("accent", "danger"):
                btn_bg = PALETTE["disabled_bg"]
                fg = PALETTE["disabled_fg"]
                bd = btn_bg
            else:
                btn_bg = parent_bg if v == "ghost" else PALETTE["surface_alt"]
                fg = PALETTE["disabled_fg"]
                bd = parent_bg if v == "ghost" else PALETTE["border"]
        elif v == "accent":
            btn_bg = PALETTE["accent_hover"] if self._hover else PALETTE["accent"]
            fg = PALETTE.get("accent_fg", "#ffffff")
            bd = btn_bg
        elif v == "danger":
            btn_bg = PALETTE["danger_active"] if self._hover else PALETTE["danger"]
            fg = "#ffffff"
            bd = btn_bg
        elif v == "subtle":
            btn_bg = PALETTE["accent_soft"] if self._active else (PALETTE["control_active"] if self._hover else PALETTE["control_bg"])
            fg = PALETTE["accent_text"] if self._active else PALETTE["text"]
            bd = PALETTE["accent"] if self._active else PALETTE["border"]
        elif v == "surface":
            btn_bg = PALETTE["accent_soft"] if self._active else (PALETTE["surface_alt"] if self._hover else PALETTE["surface"])
            fg = PALETTE["accent_text"] if self._active else PALETTE["text"]
            bd = PALETTE["accent"] if self._active else PALETTE["border"]
        else:  # ghost
            btn_bg = PALETTE["accent_soft"] if self._active else (PALETTE["surface_alt"] if self._hover else parent_bg)
            fg = PALETTE["accent_text"] if self._active else PALETTE["text"]
            bd = PALETTE["accent"] if self._active else btn_bg

        kw: dict[str, object] = {
            "background": btn_bg,
            "foreground": fg,
            "highlightbackground": bd,
            "highlightcolor": bd,
            "text": f" {self._text}" if (self._icon and self._text) else self._text,
            "compound": "left" if (self._icon and self._text) else "none",
        }
        if self._icon:
            if isinstance(self._icon, str):
                img = make_icon(self._icon, fg, size=self._icon_size, bg=btn_bg)
            else:
                img = make_icon_pair(self._icon, fg, size=self._icon_size, gap=self._icon_gap, bg=btn_bg)
            kw["image"] = img
            self._img_ref = img
            if not self._text:
                # Tk Label ignores padx/pady for pure-image labels; apply padding in pixel width/height
                kw["width"] = img.width() + self._padx * 2
                kw["height"] = img.height() + self._pady * 2
            else:
                kw["width"] = 0
                kw["height"] = 0
        else:
            kw["width"] = 0
            kw["height"] = 0
        self.configure(**kw)


class FilterChip(tk.Frame):
    """Sleek pill filter chip with label and optional count badge."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        text: str,
        count: int | None = None,
        command: Callable[[], None],
        active: bool = False,
        tone: str = "default",  # "default" | "danger" | "warning"
        tooltip: str = "",
    ) -> None:
        self._text = text
        self._count = count
        self._command = command
        self._active = active
        self._tone = tone
        self._hover = False
        super().__init__(
            parent,
            padx=scale_px(8),
            pady=scale_px(3),
            highlightthickness=1,
            cursor="hand2",
        )
        self._lbl = tk.Label(self, font=ui_font(9, "normal"), cursor="hand2", borderwidth=0)
        self._lbl.pack(side="left")
        self._cnt_lbl: tk.Label | None = None
        if count is not None:
            self._cnt_lbl = tk.Label(
                self,
                text=str(count),
                font=ui_font(8, "bold"),
                padx=scale_px(5),
                pady=0,
                cursor="hand2",
                borderwidth=0,
            )
            self._cnt_lbl.pack(side="left", padx=(scale_px(5), 0))

        for w in (self, self._lbl, self._cnt_lbl):
            if w is not None:
                w.bind("<Button-1>", lambda _e: self._command())
                w.bind("<Enter>", lambda _e: self._set_hover(True))
                w.bind("<Leave>", lambda _e: self._set_hover(False))
        self._tooltip = ToolTip(self, tooltip) if tooltip else None
        self.refresh()

    def _set_hover(self, state: bool) -> None:
        self._hover = state
        self.refresh()

    def update_state(self, *, active: bool | None = None, count: int | None = None, text: str | None = None) -> None:
        if active is not None:
            self._active = active
        if count is not None:
            self._count = count
        if text is not None:
            self._text = text
        self.refresh()

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        if self._active:
            bg = PALETTE["accent_soft"]
            bd = PALETTE["accent"]
            fg = PALETTE["accent_text"]
            cbg = PALETTE["accent"]
            cfg = PALETTE.get("accent_fg", "#ffffff")
        elif self._hover:
            bg = PALETTE["control_bg"]
            bd = PALETTE["border_strong"]
            fg = PALETTE["text"]
            cbg = PALETTE["border"]
            cfg = PALETTE["text"]
        else:
            bg = PALETTE["surface_alt"]
            bd = PALETTE["border"]
            fg = PALETTE["muted"]
            if self._tone == "danger" and (self._count or 0) > 0:
                cbg = PALETTE["danger"]
                cfg = "#ffffff"
                fg = PALETTE["danger"]
            elif self._tone == "warning" and (self._count or 0) > 0:
                cbg = PALETTE["badge_warn"]
                cfg = PALETTE["badge_warn_fg"]
                fg = PALETTE["text"]
            else:
                cbg = PALETTE["border"]
                cfg = PALETTE["muted"]

        self.configure(background=bg, highlightbackground=bd, highlightcolor=bd)
        self._lbl.configure(
            text=self._text,
            background=bg,
            foreground=fg,
            font=ui_font(9, "bold" if self._active else "normal"),
        )
        if self._cnt_lbl is not None and self._count is not None:
            self._cnt_lbl.configure(text=str(self._count), background=cbg, foreground=cfg)


class SearchBar(tk.Frame):
    """Integrated modern search input with leading search icon, placeholder, and inline clear."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        variable: tk.StringVar,
        placeholder: str = "Search filename, camera, date…",
        on_search: Callable[[], None],
        debounce_ms: int = 160,
        tooltip: str = "",
        clear_tooltip: str = "",
    ) -> None:
        self._var = variable
        self._placeholder = placeholder
        self._on_search = on_search
        self._debounce_ms = debounce_ms
        self._focused = False
        self._after_id: str | None = None
        super().__init__(parent, highlightthickness=1, padx=scale_px(8), pady=scale_px(4))

        self._icon_lbl = tk.Label(self, borderwidth=0, highlightthickness=0)
        self._icon_lbl.pack(side="left", padx=(0, scale_px(6)))

        self._entry = tk.Entry(
            self,
            textvariable=self._var,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            font=ui_font(10),
        )
        self._entry.pack(side="left", fill="x", expand=True)

        self._placeholder_lbl = tk.Label(
            self._entry,
            text=placeholder,
            font=ui_font(9),
            anchor="w",
            cursor="xterm",
        )
        self._placeholder_lbl.bind("<Button-1>", lambda _e: self._entry.focus_set())

        self._clear_lbl = tk.Label(
            self,
            borderwidth=0,
            highlightthickness=0,
            cursor="hand2",
            padx=scale_px(2),
        )
        self._clear_lbl.bind("<Button-1>", lambda _e: self.clear())
        if clear_tooltip:
            self._clear_tooltip = ToolTip(self._clear_lbl, clear_tooltip)
        else:
            self._clear_tooltip = None

        self._entry.bind("<FocusIn>", lambda _e: self._set_focus(True), add="+")
        self._entry.bind("<FocusOut>", lambda _e: self._set_focus(False), add="+")
        self._entry.bind("<Return>", self._on_enter, add="+")
        self._entry.bind("<KP_Enter>", self._on_enter, add="+")
        self._entry.bind("<Escape>", self._on_escape, add="+")
        self._icon_lbl.bind("<Button-1>", lambda _e: self._entry.focus_set())
        self.bind("<Button-1>", lambda _e: self._entry.focus_set())
        if tooltip:
            self._tooltip = ToolTip(self, tooltip)
        else:
            self._tooltip = None

        self._trace_id = self._var.trace_add("write", lambda *_: self._on_var_changed())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()
        self._sync_overlay()

    @property
    def entry(self) -> tk.Entry:
        return self._entry

    def focus_input(self) -> None:
        self._entry.focus_set()

    def clear(self) -> None:
        self._cancel_debounce()
        self._var.set("")
        self._on_search()
        self._entry.focus_set()

    def _on_destroy(self, _event: tk.Event) -> None:
        self._cancel_debounce()
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _cancel_debounce(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _on_var_changed(self) -> None:
        self._sync_overlay()
        self._cancel_debounce()
        self._after_id = self.after(self._debounce_ms, self._fire_search)

    def _fire_search(self) -> None:
        self._after_id = None
        if self.winfo_exists():
            self._on_search()

    def _on_enter(self, _event: tk.Event) -> str:
        self._cancel_debounce()
        self._on_search()
        return "break"

    def _on_escape(self, _event: tk.Event) -> str:
        if self._var.get():
            self.clear()
        return "break"

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self.refresh()
        self._sync_overlay()

    def _sync_overlay(self) -> None:
        if not self.winfo_exists():
            return
        has_text = bool(self._var.get())
        if has_text:
            self._placeholder_lbl.place_forget()
            if not self._clear_lbl.winfo_ismapped():
                self._clear_lbl.pack(side="right", padx=(scale_px(4), 0))
        else:
            self._clear_lbl.pack_forget()
            self._placeholder_lbl.place(relx=0.0, rely=0.5, anchor="w")

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        bg = PALETTE["entry_bg"]
        bd = PALETTE["accent"] if self._focused else PALETTE["border"]
        self.configure(background=bg, highlightbackground=bd, highlightcolor=bd)
        self._entry.configure(
            background=bg,
            foreground=PALETTE["text"],
            insertbackground=PALETTE["text"],
            selectbackground=PALETTE["accent"],
            selectforeground=PALETTE.get("accent_fg", "#ffffff"),
        )
        self._placeholder_lbl.configure(background=bg, foreground=PALETTE["muted"])
        icon_c = PALETTE["accent_text"] if self._focused else PALETTE["muted"]
        s_img = make_icon("search", icon_c, size=14, bg=bg)
        self._icon_lbl.configure(image=s_img, background=bg)
        self._search_img = s_img
        c_img = make_icon("clear", PALETTE["muted"], size=12, bg=bg)
        self._clear_lbl.configure(image=c_img, background=bg)
        self._clear_img = c_img


def ellipsize_middle(text: str, max_chars: int = 44) -> str:
    """Shorten a long path cleanly by keeping its start and end."""
    if len(text) <= max_chars or max_chars < 10:
        return text
    keep = max_chars - 1
    head = max(4, keep // 3)
    tail = max(4, keep - head)
    return f"{text[:head]}…{text[-tail:]}"


def ellipsize_end(text: str, max_chars: int = 24) -> str:
    """Shorten a filename cleanly with a trailing ellipsis."""
    if len(text) <= max_chars or max_chars < 4:
        return text
    return f"{text[: max_chars - 1]}…"
