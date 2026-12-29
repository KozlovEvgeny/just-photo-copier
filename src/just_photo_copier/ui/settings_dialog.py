"""Modern sidebar-navigated Tkinter Settings dialog for Just Photo Copier."""

from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Callable, Literal

from .. import (
    APP_AUTHOR,
    APP_COAUTHORS,
    APP_EMAIL,
    APP_LICENSE,
    APP_NAME,
    APP_REPO_URL,
    __version__,
)
from ..config import AppConfig
from ..devices import format_bytes
from ..history import HistoryDB
from ..i18n import (
    LOCALE_DISPLAY_NAMES,
    SUPPORTED_LOCALES,
    get_locale,
    normalize_locale,
    tr,
    tr_for,
)
from ..models import MediaType
from ..platform_utils import open_in_file_manager
from ..templates import (
    TagSpec,
    find_unknown_tokens,
    format_example,
    get_filename_presets,
    get_subfolder_presets,
    get_tag_specs,
)
from ..thumbnails import ThumbnailService, clear_thumbnail_cache, get_thumbnail_cache_stats
from ..updates import UpdateCheckResult, check_for_updates
from .dialogs import UpdateAvailableDialog, VersionHistoryDialog, messagebox
from .help_dialog import HelpDialog
from .theme import (
    DARK_ORANGE_PALETTE,
    DARK_PALETTE,
    GRAY_PALETTE,
    LIGHT_GRAY_PALETTE,
    LIGHT_ORANGE_PALETTE,
    LIGHT_PALETTE,
    PALETTE,
    ToolTip,
    WindowGeometryTracker,
    apply_saved_window_geometry,
    apply_theme,
    apply_windows_titlebar_theme,
    load_app_icons,
    mono_font,
    pick_directory,
    scale_px,
    ui_font,
)
from .widgets import IconButton, ToggleSwitch, make_icon

_NAV_PAGES: tuple[tuple[str, str, str], ...] = (
    ("folders", "settings.nav.folders", "folder"),
    ("templates", "settings.nav.templates", "template"),
    ("rules", "settings.nav.rules", "rules"),
    ("appearance", "settings.nav.appearance", "palette"),
    ("storage", "settings.nav.storage", "database"),
    ("about", "settings.nav.about", "info"),
)

# Back-compat mapping from legacy notebook tab indices (0, 1, 2).
_LEGACY_TAB_MAP: dict[int, str] = {
    0: "folders",
    1: "rules",
    2: "appearance",
}


def _group_tag_specs() -> list[tuple[str, list[TagSpec]]]:
    groups: dict[str, list[TagSpec]] = {}
    for spec in get_tag_specs():
        groups.setdefault(spec.category, []).append(spec)
    return list(groups.items())


class _ThemePreviewCard(tk.Frame):
    """Clickable miniature UI preview card for selecting a UI theme."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        theme_code: str,
        title: str,
        subtitle: str,
        palette_spec: dict[str, str],
        on_select: Callable[[str], None],
    ) -> None:
        self._code = theme_code
        self._title = title
        self._subtitle = subtitle
        self._spec = palette_spec
        self._on_select = on_select
        self._selected = False
        self._hover = False
        super().__init__(parent, highlightthickness=2, cursor="hand2", padx=scale_px(8), pady=scale_px(8))

        # Mini window preview drawn on Canvas (redraws to fill available width)
        pw, ph = scale_px(150), scale_px(70)
        self._canvas = tk.Canvas(self, width=pw, height=ph, highlightthickness=1, bd=0, cursor="hand2")
        self._canvas.pack(fill="x", pady=(0, scale_px(8)))
        self._draw_preview(pw, ph)
        self._canvas.bind("<Configure>", self._on_canvas_configure, add="+")

        row = tk.Frame(self, cursor="hand2")
        row.pack(fill="x")
        self._row = row
        self._title_lbl = tk.Label(row, text=title, font=ui_font(10, "bold"), anchor="w", cursor="hand2")
        self._title_lbl.pack(side="left")
        self._badge_lbl = tk.Label(row, borderwidth=0, highlightthickness=0, cursor="hand2")
        self._badge_lbl.pack(side="right")

        self._sub_lbl = tk.Label(self, text=subtitle, font=ui_font(8), anchor="w", cursor="hand2")
        self._sub_lbl.pack(fill="x", pady=(scale_px(1), 0))

        for w in (self, self._canvas, row, self._title_lbl, self._badge_lbl, self._sub_lbl):
            w.bind("<Button-1>", lambda _e: self._on_select(self._code))
            w.bind("<Enter>", lambda _e: self._set_hover(True))
            w.bind("<Leave>", lambda _e: self._set_hover(False))
        self.refresh(selected=False)

    def _on_canvas_configure(self, event: tk.Event) -> None:
        w = max(scale_px(80), int(getattr(event, "width", 0) or 0))
        h = max(scale_px(48), int(getattr(event, "height", 0) or 0))
        self._draw_preview(w, h)

    def _draw_preview(self, w: int, h: int) -> None:
        p = self._spec
        c = self._canvas
        c.delete("all")
        c.configure(background=p["bg"], highlightbackground=p["border"])
        sb_w = int(w * 0.28)
        top_h = int(h * 0.22)
        # Sidebar
        c.create_rectangle(0, 0, sb_w, h, fill=p["sidebar"], outline="")
        c.create_line(sb_w, 0, sb_w, h, fill=p["border"])
        # Header
        c.create_rectangle(sb_w + 1, 0, w, top_h, fill=p["surface"], outline="")
        c.create_line(sb_w, top_h, w, top_h, fill=p["border"])
        # Accent button in header
        c.create_rectangle(w - scale_px(26), scale_px(5), w - scale_px(6), top_h - scale_px(4), fill=p["accent"], outline="")
        # Sidebar lines
        for idx in range(3):
            y = scale_px(12 + idx * 14)
            c.create_rectangle(scale_px(7), y, sb_w - scale_px(8), y + scale_px(5), fill=p["muted"] if idx == 0 else p["border_strong"], outline="")
        # 2x2 mini thumbnail cards
        gx0 = sb_w + scale_px(8)
        gy0 = top_h + scale_px(8)
        cw = (w - gx0 - scale_px(14)) // 2
        ch = (h - gy0 - scale_px(14)) // 2
        for r in range(2):
            for col in range(2):
                x = gx0 + col * (cw + scale_px(6))
                y = gy0 + r * (ch + scale_px(6))
                bd = p["accent"] if (r == 0 and col == 0) else p["border"]
                fill = p["accent_soft"] if (r == 0 and col == 0) else p["surface"]
                c.create_rectangle(x, y, x + cw, y + ch, fill=fill, outline=bd, width=1)
                c.create_rectangle(x + scale_px(3), y + scale_px(3), x + cw - scale_px(3), y + int(ch * 0.65), fill=p["thumb_bg"], outline="")

    def _set_hover(self, state: bool) -> None:
        self._hover = state
        self.refresh(selected=self._selected)

    def refresh(self, *, selected: bool) -> None:
        self._selected = selected
        bg = PALETTE["accent_soft"] if selected else (PALETTE["surface_alt"] if self._hover else PALETTE["surface"])
        bd = PALETTE["accent"] if selected else (PALETTE["border_strong"] if self._hover else PALETTE["border"])
        self.configure(background=bg, highlightbackground=bd, highlightcolor=bd)
        self._row.configure(background=bg)
        self._title_lbl.configure(background=bg, foreground=PALETTE["text"])
        self._sub_lbl.configure(background=bg, foreground=PALETTE["muted"])
        if selected:
            img = make_icon("check", PALETTE["accent_text"], size=14, bg=bg)
            self._badge_lbl.configure(image=img, background=bg)
            self._badge_img = img
        else:
            self._badge_lbl.configure(image="", background=bg)


class SettingsDialog(tk.Toplevel):
    """Modal preferences window organized with left sidebar navigation."""

    def __init__(
        self,
        *,
        parent: tk.Misc,
        config: AppConfig,
        history: HistoryDB,
        on_changed: Callable[[], None],
        thumbs: ThumbnailService | None = None,
        initial_tab: int = 0,
        initial_page: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._session_lang = get_locale()
        self.title(tr("settings.title"))
        self.configure(background=PALETTE["bg"])
        min_w = scale_px(760)
        min_h = scale_px(540)
        apply_saved_window_geometry(
            self,
            width=max(880, config.settings_width),
            height=max(660, config.settings_height),
            x=config.settings_x,
            y=config.settings_y,
            min_width=min_w,
            min_height=min_h,
            default_width=880,
            default_height=660,
        )
        self.minsize(min_w, min_h)
        apply_windows_titlebar_theme(self)
        self.transient(parent)
        self._grab_after_id: str | None = self.after(20, self._safe_grab)

        self._config = config
        self._history = history
        self._on_changed = on_changed
        self._thumbs = thumbs
        self._syncing_presets = False
        self._syncing_dest_dirs = False
        self._active_entry: ttk.Entry | None = None
        self._tag_popup: tk.Toplevel | None = None
        self._sub_presets = get_subfolder_presets()
        self._name_presets = get_filename_presets()
        self._active_page = initial_page or _LEGACY_TAB_MAP.get(initial_tab, "folders")
        if self._active_page not in {p[0] for p in _NAV_PAGES}:
            self._active_page = "folders"

        # Dynamic widget lists for clean live re-theming
        self._nav_items: dict[str, tuple[tk.Frame, tk.Frame, tk.Label, str]] = {}
        self._pages: dict[str, tk.Frame] = {}
        self._card_frames: list[tk.Frame] = []
        self._card_labels: list[tuple[tk.Label, str]] = []  # (widget, role)
        self._switches: list[ToggleSwitch] = []
        self._theme_cards: dict[str, _ThemePreviewCard] = {}
        self._action_buttons: list[IconButton] = []
        self._dividers: list[tk.Frame] = []

        self._checking_updates = False
        self._update_fetch_mode: Literal["update", "history"] = "update"
        self._update_poll_after_id: str | None = None
        self._update_result_queue: queue.SimpleQueue[tuple[UpdateCheckResult | None, str | None]] = (
            queue.SimpleQueue()
        )
        self._update_dialog: UpdateAvailableDialog | None = None
        self._history_dialog: VersionHistoryDialog | None = None
        self._app_icons = load_app_icons()

        self._build_ui()
        self._select_page(self._active_page)
        self._geom_tracker = WindowGeometryTracker(
            self,
            read_saved=lambda: (
                self._config.settings_width,
                self._config.settings_height,
                self._config.settings_x,
                self._config.settings_y,
            ),
            write_saved=self._save_geometry_values,
        )
        self.bind("<F1>", lambda _e: self._on_help_clicked())
        self.bind("<Escape>", lambda _e: self._close())
        self.bind("<Map>", lambda _e: apply_windows_titlebar_theme(self, self._config.theme), add="+")
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ------------------------------------------------------------------ Lifecycle

    def _safe_grab(self) -> None:
        self._grab_after_id = None
        try:
            if self.winfo_exists() and self.winfo_viewable():
                self.grab_set()
        except tk.TclError:
            pass

    def _save_geometry_values(self, w: int, h: int, x: int, y: int) -> None:
        self._config.settings_width = w
        self._config.settings_height = h
        self._config.settings_x = x
        self._config.settings_y = y
        self._config.save()

    def _on_help_clicked(self) -> None:
        HelpDialog(parent=self, config=self._config, lang=self._session_lang)

    def _close(self) -> None:
        if self._grab_after_id is not None:
            try:
                self.after_cancel(self._grab_after_id)
            except tk.TclError:
                pass
            self._grab_after_id = None
        if self._update_poll_after_id is not None:
            try:
                self.after_cancel(self._update_poll_after_id)
            except tk.TclError:
                pass
            self._update_poll_after_id = None
        self._geom_tracker.save_now()
        self._geom_tracker.dispose()
        self._restore_empty_dest_dirs()
        self._close_tag_popup()
        self.destroy()

    def _notify_change(self) -> None:
        self._config.save()
        self._on_changed()

    # ------------------------------------------------------------------ Helpers

    def _make_card(self, parent: tk.Misc, *, title: str = "", subtitle: str = "", pady_bottom: int = 12) -> tk.Frame:
        card = tk.Frame(
            parent,
            background=PALETTE["surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(16),
            pady=scale_px(14),
        )
        card.pack(fill="x", pady=(0, scale_px(pady_bottom)))
        self._card_frames.append(card)
        if title:
            lbl = tk.Label(card, text=title, font=ui_font(10, "bold"), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
            lbl.pack(fill="x", pady=(0, scale_px(2 if subtitle else 8)))
            self._card_labels.append((lbl, "text"))
        if subtitle:
            slbl = tk.Label(
                card,
                text=subtitle,
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=scale_px(560),
                background=PALETTE["surface"],
                foreground=PALETTE["muted"],
            )
            slbl.pack(fill="x", pady=(0, scale_px(10)))
            self._card_labels.append((slbl, "muted"))
        return card

    def _make_page_header(self, parent: tk.Misc, title: str, subtitle: str = "") -> None:
        hdr = tk.Label(parent, text=title, font=ui_font(14, "bold"), anchor="w", background=PALETTE["bg"], foreground=PALETTE["text"])
        hdr.pack(fill="x", pady=(0, scale_px(2 if subtitle else 14)))
        self._page_headers.append((hdr, "text"))
        if subtitle:
            sub = tk.Label(
                parent,
                text=subtitle,
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=scale_px(580),
                background=PALETTE["bg"],
                foreground=PALETTE["muted"],
            )
            sub.pack(fill="x", pady=(0, scale_px(14)))
            self._page_headers.append((sub, "muted"))

    def _make_divider(self, parent: tk.Misc, pady: int = 8) -> tk.Frame:
        div = tk.Frame(parent, height=1, background=PALETTE["border"])
        div.pack(fill="x", pady=scale_px(pady))
        self._dividers.append(div)
        return div

    def _make_scrollable_page(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Canvas, tk.Frame]:
        wrapper = tk.Frame(parent, background=PALETTE["bg"])
        canvas = tk.Canvas(wrapper, background=PALETTE["bg"], highlightthickness=0, bd=0)
        vscroll = ttk.Scrollbar(wrapper, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        body = tk.Frame(canvas, background=PALETTE["bg"], padx=scale_px(22), pady=scale_px(18))
        win_id = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda _e, c=canvas: c.configure(scrollregion=c.bbox("all")))
        canvas.bind("<Configure>", lambda e, c=canvas, wid=win_id: c.itemconfigure(wid, width=e.width))

        def _on_wheel(ev: tk.Event, c: tk.Canvas = canvas) -> None:
            bbox = c.bbox("all")
            if not bbox or (bbox[3] - bbox[1]) <= c.winfo_height():
                return
            step = int(-ev.delta / 120) or (-1 if ev.delta > 0 else 1)
            c.yview_scroll(step, "units")

        canvas.bind("<MouseWheel>", _on_wheel, add="+")
        body.bind("<MouseWheel>", _on_wheel, add="+")
        return wrapper, canvas, body

    # ------------------------------------------------------------------ Layout Shell

    def _build_ui(self) -> None:
        self._page_headers: list[tuple[tk.Label, str]] = []
        self._scroll_canvases: list[tk.Canvas] = []
        self._scroll_bodies: list[tk.Frame] = []
        self._surface_frames: list[tk.Frame] = []
        self._alt_frames: list[tk.Frame] = []
        self._preview_boxes: list[tuple[tk.Frame, tk.Label]] = []
        self._link_labels: list[tk.Label] = []

        # Bottom footer bar packed first so Close never clips on resize
        self._footer = tk.Frame(self, background=PALETTE["surface"], padx=scale_px(16), pady=scale_px(10))
        self._footer.pack(side="bottom", fill="x")
        self._footer_sep = tk.Frame(self, height=1, background=PALETTE["border"])
        self._footer_sep.pack(side="bottom", fill="x")

        help_btn = IconButton(
            self._footer,
            text=tr_for(self._session_lang, "main.help.btn"),
            icon="help",
            variant="ghost",
            bg=PALETTE["surface"],
            tooltip=tr_for(self._session_lang, "main.help.tip"),
            command=self._on_help_clicked,
        )
        help_btn.pack(side="left")
        self._action_buttons.append(help_btn)

        self._close_btn = IconButton(
            self._footer,
            text=tr("common.close"),
            variant="accent",
            bold=True,
            padx=18,
            pady=6,
            bg=PALETTE["surface"],
            tooltip=tr("common.close_tip"),
            command=self._close,
        )
        self._close_btn.pack(side="right")
        self._action_buttons.append(self._close_btn)

        # Body: left navigation rail + right content stack
        body_row = tk.Frame(self, background=PALETTE["bg"])
        body_row.pack(fill="both", expand=True)
        self._body_row = body_row

        self._nav_rail = tk.Frame(body_row, background=PALETTE["sidebar"], width=scale_px(210), padx=scale_px(10), pady=scale_px(16))
        self._nav_rail.pack(side="left", fill="y")
        self._nav_rail.pack_propagate(False)

        self._nav_sep = tk.Frame(body_row, width=1, background=PALETTE["border"])
        self._nav_sep.pack(side="left", fill="y")

        self._nav_title = tk.Label(
            self._nav_rail,
            text=tr("settings.title"),
            font=ui_font(12, "bold"),
            anchor="w",
            padx=scale_px(10),
            background=PALETTE["sidebar"],
            foreground=PALETTE["text"],
        )
        self._nav_title.pack(fill="x", pady=(0, scale_px(14)))

        for page_id, tr_key, icon_name in _NAV_PAGES:
            row = tk.Frame(self._nav_rail, background=PALETTE["sidebar"], cursor="hand2")
            row.pack(fill="x", pady=scale_px(2))
            bar = tk.Frame(row, width=scale_px(3), background=PALETTE["sidebar"])
            bar.pack(side="left", fill="y", padx=(0, scale_px(4)))
            lbl = tk.Label(
                row,
                text=f"  {tr_for(self._session_lang, tr_key)}",
                compound="left",
                anchor="w",
                padx=scale_px(8),
                pady=scale_px(8),
                font=ui_font(9),
                cursor="hand2",
                background=PALETTE["sidebar"],
                foreground=PALETTE["muted"],
            )
            lbl.pack(side="left", fill="x", expand=True)
            for w in (row, bar, lbl):
                w.bind("<Button-1>", lambda _e, pid=page_id: self._select_page(pid))
            self._nav_items[page_id] = (row, bar, lbl, icon_name)

        self._content_host = tk.Frame(body_row, background=PALETTE["bg"])
        self._content_host.pack(side="left", fill="both", expand=True)

        self._build_folders_page()
        self._build_templates_page()
        self._build_rules_page()
        self._build_appearance_page()
        self._build_storage_page()
        self._build_about_page()

    def _select_page(self, page_id: str) -> None:
        self._active_page = page_id
        for pid, frame in self._pages.items():
            if pid == page_id:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self._refresh_nav_styles()

    def _refresh_nav_styles(self) -> None:
        self._nav_rail.configure(background=PALETTE["sidebar"])
        self._nav_sep.configure(background=PALETTE["border"])
        self._nav_title.configure(background=PALETTE["sidebar"], foreground=PALETTE["text"])
        self._nav_img_refs: dict[str, object] = {}
        for pid, (row, bar, lbl, icon_name) in self._nav_items.items():
            active = pid == self._active_page
            bg = PALETTE["accent_soft"] if active else PALETTE["sidebar"]
            fg = PALETTE["accent_text"] if active else PALETTE["muted"]
            bar_c = PALETTE["accent"] if active else PALETTE["sidebar"]
            row.configure(background=bg)
            bar.configure(background=bar_c)
            img = make_icon(icon_name, fg, size=15, bg=bg)
            self._nav_img_refs[pid] = img
            lbl.configure(
                background=bg,
                foreground=fg,
                image=img,
                font=ui_font(9, "bold" if active else "normal"),
            )

    # ------------------------------------------------------------------ Page 1: Folders

    def _build_folders_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["folders"] = wrap
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(
            body,
            tr_for(self._session_lang, "settings.nav.folders"),
            tr("settings.dest.frame"),
        )

        card = self._make_card(body, title=tr("settings.dest.photo_raw"))
        row = tk.Frame(card, background=PALETTE["surface"])
        row.pack(fill="x", pady=(0, scale_px(6)))
        self._surface_frames.append(row)

        self._photo_dir_var = tk.StringVar(value=self._config.photo_dest_dir)
        self._photo_dir_entry = ttk.Entry(row, textvariable=self._photo_dir_var)
        self._photo_dir_entry.pack(side="left", fill="x", expand=True)
        self._photo_dir_entry.bind("<FocusOut>", lambda _e: self._restore_empty_dest_dirs(), add="+")

        p_open = IconButton(
            row,
            icon="open",
            variant="surface",
            tooltip=tr_for(self._session_lang, "main.dest.open_tip"),
            padx=7,
            pady=5,
            command=lambda: self._open_folder(self._config.photo_dest_dir),
        )
        p_open.pack(side="left", padx=(scale_px(6), 0))
        self._action_buttons.append(p_open)

        p_browse = IconButton(
            row,
            text=tr("common.choose_ellipsis"),
            icon="folder",
            variant="subtle",
            tooltip=tr("settings.dest.choose_photo_tip"),
            padx=10,
            pady=5,
            command=self._on_pick_photo_dir,
        )
        p_browse.pack(side="left", padx=(scale_px(6), 0))
        self._action_buttons.append(p_browse)

        self._make_divider(card, pady=12)

        self._sep_video_var = tk.BooleanVar(value=self._config.separate_video_dir)
        sep_sw = ToggleSwitch(
            card,
            variable=self._sep_video_var,
            text=tr("settings.dest.separate_video"),
            bg=PALETTE["surface"],
            switch_side="right",
            font_weight="bold",
            command=self._on_sep_video_toggled,
        )
        sep_sw.pack(fill="x", pady=(0, scale_px(10)))
        self._switches.append(sep_sw)

        vrow = tk.Frame(card, background=PALETTE["surface"])
        vrow.pack(fill="x")
        self._surface_frames.append(vrow)

        self._video_dir_var = tk.StringVar(value=self._config.video_dest_dir)
        self._video_dir_entry = ttk.Entry(vrow, textvariable=self._video_dir_var)
        self._video_dir_entry.pack(side="left", fill="x", expand=True)
        self._video_dir_entry.bind("<FocusOut>", lambda _e: self._restore_empty_dest_dirs(), add="+")

        self._video_open_btn = IconButton(
            vrow,
            icon="open",
            variant="surface",
            tooltip=tr_for(self._session_lang, "main.dest.open_tip"),
            padx=7,
            pady=5,
            command=lambda: self._open_folder(self._config.video_dest_dir),
        )
        self._video_open_btn.pack(side="left", padx=(scale_px(6), 0))
        self._action_buttons.append(self._video_open_btn)

        self._video_pick_btn = IconButton(
            vrow,
            text=tr("common.choose_ellipsis"),
            icon="folder",
            variant="subtle",
            tooltip=tr("settings.dest.choose_video_tip"),
            padx=10,
            pady=5,
            command=self._on_pick_video_dir,
        )
        self._video_pick_btn.pack(side="left", padx=(scale_px(6), 0))
        self._action_buttons.append(self._video_pick_btn)

        self._photo_dir_var.trace_add("write", lambda *_: self._apply_edited_dest_dir(self._photo_dir_var, "photo_dest_dir"))
        self._video_dir_var.trace_add("write", lambda *_: self._apply_edited_dest_dir(self._video_dir_var, "video_dest_dir"))
        self._sync_video_dir_state()

    def _open_folder(self, raw_path: str) -> None:
        if not raw_path.strip():
            return
        p = Path(raw_path).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        open_in_file_manager(p)

    # ------------------------------------------------------------------ Page 2: Naming & Templates

    def _build_templates_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["templates"] = wrap
        self._paths_canvas = canvas
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(
            body,
            tr_for(self._session_lang, "settings.nav.templates"),
            tr("settings.photo_tpl.frame"),
        )

        # Photo & RAW card
        photo_card = self._make_card(body, title="Photos & RAW")
        pgrid = tk.Frame(photo_card, background=PALETTE["surface"])
        pgrid.pack(fill="x")
        pgrid.columnconfigure(1, weight=1)
        self._surface_frames.append(pgrid)

        self._active_sub_custom_name: str | None = None
        self._active_name_custom_name: str | None = None

        self._photo_sub_preset_var = tk.StringVar()
        l1 = tk.Label(pgrid, text=tr("settings.tpl.subfolder_preset"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        l1.grid(row=0, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((l1, "muted"))
        self._photo_sub_combo = ttk.Combobox(pgrid, textvariable=self._photo_sub_preset_var, state="readonly")
        self._photo_sub_combo.grid(row=0, column=1, sticky="ew", pady=scale_px(5))
        self._photo_sub_combo.bind("<<ComboboxSelected>>", self._on_photo_sub_preset)
        (
            self._photo_sub_add_btn,
            self._photo_sub_rename_btn,
            self._photo_sub_del_btn,
        ) = self._build_preset_action_buttons(pgrid, kind="sub", row=0, col=2)

        self._photo_sub_var = tk.StringVar(value=self._config.photo_subfolder_template)
        l2 = tk.Label(pgrid, text=tr("settings.tpl.subfolder_tpl"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        l2.grid(row=1, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((l2, "muted"))
        self._photo_sub_entry = ttk.Entry(pgrid, textvariable=self._photo_sub_var)
        self._photo_sub_entry.grid(row=1, column=1, sticky="ew", pady=scale_px(5))
        self._attach_tag_picker(pgrid, self._photo_sub_entry, row=1, col=2)

        self._photo_name_preset_var = tk.StringVar()
        l3 = tk.Label(pgrid, text=tr("settings.tpl.filename_preset"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        l3.grid(row=2, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((l3, "muted"))
        self._photo_name_combo = ttk.Combobox(pgrid, textvariable=self._photo_name_preset_var, state="readonly")
        self._photo_name_combo.grid(row=2, column=1, sticky="ew", pady=scale_px(5))
        self._photo_name_combo.bind("<<ComboboxSelected>>", self._on_photo_name_preset)
        (
            self._photo_name_add_btn,
            self._photo_name_rename_btn,
            self._photo_name_del_btn,
        ) = self._build_preset_action_buttons(pgrid, kind="name", row=2, col=2)

        self._photo_name_var = tk.StringVar(value=self._config.photo_filename_template)
        l4 = tk.Label(pgrid, text=tr("settings.tpl.filename_tpl"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        l4.grid(row=3, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((l4, "muted"))
        self._photo_name_entry = ttk.Entry(pgrid, textvariable=self._photo_name_var)
        self._photo_name_entry.grid(row=3, column=1, sticky="ew", pady=scale_px(5))
        self._attach_tag_picker(pgrid, self._photo_name_entry, row=3, col=2)
        self._active_entry = self._photo_name_entry

        pbox, self._photo_preview_lbl = self._make_preview_box(photo_card)
        pbox.pack(fill="x", pady=(scale_px(10), 0))

        self._sync_preset_combo("sub", self._photo_sub_var.get())
        self._sync_preset_combo("name", self._photo_name_var.get())
        self._photo_sub_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._photo_name_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._update_photo_preview()

        # Video card
        video_card = self._make_card(body, title=tr("settings.video_tpl.frame"))
        vgrid = tk.Frame(video_card, background=PALETTE["surface"])
        vgrid.pack(fill="x")
        vgrid.columnconfigure(1, weight=1)
        self._surface_frames.append(vgrid)

        self._video_sub_var = tk.StringVar(value=self._config.video_subfolder_template)
        vl1 = tk.Label(vgrid, text=tr("settings.tpl.subfolder_tpl"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        vl1.grid(row=0, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((vl1, "muted"))
        self._video_sub_entry = ttk.Entry(vgrid, textvariable=self._video_sub_var)
        self._video_sub_entry.grid(row=0, column=1, sticky="ew", pady=scale_px(5))
        self._attach_tag_picker(vgrid, self._video_sub_entry, row=0, col=2)

        self._video_name_var = tk.StringVar(value=self._config.video_filename_template)
        vl2 = tk.Label(vgrid, text=tr("settings.tpl.video_filename_tpl"), font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
        vl2.grid(row=1, column=0, sticky="w", padx=(0, scale_px(12)), pady=scale_px(5))
        self._card_labels.append((vl2, "muted"))
        self._video_name_entry = ttk.Entry(vgrid, textvariable=self._video_name_var)
        self._video_name_entry.grid(row=1, column=1, sticky="ew", pady=scale_px(5))
        self._attach_tag_picker(vgrid, self._video_name_entry, row=1, col=2)

        vbox, self._video_preview_lbl = self._make_preview_box(video_card)
        vbox.pack(fill="x", pady=(scale_px(10), 0))

        self._video_sub_var.trace_add("write", lambda *_: self._on_video_tpl_changed())
        self._video_name_var.trace_add("write", lambda *_: self._on_video_tpl_changed())
        self._update_video_preview()

        # EXIF Tag Reference card
        self._build_cheatsheet(body)

    def _build_preset_action_buttons(
        self,
        parent: tk.Misc,
        *,
        kind: Literal["sub", "name"],
        row: int,
        col: int,
    ) -> tuple[IconButton, IconButton, IconButton]:
        bar = tk.Frame(parent, background=PALETTE["surface"])
        bar.grid(row=row, column=col, sticky="w", padx=(scale_px(6), 0), pady=scale_px(5))
        self._surface_frames.append(bar)

        add_btn = IconButton(
            bar,
            icon="plus",
            variant="surface",
            bg=PALETTE["surface"],
            padx=6,
            pady=4,
            icon_size=12,
            tooltip=tr("settings.tpl.add_custom_tip"),
            command=lambda k=kind: self._on_add_custom_preset(k),
        )
        add_btn.pack(side="left", padx=(0, scale_px(4)))

        rename_btn = IconButton(
            bar,
            icon="edit",
            variant="surface",
            bg=PALETTE["surface"],
            padx=6,
            pady=4,
            icon_size=12,
            tooltip=tr("settings.tpl.rename_custom_tip"),
            command=lambda k=kind: self._on_rename_custom_preset(k),
        )
        rename_btn.pack(side="left", padx=(0, scale_px(4)))

        del_btn = IconButton(
            bar,
            icon="trash",
            variant="surface",
            bg=PALETTE["surface"],
            padx=6,
            pady=4,
            icon_size=12,
            tooltip=tr("settings.tpl.delete_custom_tip"),
            command=lambda k=kind: self._on_delete_custom_preset(k),
        )
        del_btn.pack(side="left")

        self._action_buttons.extend([add_btn, rename_btn, del_btn])
        return add_btn, rename_btn, del_btn

    def _make_preview_box(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Label]:
        box = tk.Frame(
            parent,
            background=PALETTE["surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(10),
            pady=scale_px(7),
        )
        tag = tk.Label(
            box,
            text=tr("settings.tpl.example_path"),
            font=ui_font(8, "bold"),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["muted"],
            anchor="w",
        )
        tag.pack(side="left", padx=(0, scale_px(8)))
        val = tk.Label(
            box,
            text="",
            font=mono_font(9),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["accent_text"],
            anchor="w",
        )
        val.pack(side="left", fill="x", expand=True)
        self._alt_frames.append(box)
        self._preview_boxes.append((box, tag))
        return box, val

    def _build_cheatsheet(self, parent: tk.Misc) -> None:
        card = self._make_card(parent, title=tr("settings.exif.frame"), pady_bottom=4)
        self._cheatsheet_open = False
        self._cheatsheet_btn = IconButton(
            card,
            text=tr("settings.exif.show_all"),
            icon="chevron_down",
            variant="subtle",
            padx=10,
            pady=5,
            command=self._toggle_cheatsheet,
        )
        self._cheatsheet_btn.pack(anchor="w")
        self._action_buttons.append(self._cheatsheet_btn)

        self._cheatsheet_body = tk.Frame(card, background=PALETTE["surface"])
        self._surface_frames.append(self._cheatsheet_body)
        for cat_name, specs in _group_tag_specs():
            cat_lbl = tk.Label(
                self._cheatsheet_body,
                text=cat_name.upper(),
                font=ui_font(8, "bold"),
                background=PALETTE["surface"],
                foreground=PALETTE["muted"],
                anchor="w",
            )
            cat_lbl.pack(fill="x", pady=(scale_px(10), scale_px(4)))
            self._card_labels.append((cat_lbl, "muted"))
            chips_row = tk.Frame(self._cheatsheet_body, background=PALETTE["surface"])
            chips_row.pack(fill="x")
            self._surface_frames.append(chips_row)
            for idx, spec in enumerate(specs):
                btn = ttk.Button(
                    chips_row,
                    text=spec.token,
                    style="Tag.TButton",
                    command=lambda t=spec.token: self._insert_into_active(t),
                )
                btn.grid(row=idx // 5, column=idx % 5, padx=scale_px(3), pady=scale_px(3), sticky="w")
                ToolTip(btn, tr("settings.exif.tooltip_chip", label=spec.label, example=spec.example))

    def _toggle_cheatsheet(self) -> None:
        self._cheatsheet_open = not self._cheatsheet_open
        if self._cheatsheet_open:
            self._cheatsheet_btn.set_text(tr("settings.exif.hide_all"))
            self._cheatsheet_btn.set_icon("chevron_up")
            self._cheatsheet_body.pack(fill="x", pady=(scale_px(6), 0))
        else:
            self._cheatsheet_btn.set_text(tr("settings.exif.show_all"))
            self._cheatsheet_btn.set_icon("chevron_down")
            self._cheatsheet_body.pack_forget()

    def _attach_tag_picker(self, parent: tk.Misc, entry: ttk.Entry, *, row: int, col: int) -> None:
        entry.bind("<FocusIn>", lambda _e, ent=entry: setattr(self, "_active_entry", ent), add="+")
        btn = ttk.Button(parent, text="{…}", style="Tag.TButton", width=4)
        btn.configure(command=lambda ent=entry, widget=btn: self._open_tag_popup(widget, ent))
        btn.grid(row=row, column=col, padx=(scale_px(6), 0), pady=scale_px(5))
        ToolTip(btn, tr("settings.exif.tooltip_btn"))

    def _insert_into_active(self, token: str) -> None:
        target = self._active_entry or self._photo_name_entry
        self._insert_tag_into_entry(target, token)

    def _insert_tag_into_entry(self, entry: ttk.Entry, token: str) -> None:
        pos = entry.index(tk.INSERT)
        entry.insert(pos, token)
        entry.focus_set()
        entry.icursor(pos + len(token))
        self._active_entry = entry

    def _close_tag_popup(self) -> None:
        if self._tag_popup is not None and self._tag_popup.winfo_exists():
            self._tag_popup.destroy()
        self._tag_popup = None

    def _open_tag_popup(self, anchor_widget: tk.Widget, entry: ttk.Entry) -> None:
        self._close_tag_popup()
        popup = tk.Toplevel(self)
        popup.title(tr("settings.exif.popup_title"))
        popup.transient(self)
        popup.configure(background=PALETTE["surface"])
        apply_windows_titlebar_theme(popup)
        self._tag_popup = popup

        x = anchor_widget.winfo_rootx() - scale_px(340)
        y = anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + scale_px(4)
        popup.geometry(f"{scale_px(420)}x{scale_px(400)}+{max(10, x)}+{max(10, y)}")

        header = tk.Label(
            popup,
            text=tr("settings.exif.popup_hint"),
            font=ui_font(9),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["muted"],
            anchor="w",
            padx=scale_px(12),
            pady=scale_px(8),
        )
        header.pack(fill="x")

        canvas = tk.Canvas(popup, background=PALETTE["surface"], highlightthickness=0)
        scroll = ttk.Scrollbar(popup, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, background=PALETTE["surface"], padx=scale_px(10), pady=scale_px(8))
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))

        for cat_name, specs in _group_tag_specs():
            tk.Label(
                inner,
                text=cat_name.upper(),
                background=PALETTE["surface"],
                foreground=PALETTE["muted"],
                font=ui_font(8, "bold"),
            ).pack(anchor="w", pady=(scale_px(8), scale_px(3)))

            for spec in specs:
                row_btn = tk.Frame(inner, background=PALETTE["surface"], cursor="hand2", pady=scale_px(2))
                row_btn.pack(fill="x")

                tok = tk.Label(
                    row_btn,
                    text=spec.token,
                    font=mono_font(9, "bold"),
                    background=PALETTE["accent_soft"],
                    foreground=PALETTE["accent_text"],
                    width=15,
                    anchor="w",
                    padx=scale_px(6),
                    pady=scale_px(3),
                    cursor="hand2",
                )
                tok.pack(side="left")

                desc = tk.Label(
                    row_btn,
                    text=spec.label,
                    font=ui_font(9),
                    background=PALETTE["surface"],
                    foreground=PALETTE["text"],
                    anchor="w",
                    padx=scale_px(8),
                    cursor="hand2",
                )
                desc.pack(side="left", fill="x", expand=True)

                ex = tk.Label(
                    row_btn,
                    text=spec.example,
                    font=ui_font(8),
                    background=PALETTE["surface"],
                    foreground=PALETTE["muted"],
                    anchor="e",
                    padx=scale_px(6),
                    cursor="hand2",
                )
                ex.pack(side="right")

                def _pick(_e: tk.Event, t: str = spec.token) -> None:
                    self._close_tag_popup()
                    self._insert_tag_into_entry(entry, t)

                for w in (row_btn, tok, desc, ex):
                    w.bind("<Button-1>", _pick)

        popup.bind("<Escape>", lambda _e: self._close_tag_popup())

    # ------------------------------------------------------------------ Page 3: Import Rules

    def _build_rules_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["rules"] = wrap
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(body, tr_for(self._session_lang, "settings.nav.rules"), tr("settings.rules.frame"))

        card = self._make_card(body)

        self._pair_var = tk.BooleanVar(value=self._config.pair_raw_jpeg)
        self._verify_integrity_var = tk.BooleanVar(value=self._config.verify_integrity)
        self._camera_only_var = tk.BooleanVar(value=self._config.scan_camera_folders_only)
        self._ignore_sys_var = tk.BooleanVar(value=self._config.ignore_system_and_hidden_dirs)
        self._local_subfolders_var = tk.BooleanVar(value=self._config.include_local_subfolders)

        rules: list[tuple[tk.BooleanVar, str, str, Callable[[], None]]] = [
            (self._pair_var, tr("settings.rules.pair_raw_jpeg"), tr_for(self._session_lang, "settings.rules.pair_desc"), self._on_pair_toggled),
            (self._verify_integrity_var, tr("settings.rules.verify_integrity"), tr_for(self._session_lang, "settings.rules.verify_desc"), self._on_verify_integrity_toggled),
            (self._camera_only_var, tr("settings.rules.camera_only"), tr_for(self._session_lang, "settings.rules.camera_desc"), self._on_camera_only_toggled),
            (self._ignore_sys_var, tr("settings.rules.ignore_system"), tr_for(self._session_lang, "settings.rules.ignore_sys_desc"), self._on_ignore_sys_toggled),
            (self._local_subfolders_var, tr("settings.rules.local_subfolders"), tr_for(self._session_lang, "settings.rules.local_subfolders_desc"), self._on_local_subfolders_toggled),
        ]

        for idx, (var, title, desc, cmd) in enumerate(rules):
            if idx > 0:
                self._make_divider(card, pady=10)
            sw = ToggleSwitch(
                card,
                variable=var,
                text=title,
                description=desc,
                command=cmd,
                bg=PALETTE["surface"],
                switch_side="right",
                font_weight="bold",
                wraplength=360,
            )
            sw.pack(fill="x")
            self._switches.append(sw)

        # Collision policy card
        col_card = self._make_card(body, title=tr("settings.rules.collision_label"))
        self._collision_policies = ["rename", "skip", "overwrite"]
        self._collision_labels = [
            tr("settings.collision.rename"),
            tr("settings.collision.skip"),
            tr("settings.collision.overwrite"),
        ]
        c_idx = (
            self._collision_policies.index(self._config.collision_policy)
            if self._config.collision_policy in self._collision_policies
            else 0
        )
        self._collision_var = tk.StringVar(value=self._collision_labels[c_idx])
        self._collision_combo = ttk.Combobox(
            col_card,
            textvariable=self._collision_var,
            values=self._collision_labels,
            state="readonly",
            width=30,
        )
        self._collision_combo.pack(anchor="w")
        self._collision_combo.bind("<<ComboboxSelected>>", self._on_collision_changed)

    # ------------------------------------------------------------------ Page 4: Appearance

    def _build_appearance_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["appearance"] = wrap
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(
            body,
            tr_for(self._session_lang, "settings.nav.appearance"),
            tr_for(self._session_lang, "settings.appearance.theme_desc"),
        )

        # Visual Theme Cards (3x2 grid: Light column on left, Dark column on right, paired by tone)
        theme_card = self._make_card(body, title=tr("settings.appearance.theme_label").rstrip(":"))
        cards_row = tk.Frame(theme_card, background=PALETTE["surface"])
        cards_row.pack(fill="x", pady=(scale_px(4), 0))
        cards_row.columnconfigure((0, 1), weight=1, uniform="theme_cards")
        self._surface_frames.append(cards_row)

        self._theme_codes = ["light", "dark", "light_gray", "gray", "light_orange", "dark_orange"]
        specs = [
            ("light", tr("settings.appearance.light"), tr_for(self._session_lang, "settings.appearance.light_desc"), LIGHT_PALETTE),
            ("dark", tr("settings.appearance.dark"), tr_for(self._session_lang, "settings.appearance.dark_desc"), DARK_PALETTE),
            ("light_gray", tr("settings.appearance.light_gray"), tr_for(self._session_lang, "settings.appearance.light_gray_desc"), LIGHT_GRAY_PALETTE),
            ("gray", tr("settings.appearance.gray"), tr_for(self._session_lang, "settings.appearance.gray_desc"), GRAY_PALETTE),
            ("light_orange", tr("settings.appearance.light_orange"), tr_for(self._session_lang, "settings.appearance.light_orange_desc"), LIGHT_ORANGE_PALETTE),
            ("dark_orange", tr("settings.appearance.dark_orange"), tr_for(self._session_lang, "settings.appearance.dark_orange_desc"), DARK_ORANGE_PALETTE),
        ]
        for idx, (code, label, desc, pal) in enumerate(specs):
            tc = _ThemePreviewCard(
                cards_row,
                theme_code=code,
                title=label,
                subtitle=desc,
                palette_spec=pal,
                on_select=self._apply_theme_code,
            )
            r_idx, c_idx = divmod(idx, 2)
            tc.grid(
                row=r_idx,
                column=c_idx,
                sticky="nsew",
                padx=(0 if c_idx == 0 else scale_px(10), 0),
                pady=(0 if r_idx == 0 else scale_px(10), 0),
            )
            self._theme_cards[code] = tc
        self._refresh_theme_cards()

        # Language card
        lang_card = self._make_card(body, title=tr("settings.language.label").rstrip(":"))
        self._language_codes = list(SUPPORTED_LOCALES)
        self._language_labels = [LOCALE_DISPLAY_NAMES[c] for c in self._language_codes]
        current_lang = normalize_locale(self._config.language)
        lang_idx = self._language_codes.index(current_lang)
        self._language_var = tk.StringVar(value=self._language_labels[lang_idx])
        self._language_combo = ttk.Combobox(
            lang_card,
            textvariable=self._language_var,
            values=self._language_labels,
            state="readonly",
            width=26,
        )
        self._language_combo.pack(anchor="w")
        self._language_combo.bind("<<ComboboxSelected>>", self._on_language_changed)

    def _refresh_theme_cards(self) -> None:
        cur = self._config.theme if self._config.theme in self._theme_codes else "light"
        for code, tc in self._theme_cards.items():
            tc.refresh(selected=(code == cur))

    # ------------------------------------------------------------------ Page 5: Data & Storage

    def _build_storage_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["storage"] = wrap
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(
            body,
            tr_for(self._session_lang, "settings.nav.storage"),
            tr_for(self._session_lang, "settings.storage.subtitle"),
        )

        def _row(card: tk.Frame, var: tk.StringVar, btn_text: str, cmd: Callable[[], None], tip: str = "") -> None:
            r = tk.Frame(card, background=PALETTE["surface"])
            r.pack(fill="x")
            self._surface_frames.append(r)
            lbl = tk.Label(r, textvariable=var, font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
            lbl.pack(side="left", fill="x", expand=True)
            self._card_labels.append((lbl, "text"))
            btn = IconButton(r, text=btn_text, variant="danger", tooltip=tip, padx=12, pady=5, bg=PALETTE["surface"], command=cmd)
            btn.pack(side="right", padx=(scale_px(10), 0))
            self._action_buttons.append(btn)

        # History
        h_card = self._make_card(body, title=tr("settings.history.frame"))
        self._history_count_var = tk.StringVar(value=tr("settings.history.count", count=self._history.count()))
        _row(h_card, self._history_count_var, tr("settings.history.clear_btn"), self._on_clear_history_clicked, tr("settings.history.clear_tip"))

        # Custom Labels
        l_card = self._make_card(body, title=tr("settings.labels.frame"))
        self._labels_count_var = tk.StringVar(value=tr("settings.labels.count", count=len(self._config.custom_label_history)))
        _row(l_card, self._labels_count_var, tr("settings.labels.clear_btn"), self._on_clear_labels_clicked, tr("settings.labels.clear_tip"))

        # Thumbnail cache
        t_card = self._make_card(body, title=tr("settings.thumb_cache.frame"))
        self._thumb_cache_var = tk.StringVar(value="")
        self._refresh_thumb_cache_label()
        _row(t_card, self._thumb_cache_var, tr("settings.thumb_cache.clear_btn"), self._on_clear_thumb_cache_clicked, tr("settings.thumb_cache.clear_tip"))

        # Backup & Reset
        b_card = self._make_card(body, title=tr("settings.backup.frame"))
        brow = tk.Frame(b_card, background=PALETTE["surface"])
        brow.pack(fill="x")
        self._surface_frames.append(brow)

        exp_btn = IconButton(brow, text=tr("settings.backup.export_btn"), variant="subtle", tooltip=tr("settings.backup.export_tip"), padx=12, pady=5, bg=PALETTE["surface"], command=self._on_export_settings_clicked)
        exp_btn.pack(side="left", padx=(0, scale_px(8)))
        self._action_buttons.append(exp_btn)

        imp_btn = IconButton(brow, text=tr("settings.backup.import_btn"), variant="subtle", tooltip=tr("settings.backup.import_tip"), padx=12, pady=5, bg=PALETTE["surface"], command=self._on_import_settings_clicked)
        imp_btn.pack(side="left")
        self._action_buttons.append(imp_btn)

        rst_btn = IconButton(brow, text=tr("settings.backup.reset_btn"), variant="danger", tooltip=tr("settings.backup.reset_tip"), padx=12, pady=5, bg=PALETTE["surface"], command=self._on_reset_settings_clicked)
        rst_btn.pack(side="right")
        self._action_buttons.append(rst_btn)

    # ------------------------------------------------------------------ Page 6: About

    def _build_about_page(self) -> None:
        wrap, canvas, body = self._make_scrollable_page(self._content_host)
        self._pages["about"] = wrap
        self._scroll_canvases.append(canvas)
        self._scroll_bodies.append(body)

        self._make_page_header(body, tr_for(self._session_lang, "settings.nav.about"))

        hdr_card = self._make_card(body)
        top_r = tk.Frame(hdr_card, background=PALETTE["surface"])
        top_r.pack(fill="x", pady=(0, scale_px(10)))
        self._surface_frames.append(top_r)

        if self._app_icons:
            icon_lbl = tk.Label(top_r, image=self._app_icons[0], background=PALETTE["surface"], borderwidth=0)
            icon_lbl.pack(side="left", padx=(0, scale_px(14)))
            self._about_icon_lbl = icon_lbl
        else:
            self._about_icon_lbl = None

        txt_col = tk.Frame(top_r, background=PALETTE["surface"])
        txt_col.pack(side="left", fill="x", expand=True)
        self._surface_frames.append(txt_col)
        app_lbl = tk.Label(txt_col, text=APP_NAME, font=ui_font(14, "bold"), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
        app_lbl.pack(anchor="w")
        self._card_labels.append((app_lbl, "text"))
        ver_lbl = tk.Label(
            txt_col,
            text=tr_for(self._session_lang, "settings.about.version", version=__version__),
            font=ui_font(9),
            anchor="w",
            background=PALETTE["surface"],
            foreground=PALETTE["muted"],
        )
        ver_lbl.pack(anchor="w")
        self._card_labels.append((ver_lbl, "muted"))

        tag_lbl = tk.Label(
            hdr_card,
            text=tr("settings.about.tagline"),
            font=ui_font(9),
            wraplength=scale_px(540),
            justify="left",
            anchor="w",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
        )
        tag_lbl.pack(fill="x", pady=(0, scale_px(12)))
        self._card_labels.append((tag_lbl, "text"))

        btn_r = tk.Frame(hdr_card, background=PALETTE["surface"])
        btn_r.pack(fill="x", pady=(0, scale_px(10)))
        self._surface_frames.append(btn_r)

        self._check_updates_btn = IconButton(
            btn_r,
            text=tr_for(self._session_lang, "settings.about.check_updates_btn"),
            variant="subtle",
            tooltip=tr_for(self._session_lang, "settings.about.check_updates_tip"),
            padx=12,
            pady=5,
            bg=PALETTE["surface"],
            command=self._on_check_updates_clicked,
        )
        self._check_updates_btn.pack(side="left", padx=(0, scale_px(8)))
        self._action_buttons.append(self._check_updates_btn)

        self._version_history_btn = IconButton(
            btn_r,
            text=tr_for(self._session_lang, "settings.about.version_history_btn"),
            variant="surface",
            tooltip=tr_for(self._session_lang, "settings.about.version_history_tip"),
            padx=12,
            pady=5,
            bg=PALETTE["surface"],
            command=self._on_version_history_clicked,
        )
        self._version_history_btn.pack(side="left")
        self._action_buttons.append(self._version_history_btn)

        self._make_divider(hdr_card, pady=8)
        self._check_updates_startup_var = tk.BooleanVar(value=self._config.check_updates_on_startup)
        upd_sw = ToggleSwitch(
            hdr_card,
            variable=self._check_updates_startup_var,
            text=tr_for(self._session_lang, "settings.about.check_updates_startup"),
            bg=PALETTE["surface"],
            switch_side="right",
            command=self._on_check_updates_startup_toggled,
        )
        upd_sw.pack(fill="x")
        self._upd_switch = upd_sw
        self._switches.append(upd_sw)

        # Author & Repo card
        info_card = self._make_card(body, title=tr("settings.about.author_repo_frame"))
        grid = tk.Frame(info_card, background=PALETTE["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        self._surface_frames.append(grid)

        def _info_lbl(text: str, row: int) -> None:
            l = tk.Label(grid, text=text, font=ui_font(9, "bold"), anchor="w", background=PALETTE["surface"], foreground=PALETTE["muted"])
            l.grid(row=row, column=0, sticky="w", padx=(0, scale_px(16)), pady=scale_px(5))
            self._card_labels.append((l, "muted"))

        _info_lbl(tr("settings.about.author"), 0)
        self._about_author_lbl = tk.Label(grid, text=APP_AUTHOR, font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
        self._about_author_lbl.grid(row=0, column=1, sticky="w", pady=scale_px(5))
        self._card_labels.append((self._about_author_lbl, "text"))

        _info_lbl(tr("settings.about.coauthors"), 1)
        self._about_coauthors_lbl = tk.Label(grid, text=APP_COAUTHORS, font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
        self._about_coauthors_lbl.grid(row=1, column=1, sticky="w", pady=scale_px(5))
        self._card_labels.append((self._about_coauthors_lbl, "text"))

        _info_lbl(tr("settings.about.email"), 2)
        self._about_email_lbl = tk.Label(grid, text=APP_EMAIL, font=ui_font(9, "underline"), anchor="w", cursor="hand2", background=PALETTE["surface"], foreground=PALETTE["accent_text"])
        self._about_email_lbl.grid(row=2, column=1, sticky="w", pady=scale_px(5))
        self._about_email_lbl.bind("<Button-1>", lambda _e: webbrowser.open(f"mailto:{APP_EMAIL}"))
        ToolTip(self._about_email_lbl, tr("settings.about.email_tooltip"))
        self._link_labels.append(self._about_email_lbl)
        cp_btn = IconButton(grid, text=tr("common.copy"), icon="copy", variant="surface", tooltip=tr("settings.about.email_tooltip"), padx=8, pady=3, bg=PALETTE["surface"], command=lambda: self._copy_text(APP_EMAIL))
        cp_btn.grid(row=2, column=2, padx=(scale_px(8), 0), pady=scale_px(4))
        self._action_buttons.append(cp_btn)

        _info_lbl(tr("settings.about.github"), 3)
        self._about_repo_lbl = tk.Label(grid, text=APP_REPO_URL, font=ui_font(9, "underline"), anchor="w", cursor="hand2", background=PALETTE["surface"], foreground=PALETTE["accent_text"])
        self._about_repo_lbl.grid(row=3, column=1, sticky="w", pady=scale_px(5))
        self._about_repo_lbl.bind("<Button-1>", lambda _e: webbrowser.open(APP_REPO_URL))
        ToolTip(self._about_repo_lbl, tr("settings.about.repo_tooltip"))
        self._link_labels.append(self._about_repo_lbl)
        op_btn = IconButton(grid, text=tr("common.open"), icon="open", variant="surface", tooltip=tr("settings.about.repo_tooltip"), padx=8, pady=3, bg=PALETTE["surface"], command=lambda: webbrowser.open(APP_REPO_URL))
        op_btn.grid(row=3, column=2, padx=(scale_px(8), 0), pady=scale_px(4))
        self._action_buttons.append(op_btn)

        _info_lbl(tr("settings.about.license"), 4)
        self._about_license_lbl = tk.Label(grid, text=APP_LICENSE, font=ui_font(9), anchor="w", background=PALETTE["surface"], foreground=PALETTE["text"])
        self._about_license_lbl.grid(row=4, column=1, sticky="w", pady=scale_px(5))
        self._card_labels.append((self._about_license_lbl, "text"))

    # ------------------------------------------------------------------ Live Theme Refresh

    def apply_current_theme(self) -> None:
        """Refresh all custom widgets in Settings when theme changes."""
        self.configure(background=PALETTE["bg"])
        apply_windows_titlebar_theme(self, self._config.theme)
        self._body_row.configure(background=PALETTE["bg"])
        self._content_host.configure(background=PALETTE["bg"])
        self._footer.configure(background=PALETTE["surface"])
        self._footer_sep.configure(background=PALETTE["border"])
        self._refresh_nav_styles()

        for c in self._scroll_canvases:
            c.configure(background=PALETTE["bg"])
        for b in self._scroll_bodies:
            b.configure(background=PALETTE["bg"])
        for f in self._card_frames:
            f.configure(background=PALETTE["surface"], highlightbackground=PALETTE["border"])
        for f in self._surface_frames:
            f.configure(background=PALETTE["surface"])
        for f in self._alt_frames:
            f.configure(background=PALETTE["surface_alt"], highlightbackground=PALETTE["border"])
        for box, tag in self._preview_boxes:
            box.configure(background=PALETTE["surface_alt"], highlightbackground=PALETTE["border"])
            tag.configure(background=PALETTE["surface_alt"], foreground=PALETTE["muted"])
        for lbl, role in self._card_labels:
            lbl.configure(background=PALETTE["surface"], foreground=PALETTE[role])
        for lbl, role in self._page_headers:
            lbl.configure(background=PALETTE["bg"], foreground=PALETTE[role])
        for lbl in self._link_labels:
            lbl.configure(background=PALETTE["surface"], foreground=PALETTE["accent_text"])
        if self._about_icon_lbl is not None:
            self._about_icon_lbl.configure(background=PALETTE["surface"])
        for div in self._dividers:
            div.configure(background=PALETTE["border"])
        for sw in self._switches:
            sw.refresh(bg=PALETTE["surface"])
        for btn in self._action_buttons:
            btn.refresh(bg=PALETTE["surface"])
        self._update_photo_preview()
        self._update_video_preview()
        self._refresh_theme_cards()

    # ------------------------------------------------------------------ Callbacks & Updates

    def _copy_text(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)

    def _on_check_updates_startup_toggled(self) -> None:
        self._config.check_updates_on_startup = bool(self._check_updates_startup_var.get())
        self._notify_change()

    def _on_check_updates_clicked(self) -> None:
        self._start_release_fetch("update")

    def _on_version_history_clicked(self) -> None:
        self._start_release_fetch("history")

    def _start_release_fetch(self, mode: Literal["update", "history"]) -> None:
        if self._checking_updates:
            return
        self._checking_updates = True
        self._update_fetch_mode = mode
        loc = self._session_lang
        self._check_updates_btn.set_disabled(True)
        self._check_updates_btn.set_text(
            tr_for(loc, "settings.about.checking_updates" if mode == "update" else "settings.about.check_updates_btn")
        )
        self._version_history_btn.set_disabled(True)
        self._version_history_btn.set_text(
            tr_for(loc, "settings.about.loading_history" if mode == "history" else "settings.about.version_history_btn")
        )
        result_queue: queue.SimpleQueue[tuple[UpdateCheckResult | None, str | None]] = queue.SimpleQueue()
        self._update_result_queue = result_queue

        def worker() -> None:
            result: UpdateCheckResult | None = None
            err_msg: str | None = None
            try:
                result = check_for_updates(current_version=__version__, repo_url=APP_REPO_URL)
            except Exception as exc:
                err_msg = str(exc) or type(exc).__name__
            result_queue.put((result, err_msg))

        threading.Thread(target=worker, daemon=True, name="update-check").start()
        self._update_poll_after_id = self.after(30, self._poll_update_check)

    def _poll_update_check(self) -> None:
        self._update_poll_after_id = None
        if not self.winfo_exists():
            return
        try:
            result, err_msg = self._update_result_queue.get_nowait()
        except queue.Empty:
            self._update_poll_after_id = self.after(30, self._poll_update_check)
            return
        self._handle_update_result(result, err_msg)

    def _handle_update_result(self, result: UpdateCheckResult | None, err_msg: str | None) -> None:
        self._checking_updates = False
        mode = self._update_fetch_mode
        if not self.winfo_exists():
            return
        loc = self._session_lang
        self._check_updates_btn.set_disabled(False)
        self._check_updates_btn.set_text(tr_for(loc, "settings.about.check_updates_btn"))
        self._version_history_btn.set_disabled(False)
        self._version_history_btn.set_text(tr_for(loc, "settings.about.version_history_btn"))
        if err_msg is not None or result is None:
            messagebox.showerror(
                tr_for(loc, "settings.updates.error_title"),
                err_msg or tr_for(loc, "settings.updates.error_title"),
                parent=self,
                lang=loc,
            )
            return
        if mode == "history":
            self._history_dialog = VersionHistoryDialog(self, result, lang=loc)
            return
        if not result.has_update:
            messagebox.showinfo(
                tr_for(loc, "settings.updates.up_to_date_title"),
                tr_for(loc, "settings.updates.up_to_date_body", version=result.current_version),
                parent=self,
                lang=loc,
            )
            return
        self._update_dialog = UpdateAvailableDialog(self, result, lang=loc)

    def _preset_context(
        self, kind: Literal["sub", "name"]
    ) -> tuple[
        list[tuple[str, str]],
        list[dict[str, str]],
        ttk.Combobox,
        tk.StringVar,
        str,
        IconButton,
        IconButton,
        IconButton,
    ]:
        if kind == "sub":
            return (
                self._sub_presets,
                self._config.custom_subfolder_presets,
                self._photo_sub_combo,
                self._photo_sub_var,
                "photo_subfolder_template",
                self._photo_sub_add_btn,
                self._photo_sub_rename_btn,
                self._photo_sub_del_btn,
            )
        return (
            self._name_presets,
            self._config.custom_filename_presets,
            self._photo_name_combo,
            self._photo_name_var,
            "photo_filename_template",
            self._photo_name_add_btn,
            self._photo_name_rename_btn,
            self._photo_name_del_btn,
        )

    def _get_active_custom_name(self, kind: Literal["sub", "name"]) -> str | None:
        return self._active_sub_custom_name if kind == "sub" else self._active_name_custom_name

    def _set_active_custom_name(self, kind: Literal["sub", "name"], name: str | None) -> None:
        if kind == "sub":
            self._active_sub_custom_name = name
        else:
            self._active_name_custom_name = name

    def _selected_custom_preset_index(self, kind: Literal["sub", "name"]) -> int | None:
        builtin, custom, combo, *_ = self._preset_context(kind)
        idx = combo.current()
        if len(builtin) <= idx < len(builtin) + len(custom):
            return idx - len(builtin)
        return None

    def _sync_preset_buttons(self, kind: Literal["sub", "name"]) -> None:
        builtin, custom, combo, _var, _attr, add_btn, rename_btn, del_btn = self._preset_context(kind)
        idx = combo.current()
        custom_idx = idx - len(builtin) if len(builtin) <= idx < len(builtin) + len(custom) else None
        is_unsaved_custom = idx == len(builtin) + len(custom)
        add_btn.set_disabled(False)
        rename_btn.set_disabled(custom_idx is None and not is_unsaved_custom)
        del_btn.set_disabled(custom_idx is None)

    def _sync_preset_combo(
        self,
        kind: Literal["sub", "name"],
        value: str,
        *,
        preferred_custom_name: str | None = None,
    ) -> None:
        builtin, custom, combo, *_ = self._preset_context(kind)
        labels = [label for label, _ in builtin] + [p["name"] for p in custom] + [tr("preset.custom")]
        self._syncing_presets = True
        try:
            combo.configure(values=labels)
            pref = preferred_custom_name if preferred_custom_name is not None else self._get_active_custom_name(kind)
            if pref:
                pref_cf = pref.casefold()
                for cidx, entry in enumerate(custom):
                    if entry["name"].casefold() == pref_cf and entry["template"] == value:
                        combo.current(len(builtin) + cidx)
                        self._set_active_custom_name(kind, entry["name"])
                        return
            for idx, (_, tpl) in enumerate(builtin):
                if tpl == value:
                    combo.current(idx)
                    self._set_active_custom_name(kind, None)
                    return
            for cidx, entry in enumerate(custom):
                if entry["template"] == value:
                    combo.current(len(builtin) + cidx)
                    self._set_active_custom_name(kind, entry["name"])
                    return
            combo.current(len(builtin) + len(custom))
            self._set_active_custom_name(kind, None)
        finally:
            self._syncing_presets = False
            self._syncing_dest_dirs = False
            self._sync_preset_buttons(kind)

    def _is_reserved_preset_name(self, kind: Literal["sub", "name"], name: str) -> bool:
        builtin, *_ = self._preset_context(kind)
        cf = name.casefold()
        if cf == tr("preset.custom").casefold():
            return True
        return any(label.casefold() == cf for label, _ in builtin)

    def _save_named_custom_preset(self, kind: Literal["sub", "name"], new_name: str) -> bool:
        _builtin, custom, _combo, tpl_var, cfg_attr, *_ = self._preset_context(kind)
        cleaned = new_name.strip()
        if not cleaned:
            return False
        if self._is_reserved_preset_name(kind, cleaned):
            messagebox.showwarning(
                tr("settings.tpl.name_invalid_title"),
                tr("settings.tpl.name_reserved", name=cleaned),
                parent=self,
                lang=self._session_lang,
            )
            return False
        cur_tpl = tpl_var.get()
        existing_idx = next((i for i, p in enumerate(custom) if p["name"].casefold() == cleaned.casefold()), None)
        if existing_idx is not None:
            ok = messagebox.askyesno(
                tr("settings.tpl.name_exists_title"),
                tr("settings.tpl.name_exists_overwrite", name=custom[existing_idx]["name"]),
                parent=self,
                lang=self._session_lang,
            )
            if not ok:
                return False
            custom[existing_idx]["name"] = cleaned
            custom[existing_idx]["template"] = cur_tpl
        else:
            custom.append({"name": cleaned, "template": cur_tpl})
        setattr(self._config, cfg_attr, cur_tpl)
        self._sync_preset_combo(kind, cur_tpl, preferred_custom_name=cleaned)
        self._notify_change()
        return True

    def _on_add_custom_preset(self, kind: Literal["sub", "name"]) -> None:
        raw = messagebox.askstring(
            tr("settings.tpl.add_title"),
            tr("settings.tpl.add_prompt"),
            initialvalue="",
            parent=self,
            lang=self._session_lang,
        )
        if raw is None:
            return
        self._save_named_custom_preset(kind, raw)

    def _on_rename_custom_preset(self, kind: Literal["sub", "name"]) -> None:
        builtin, custom, combo, tpl_var, _cfg_attr, *_ = self._preset_context(kind)
        idx = combo.current()
        if idx == len(builtin) + len(custom):
            # Renaming "Свой шаблон" saves the current custom template under the new user-chosen name
            raw = messagebox.askstring(
                tr("settings.tpl.rename_title"),
                tr("settings.tpl.rename_prompt"),
                initialvalue="",
                parent=self,
                lang=self._session_lang,
            )
            if raw is None:
                return
            self._save_named_custom_preset(kind, raw)
            return
        custom_idx = self._selected_custom_preset_index(kind)
        if custom_idx is None:
            return
        old_name = custom[custom_idx]["name"]
        raw = messagebox.askstring(
            tr("settings.tpl.rename_title"),
            tr("settings.tpl.rename_prompt"),
            initialvalue=old_name,
            parent=self,
            lang=self._session_lang,
        )
        if raw is None:
            return
        cleaned = raw.strip()
        if not cleaned or cleaned == old_name:
            return
        if self._is_reserved_preset_name(kind, cleaned):
            messagebox.showwarning(
                tr("settings.tpl.name_invalid_title"),
                tr("settings.tpl.name_reserved", name=cleaned),
                parent=self,
                lang=self._session_lang,
            )
            return
        if any(i != custom_idx and p["name"].casefold() == cleaned.casefold() for i, p in enumerate(custom)):
            messagebox.showwarning(
                tr("settings.tpl.name_exists_title"),
                tr("settings.tpl.name_duplicate_rename", name=cleaned),
                parent=self,
                lang=self._session_lang,
            )
            return
        custom[custom_idx]["name"] = cleaned
        self._sync_preset_combo(kind, tpl_var.get(), preferred_custom_name=cleaned)
        self._notify_change()

    def _on_delete_custom_preset(self, kind: Literal["sub", "name"]) -> None:
        _builtin, custom, _combo, tpl_var, *_ = self._preset_context(kind)
        custom_idx = self._selected_custom_preset_index(kind)
        if custom_idx is None:
            return
        del_name = custom[custom_idx]["name"]
        ok = messagebox.askyesno(
            tr("settings.tpl.delete_title"),
            tr("settings.tpl.delete_confirm", name=del_name),
            parent=self,
            lang=self._session_lang,
        )
        if not ok:
            return
        custom.pop(custom_idx)
        self._set_active_custom_name(kind, None)
        self._sync_preset_combo(kind, tpl_var.get(), preferred_custom_name=None)
        self._notify_change()

    def _update_preview_label(self, label: tk.Label, sub: str, name: str, media_type: MediaType) -> None:
        example = format_example(sub, name, media_type)
        unknown = find_unknown_tokens(sub, name)
        if unknown:
            label.configure(
                text=tr("settings.tpl.unknown_tags", example=example, tags=", ".join(unknown)),
                background=PALETTE["surface_alt"],
                foreground=PALETTE["warning"],
            )
        else:
            label.configure(
                text=example,
                background=PALETTE["surface_alt"],
                foreground=PALETTE["accent_text"],
            )

    def _update_photo_preview(self) -> None:
        self._update_preview_label(
            self._photo_preview_lbl,
            self._photo_sub_var.get(),
            self._photo_name_var.get(),
            MediaType.RAW,
        )

    def _update_video_preview(self) -> None:
        self._update_preview_label(
            self._video_preview_lbl,
            self._video_sub_var.get(),
            self._video_name_var.get(),
            MediaType.VIDEO,
        )

    def _apply_edited_dest_dir(self, var: tk.StringVar, attr: str) -> None:
        if self._syncing_dest_dirs:
            return
        value = var.get().strip()
        if not value or value == getattr(self._config, attr):
            return
        setattr(self._config, attr, value)
        self._notify_change()

    def _restore_empty_dest_dirs(self) -> None:
        self._syncing_dest_dirs = True
        try:
            if not self._photo_dir_var.get().strip():
                self._photo_dir_var.set(self._config.photo_dest_dir)
            if not self._video_dir_var.get().strip():
                self._video_dir_var.set(self._config.video_dest_dir)
        finally:
            self._syncing_dest_dirs = False

    def _sync_video_dir_state(self) -> None:
        enabled = bool(self._sep_video_var.get())
        self._video_dir_entry.configure(state="normal" if enabled else "disabled")
        self._video_pick_btn.set_disabled(not enabled)
        self._video_open_btn.set_disabled(not enabled)

    def _on_pick_photo_dir(self) -> None:
        picked = pick_directory(
            self,
            config=self._config,
            title=tr("settings.pick_photo_title"),
            initialdir=self._config.photo_dest_dir,
        )
        if picked:
            self._syncing_dest_dirs = True
            try:
                self._config.photo_dest_dir = picked
                self._photo_dir_var.set(picked)
            finally:
                self._syncing_dest_dirs = False
            self._notify_change()

    def _on_pick_video_dir(self) -> None:
        if not self._sep_video_var.get():
            return
        picked = pick_directory(
            self,
            config=self._config,
            title=tr("settings.pick_video_title"),
            initialdir=self._config.video_dest_dir,
        )
        if picked:
            self._syncing_dest_dirs = True
            try:
                self._config.video_dest_dir = picked
                self._video_dir_var.set(picked)
            finally:
                self._syncing_dest_dirs = False
            self._notify_change()

    def _on_sep_video_toggled(self) -> None:
        self._config.separate_video_dir = bool(self._sep_video_var.get())
        self._sync_video_dir_state()
        self._notify_change()

    def _on_preset_chosen(self, kind: Literal["sub", "name"]) -> None:
        if self._syncing_presets:
            return
        builtin, custom, combo, tpl_var, cfg_attr, *_ = self._preset_context(kind)
        idx = combo.current()
        if 0 <= idx < len(builtin):
            tpl = builtin[idx][1]
            self._set_active_custom_name(kind, None)
        elif len(builtin) <= idx < len(builtin) + len(custom):
            entry = custom[idx - len(builtin)]
            tpl = entry["template"]
            self._set_active_custom_name(kind, entry["name"])
        else:
            self._set_active_custom_name(kind, None)
            self._sync_preset_buttons(kind)
            return
        self._syncing_presets = True
        try:
            tpl_var.set(tpl)
        finally:
            self._syncing_presets = False
        setattr(self._config, cfg_attr, tpl)
        self._sync_preset_buttons(kind)
        self._update_photo_preview()
        self._notify_change()

    def _on_photo_sub_preset(self, _event: tk.Event | None = None) -> None:
        self._on_preset_chosen("sub")

    def _on_photo_name_preset(self, _event: tk.Event | None = None) -> None:
        self._on_preset_chosen("name")

    def _on_photo_tpl_changed(self) -> None:
        if self._syncing_presets:
            return
        sub = self._photo_sub_var.get()
        name = self._photo_name_var.get()
        self._config.photo_subfolder_template = sub
        self._config.photo_filename_template = name
        self._sync_preset_combo("sub", sub)
        self._sync_preset_combo("name", name)
        self._update_photo_preview()
        self._notify_change()

    def _on_video_tpl_changed(self) -> None:
        if self._syncing_presets:
            return
        self._config.video_subfolder_template = self._video_sub_var.get()
        self._config.video_filename_template = self._video_name_var.get()
        self._update_video_preview()
        self._notify_change()

    def _on_pair_toggled(self) -> None:
        self._config.pair_raw_jpeg = bool(self._pair_var.get())
        self._notify_change()

    def _on_verify_integrity_toggled(self) -> None:
        self._config.verify_integrity = bool(self._verify_integrity_var.get())
        self._notify_change()

    def _on_camera_only_toggled(self) -> None:
        self._config.scan_camera_folders_only = bool(self._camera_only_var.get())
        self._notify_change()

    def _on_ignore_sys_toggled(self) -> None:
        self._config.ignore_system_and_hidden_dirs = bool(self._ignore_sys_var.get())
        self._notify_change()

    def _on_local_subfolders_toggled(self) -> None:
        self._config.include_local_subfolders = bool(self._local_subfolders_var.get())
        self._notify_change()

    def _on_collision_changed(self, _event: tk.Event) -> None:
        idx = self._collision_combo.current()
        if 0 <= idx < len(self._collision_policies):
            self._config.collision_policy = self._collision_policies[idx]
            self._notify_change()

    def _get_thumb_cache_stats(self) -> tuple[int, int]:
        if self._thumbs is not None:
            return self._thumbs.cache_stats()
        return get_thumbnail_cache_stats()

    def _clear_thumb_cache(self) -> int:
        if self._thumbs is not None:
            return self._thumbs.clear_cache()
        return clear_thumbnail_cache()

    def _refresh_thumb_cache_label(self) -> None:
        count, total_bytes = self._get_thumb_cache_stats()
        self._thumb_cache_var.set(
            tr_for(
                self._session_lang,
                "settings.thumb_cache.status",
                count=count,
                size=format_bytes(total_bytes),
            )
        )

    def _on_clear_history_clicked(self) -> None:
        confirmed = messagebox.askyesno(
            tr_for(self._session_lang, "settings.history.confirm_title"),
            tr_for(self._session_lang, "settings.history.confirm_body"),
            parent=self,
        )
        if not confirmed:
            return
        self._history.clear()
        self._history_count_var.set(tr_for(self._session_lang, "settings.history.count", count=0))

        count, total_bytes = self._get_thumb_cache_stats()
        if count > 0:
            clear_cache = messagebox.askyesno(
                tr_for(self._session_lang, "settings.thumb_cache.after_history_title"),
                tr_for(
                    self._session_lang,
                    "settings.thumb_cache.after_history_body",
                    count=count,
                    size=format_bytes(total_bytes),
                ),
                parent=self,
            )
            if clear_cache:
                self._clear_thumb_cache()
                self._refresh_thumb_cache_label()
        self._on_changed()

    def _on_clear_thumb_cache_clicked(self) -> None:
        count, total_bytes = self._get_thumb_cache_stats()
        confirmed = messagebox.askyesno(
            tr_for(self._session_lang, "settings.thumb_cache.confirm_title"),
            tr_for(
                self._session_lang,
                "settings.thumb_cache.confirm_body",
                count=count,
                size=format_bytes(total_bytes),
            ),
            parent=self,
        )
        if not confirmed:
            return
        self._clear_thumb_cache()
        self._refresh_thumb_cache_label()
        self._on_changed()

    def _on_clear_labels_clicked(self) -> None:
        confirmed = messagebox.askyesno(
            tr("settings.labels.confirm_title"),
            tr("settings.labels.confirm_body"),
            parent=self,
        )
        if confirmed:
            self._config.clear_custom_labels()
            self._labels_count_var.set(tr("settings.labels.count", count=0))
            self._notify_change()

    def _apply_theme_code(self, theme: str) -> None:
        if theme not in self._theme_codes or theme == self._config.theme:
            return
        self._config.theme = theme
        apply_theme(self, theme)
        self.apply_current_theme()
        self._notify_change()

    def _on_language_changed(self, _event: tk.Event) -> None:
        idx = self._language_combo.current()
        if not (0 <= idx < len(self._language_codes)):
            return
        new_lang = self._language_codes[idx]
        if new_lang == self._config.language:
            return
        self._config.language = new_lang
        self._notify_change()
        if new_lang != self._session_lang:
            messagebox.showinfo(
                tr_for(self._session_lang, "settings.language.restart_title"),
                tr_for(
                    self._session_lang,
                    "settings.language.restart_body",
                    language=LOCALE_DISPLAY_NAMES[new_lang],
                ),
                parent=self,
            )

    def _sync_widgets_from_config(self) -> None:
        self._syncing_dest_dirs = True
        try:
            self._photo_dir_var.set(self._config.photo_dest_dir)
            self._sep_video_var.set(self._config.separate_video_dir)
            self._video_dir_var.set(self._config.video_dest_dir)
        finally:
            self._syncing_dest_dirs = False
        self._sync_video_dir_state()

        self._syncing_presets = True
        try:
            self._photo_sub_var.set(self._config.photo_subfolder_template)
            self._photo_name_var.set(self._config.photo_filename_template)
            self._video_sub_var.set(self._config.video_subfolder_template)
            self._video_name_var.set(self._config.video_filename_template)
        finally:
            self._syncing_presets = False
        self._syncing_dest_dirs = False

        self._sync_preset_combo("sub", self._config.photo_subfolder_template, preferred_custom_name=None)
        self._sync_preset_combo("name", self._config.photo_filename_template, preferred_custom_name=None)
        self._update_photo_preview()
        self._update_video_preview()

        self._pair_var.set(self._config.pair_raw_jpeg)
        self._verify_integrity_var.set(self._config.verify_integrity)
        self._camera_only_var.set(self._config.scan_camera_folders_only)
        self._ignore_sys_var.set(self._config.ignore_system_and_hidden_dirs)
        self._local_subfolders_var.set(self._config.include_local_subfolders)

        col_idx = (
            self._collision_policies.index(self._config.collision_policy)
            if self._config.collision_policy in self._collision_policies
            else 0
        )
        self._collision_combo.current(col_idx)
        self._labels_count_var.set(tr("settings.labels.count", count=len(self._config.custom_label_history)))
        self._refresh_theme_cards()
        self._check_updates_startup_var.set(self._config.check_updates_on_startup)
        lang_idx = self._language_codes.index(normalize_locale(self._config.language))
        self._language_combo.current(lang_idx)

    def _finish_config_replace(self, title_key: str, body_key: str) -> None:
        self._sync_widgets_from_config()
        apply_theme(self, self._config.theme)
        self.apply_current_theme()
        self._on_changed()

        body = tr_for(self._session_lang, body_key)
        if self._config.language != self._session_lang:
            body += "\n\n" + tr_for(
                self._session_lang,
                "settings.language.restart_body",
                language=LOCALE_DISPLAY_NAMES[normalize_locale(self._config.language)],
            )
        messagebox.showinfo(tr_for(self._session_lang, title_key), body, parent=self)

    def _settings_filetypes(self) -> list[tuple[str, str]]:
        return [
            (tr_for(self._session_lang, "settings.backup.json_filter"), "*.json"),
            (tr_for(self._session_lang, "settings.backup.all_filter"), "*.*"),
        ]

    def _on_export_settings_clicked(self) -> None:
        picked = filedialog.asksaveasfilename(
            parent=self,
            title=tr_for(self._session_lang, "settings.backup.export_title"),
            defaultextension=".json",
            initialfile="just-photo-copier-settings.json",
            filetypes=self._settings_filetypes(),
        )
        if not picked:
            return
        try:
            self._config.export_settings(Path(picked))
        except OSError as exc:
            messagebox.showerror(tr_for(self._session_lang, "settings.backup.export_err_title"), str(exc), parent=self)
            return
        messagebox.showinfo(
            tr_for(self._session_lang, "settings.backup.export_done_title"),
            tr_for(self._session_lang, "settings.backup.export_done_body", path=picked),
            parent=self,
        )

    def _on_import_settings_clicked(self) -> None:
        picked = filedialog.askopenfilename(
            parent=self,
            title=tr_for(self._session_lang, "settings.backup.import_title"),
            filetypes=self._settings_filetypes(),
        )
        if not picked:
            return
        try:
            self._config.import_settings(Path(picked))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            msg = (
                tr_for(self._session_lang, "settings.backup.invalid_file")
                if isinstance(exc, (json.JSONDecodeError, ValueError))
                else str(exc)
            )
            messagebox.showerror(tr_for(self._session_lang, "settings.backup.import_err_title"), msg, parent=self)
            return
        self._finish_config_replace("settings.backup.import_done_title", "settings.backup.import_done_body")

    def _on_reset_settings_clicked(self) -> None:
        confirmed = messagebox.askyesno(
            tr_for(self._session_lang, "settings.backup.reset_confirm_title"),
            tr_for(self._session_lang, "settings.backup.reset_confirm_body"),
            parent=self,
        )
        if not confirmed:
            return
        self._config.reset_to_defaults()
        self._finish_config_replace("settings.backup.reset_done_title", "settings.backup.reset_done_body")
