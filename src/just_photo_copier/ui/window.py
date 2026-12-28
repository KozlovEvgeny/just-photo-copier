"""Main Tkinter window for Just Photo Copier (modern redesigned UI)."""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import font as tkfont, ttk
from typing import Callable
from urllib.parse import urlparse
from urllib.request import url2pathname

from .. import APP_NAME, APP_REPO_URL, __version__
from ..config import AppConfig
from ..devices import discover_all_sources, format_bytes, format_eta, mount_block_device, mount_gvfs_uri
from ..history import HistoryDB
from ..i18n import tr
from ..importer import (
    ImportProgress,
    ImportSummary,
    mark_items_as_imported,
    run_import,
    unmark_items_as_imported,
)
from ..metadata import ExifToolSession
from ..models import MediaItem, MediaSource, MediaType, SourceType
from ..platform_utils import enable_windows_dpi_awareness, open_in_file_manager, set_windows_app_user_model_id
from ..scanner import scan_source
from ..templates import build_relative_subfolder, preview_destination, template_uses_label
from ..thumbnails import ThumbnailService, jpeg_bytes_to_tk_ppm
from ..updates import UpdateCheckResult, check_for_updates
from .dialogs import UpdateAvailableDialog, messagebox
from .help_dialog import HelpDialog
from .settings_dialog import SettingsDialog
from .theme import (
    PALETTE,
    ToolTip,
    WindowGeometryTracker,
    apply_saved_window_geometry,
    apply_theme,
    apply_window_maximized,
    apply_windows_titlebar_theme,
    apply_windows_window_icon,
    configure_hidpi,
    load_app_icons,
    load_windows_icon_path,
    mono_font,
    pick_directory,
    popup_context_menu,
    resolve_ctrl_shortcut_key,
    scale_px,
    ui_font,
)
from .widgets import (
    FilterChip,
    IconButton,
    SearchBar,
    ToggleSwitch,
    ellipsize_end,
    ellipsize_middle,
    make_icon,
)

_CARD_WIDTH = 172
_THUMB_W = 168
_THUMB_H = 114

_SIZE_THRESHOLDS: list[tuple[str, int]] = [
    ("any", 0),
    ("1mb", 1 * 1024 * 1024),
    ("5mb", 5 * 1024 * 1024),
    ("20mb", 20 * 1024 * 1024),
    ("100mb", 100 * 1024 * 1024),
]

_SORT_CODES: list[tuple[str, str]] = [
    ("date_desc", "main.search.sort_date_desc"),
    ("date_asc", "main.search.sort_date_asc"),
    ("name_asc", "main.search.sort_name_asc"),
    ("name_desc", "main.search.sort_name_desc"),
    ("size_desc", "main.search.sort_size_desc"),
    ("size_asc", "main.search.sort_size_asc"),
]


def _is_device_usb_access_missing(
    source: MediaSource,
    items: list[MediaItem],
    scan_meta: dict[str, object] | None = None,
) -> bool:
    """Detect a mounted phone/camera whose storage is inaccessible (e.g. USB 'File transfer' not enabled)."""
    if items:
        return False
    if source.source_type == SourceType.GVFS:
        if source.path is None or not source.path.exists():
            return True
        try:
            with os.scandir(source.path) as it:
                return next(it, None) is None
        except OSError:
            return True
    if source.source_type in (SourceType.WPD, SourceType.GPHOTO2):
        if scan_meta is not None and "has_storage" in scan_meta:
            return not bool(scan_meta["has_storage"])
        return True
    return False


class _CardRef:
    """Holds widget references for one thumbnail card in the grid."""

    def __init__(
        self,
        item: MediaItem,
        seq: int,
        frame: tk.Frame,
        thumb_box: tk.Frame,
        body_frame: tk.Frame,
        badges_row: tk.Frame,
        img_label: tk.Label,
        var: tk.BooleanVar,
        type_badge: tk.Label,
        type_tip: ToolTip,
        dup_badge: tk.Label,
        dup_tip: ToolTip,
        missing_badge: tk.Label,
        missing_tip: ToolTip,
        err_badge: tk.Label,
        err_tip: ToolTip,
        name_lbl: tk.Label,
        meta_lbl: tk.Label,
        subfolder_lbl: tk.Label,
        new_name_lbl: tk.Label,
        canvas_id: int = 0,
    ) -> None:
        self.item = item
        self.seq = seq
        self.frame = frame
        self.thumb_box = thumb_box
        self.body_frame = body_frame
        self.badges_row = badges_row
        self.img_label = img_label
        self.var = var
        self.type_badge = type_badge
        self.type_tip = type_tip
        self.dup_badge = dup_badge
        self.dup_tip = dup_tip
        self.missing_badge = missing_badge
        self.missing_tip = missing_tip
        self.err_badge = err_badge
        self.err_tip = err_tip
        self.name_lbl = name_lbl
        self.meta_lbl = meta_lbl
        self.subfolder_lbl = subfolder_lbl
        self.new_name_lbl = new_name_lbl
        self.canvas_id = canvas_id
        self._type_img: tk.PhotoImage | None = None
        self._dup_img: tk.PhotoImage | None = None
        self._missing_img: tk.PhotoImage | None = None
        self._err_img: tk.PhotoImage | None = None


class LabelPromptDialog(tk.Toplevel):
    """Modal prompt asking for custom {label} before copying files, with history autocomplete."""

    def __init__(
        self,
        *,
        parent: tk.Misc,
        config: AppConfig,
        sample_item: MediaItem,
        initial_label: str = "",
    ) -> None:
        super().__init__(parent)
        self.title(tr("label_dlg.title"))
        self.configure(background=PALETTE["bg"])
        self.resizable(False, False)
        apply_windows_titlebar_theme(self)
        self.transient(parent)
        self.after(20, self._safe_grab)

        self._config = config
        self._sample_item = sample_item
        self.result: str | None = None
        self._suppress_suggest = False

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(
            outer,
            text=tr("label_dlg.prompt"),
            font=ui_font(10, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            outer,
            text=tr("label_dlg.hint"),
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 10))

        self._label_var = tk.StringVar(value=initial_label)
        self._entry = ttk.Combobox(
            outer,
            textvariable=self._label_var,
            values=list(self._config.custom_label_history),
            width=44,
        )
        self._entry.pack(fill="x", pady=(0, 4))

        self._suggest_frame = ttk.Frame(outer)
        self._suggest_box = tk.Listbox(
            self._suggest_frame,
            height=4,
            activestyle="dotbox",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            selectbackground=PALETTE["accent"],
            selectforeground=PALETTE.get("accent_fg", "#ffffff"),
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            relief="flat",
            font=ui_font(9),
        )
        self._suggest_box.pack(fill="x", expand=True)
        self._suggest_box.bind("<ButtonRelease-1>", self._on_suggest_click)
        self._suggest_box.bind("<Return>", self._on_suggest_return)

        self._preview_var = tk.StringVar(value="")
        preview_box = tk.Frame(
            outer,
            background=PALETTE["surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(10),
            pady=scale_px(6),
        )
        preview_box.pack(fill="x", pady=(6, 14))
        self._preview_lbl = tk.Label(
            preview_box,
            textvariable=self._preview_var,
            background=PALETTE["surface_alt"],
            foreground=PALETTE["accent_text"],
            font=mono_font(9),
            anchor="w",
            wraplength=scale_px(440),
            justify="left",
        )
        self._preview_lbl.pack(fill="x")

        self._label_var.trace_add("write", lambda *_: self._on_label_edited())
        self._update_preview()

        btns = ttk.Frame(outer)
        btns.pack(fill="x")
        self._reset_btn = ttk.Button(
            btns,
            text=tr("label_dlg.reset_history"),
            state="normal" if self._config.custom_label_history else "disabled",
            command=self._on_reset_history,
        )
        self._reset_btn.pack(side="left")

        ttk.Button(btns, text=tr("common.cancel"), command=self._cancel).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text=tr("label_dlg.without_label"), command=self._skip_label).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text=tr("label_dlg.continue"), style="Accent.TButton", command=self._confirm).pack(side="right")

        self._entry.bind("<Down>", self._on_entry_down)
        self._entry.bind("<Return>", lambda _e: self._confirm())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self._entry.focus_set()
        self._entry.select_range(0, "end")

    def _safe_grab(self) -> None:
        try:
            if self.winfo_exists() and self.winfo_viewable():
                self.grab_set()
        except tk.TclError:
            pass

    def _filter_suggestions(self, query: str) -> list[str]:
        q = query.strip().casefold()
        if not q:
            return []
        prefixes: list[str] = []
        substrings: list[str] = []
        for item in self._config.custom_label_history:
            low = item.casefold()
            if low == q:
                continue
            if low.startswith(q):
                prefixes.append(item)
            elif q in low:
                substrings.append(item)
        return (prefixes + substrings)[:6]

    def _on_label_edited(self) -> None:
        self._update_preview()
        if self._suppress_suggest:
            return
        matches = self._filter_suggestions(self._label_var.get())
        self._suggest_box.delete(0, "end")
        if matches:
            for item in matches:
                self._suggest_box.insert("end", item)
            self._suggest_box.configure(height=min(5, len(matches)))
            if not self._suggest_frame.winfo_ismapped():
                self._suggest_frame.pack(fill="x", before=self._preview_lbl.master, pady=(0, 4))
        else:
            self._hide_suggestions()

    def _hide_suggestions(self) -> None:
        if self._suggest_frame.winfo_ismapped():
            self._suggest_frame.pack_forget()

    def _apply_suggestion(self, value: str) -> None:
        self._suppress_suggest = True
        try:
            self._label_var.set(value)
        finally:
            self._suppress_suggest = False
        self._hide_suggestions()
        self._entry.focus_set()
        self._entry.icursor("end")

    def _on_suggest_click(self, _event: tk.Event) -> None:
        sel = self._suggest_box.curselection()
        if sel:
            self._apply_suggestion(str(self._suggest_box.get(sel[0])))

    def _on_suggest_return(self, _event: tk.Event) -> str:
        sel = self._suggest_box.curselection()
        if sel:
            self._apply_suggestion(str(self._suggest_box.get(sel[0])))
        return "break"

    def _on_entry_down(self, _event: tk.Event) -> str | None:
        if self._suggest_frame.winfo_ismapped() and self._suggest_box.size() > 0:
            self._suggest_box.focus_set()
            self._suggest_box.selection_clear(0, "end")
            self._suggest_box.selection_set(0)
            self._suggest_box.activate(0)
            return "break"
        return None

    def _on_reset_history(self) -> None:
        confirmed = messagebox.askyesno(
            tr("label_dlg.confirm_reset_title"),
            tr("label_dlg.confirm_reset_body"),
            parent=self,
        )
        if not confirmed:
            return
        self._config.clear_custom_labels()
        self._config.save()
        self._entry.configure(values=[])
        self._reset_btn.configure(state="disabled")
        self._suppress_suggest = True
        try:
            self._label_var.set("")
        finally:
            self._suppress_suggest = False
        self._hide_suggestions()

    def _update_preview(self) -> None:
        dest = preview_destination(
            self._sample_item,
            self._config,
            seq=1,
            custom_label=self._label_var.get(),
        )
        self._preview_var.set(tr("label_dlg.preview", path=dest))

    def _confirm(self) -> None:
        self.result = self._label_var.get().strip()
        self.destroy()

    def _skip_label(self) -> None:
        self.result = ""
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


def _resolve_initial_folder_arg(raw_arg: str) -> Path | None:
    """Resolve a local path or file:// URI passed from a file manager (%f/%u)."""
    text = raw_arg.strip()
    if not text:
        return None
    if text.startswith("file://"):
        parsed = urlparse(text)
        raw_path = url2pathname(parsed.path)
        if parsed.netloc and not raw_path.startswith("//") and sys.platform == "win32":
            raw_path = f"//{parsed.netloc}{raw_path}"
        path = Path(raw_path).expanduser()
        return path.resolve() if path.is_dir() else None
    path = Path(text).expanduser()
    return path.resolve() if path.is_dir() else None


class MainWindow(tk.Tk):
    """Primary Tkinter application window with streamlined layout and live search filters."""

    def __init__(
        self,
        *,
        config: AppConfig,
        history: HistoryDB,
        exiftool: ExifToolSession,
        thumbs: ThumbnailService,
        initial_folder: str | None = None,
    ) -> None:
        if sys.platform == "win32":
            enable_windows_dpi_awareness()
            set_windows_app_user_model_id()
        super().__init__(className="just-photo-copier")
        self.title(APP_NAME)
        configure_hidpi(self)
        min_w = scale_px(960)
        min_h = scale_px(620)
        self.minsize(min_w, min_h)
        apply_saved_window_geometry(
            self,
            width=config.window_width,
            height=config.window_height,
            x=config.window_x,
            y=config.window_y,
            min_width=min_w,
            min_height=min_h,
            default_width=1200,
            default_height=760,
        )
        apply_theme(self, config.theme)
        self._card_width = scale_px(_CARD_WIDTH)
        self._card_height = scale_px(224)
        self._thumb_w = scale_px(_THUMB_W)
        self._thumb_h = scale_px(_THUMB_H)
        self._app_icons = load_app_icons()
        self._win_ico_path: Path | None = None
        win_ico_applied = False
        if sys.platform == "win32":
            ico_path = load_windows_icon_path()
            self._win_ico_path = ico_path
            if ico_path is not None:
                try:
                    self.iconbitmap(default=str(ico_path))
                    self.iconbitmap(str(ico_path))
                    win_ico_applied = True
                except tk.TclError:
                    win_ico_applied = False
        if not win_ico_applied and self._app_icons:
            self.iconphoto(True, *self._app_icons)

        self.config_obj = config
        self.history = history
        self.exiftool = exiftool
        self.thumbs = thumbs

        self._ui_queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._thumb_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="thumb")
        self._scan_cancel: threading.Event | None = None
        self._import_cancel: threading.Event | None = None
        self._scan_generation = 0
        self._grid_build_gen = 0
        self._viewport_after_id: str | None = None
        self._scroll_sync_after_id: str | None = None
        self._ui_queue_after_id: str | None = None
        self._poll_devices_after_id: str | None = None
        self._init_folder_after_id: str | None = None
        self._sash_arm_after_id: str | None = None
        self._is_busy = False
        self._closing = False
        self._help_dlg: HelpDialog | None = None
        self._settings_dlg: SettingsDialog | None = None
        self._update_dlg: UpdateAvailableDialog | None = None
        self._startup_update_after_id: str | None = None
        self._sash_ready = False
        self._sash_restored = False
        self._sash_save_after_id: str | None = None
        self._initial_sidebar_px = scale_px(248) if config.sidebar_width == 275 else config.sidebar_width
        self._no_devices_lbl: tk.Label | None = None

        self._sources: list[MediaSource] = []
        self._last_source_sig: list[tuple[str, bool]] = []
        self._active_source: MediaSource | None = None
        self._usb_access_missing: bool = False
        self._all_items: list[MediaItem] = []
        self._visible_items: list[MediaItem] = []
        self._focused_item: MediaItem | None = None
        self._selection_anchor: MediaItem | None = None

        self._cards: dict[str, _CardRef] = {}
        self._photo_images: dict[str, tk.PhotoImage] = {}
        self._thumb_requested: set[str] = set()
        self._current_cols = 4

        # Filter & search state
        self._filter_var = tk.StringVar(value="all")  # quick chip: all/new/photo/video/errors/missing
        self._search_var = tk.StringVar(value="")
        self._filters_drawer_open = False
        self._adv_type_var = tk.StringVar(value="")
        self._adv_status_var = tk.StringVar(value="")
        self._adv_ext_var = tk.StringVar(value="")
        self._adv_cam_var = tk.StringVar(value="")
        self._adv_size_var = tk.StringVar(value="")
        self._adv_date_from_var = tk.StringVar(value="")
        self._adv_date_to_var = tk.StringVar(value="")
        self._sort_var = tk.StringVar(value="")
        self._ext_values: list[str] = []
        self._cam_values: list[str] = []

        self._build_ui()
        self._geom_tracker = WindowGeometryTracker(
            self,
            read_saved=lambda: (
                self.config_obj.window_width,
                self.config_obj.window_height,
                self.config_obj.window_x,
                self.config_obj.window_y,
            ),
            write_saved=self._save_window_geometry,
            read_maximized=lambda: self.config_obj.window_maximized,
            write_maximized=self._save_window_maximized,
        )
        if config.window_maximized:
            self.after_idle(self._restore_window_maximized)
        if sys.platform == "win32" and self._win_ico_path is not None:
            self.after_idle(self._apply_windows_icon)
            self.bind("<Map>", lambda _e: self._apply_windows_icon(), add="+")
        self._refresh_sources()
        self._update_dest_summary()
        self._update_source_path_bar()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F1>", lambda _e: self._on_help_clicked())
        self.bind("<space>", self._on_space_pressed)
        self.bind("<Control-KeyPress>", self._on_ctrl_cmd_keypress)
        if sys.platform == "darwin":
            self.bind("<Command-KeyPress>", self._on_ctrl_cmd_keypress)

        self._ui_queue_after_id = self.after(40, self._drain_ui_queue)
        self._poll_devices_after_id = self.after(4000, self._poll_devices_timer)
        if config.check_updates_on_startup:
            self._startup_update_after_id = self.after(600, self._start_startup_update_check)

        if initial_folder:
            folder_path = _resolve_initial_folder_arg(initial_folder)
            if folder_path is not None:
                self._init_folder_after_id = self.after(80, lambda fp=str(folder_path): self._open_local_folder(fp))

    # ------------------------------------------------------------------ UI Layout

    def _build_ui(self) -> None:
        # Unified global bottom status bar spans full window width (pack bottom-first so it never clips)
        self._item_info_full = ""
        self._dest_preview_full = ""
        self._global_status_bar = tk.Frame(self, background=PALETTE["surface"])
        self._global_status_bar.pack(side="bottom", fill="x")

        self._global_status_sep = tk.Frame(self, height=1, background=PALETTE["border"])
        self._global_status_sep.pack(side="bottom", fill="x")

        self._paned = ttk.PanedWindow(self, orient="horizontal")
        self._paned.pack(fill="both", expand=True)

        self._sidebar = self._build_sidebar(self._paned)
        self._main_area = self._build_main_area(self._paned)
        self._paned.add(self._sidebar, weight=0)
        self._paned.add(self._main_area, weight=1)

        self._build_global_status_contents()

        self._paned.bind("<Configure>", self._on_paned_configure, add="+")
        self._paned.bind(
            "<ButtonRelease-1>",
            lambda _e: self._schedule_save_sidebar_width(delay_ms=20),
            add="+",
        )
        self._sidebar.bind("<Configure>", self._on_sidebar_configure, add="+")
        self._main_area.bind("<Configure>", self._sync_global_status_split, add="+")

    def _apply_windows_icon(self) -> None:
        if not self._closing and self.winfo_exists() and self._win_ico_path is not None:
            apply_windows_window_icon(self, self._win_ico_path)

    def _restore_window_maximized(self) -> None:
        if not self._closing and self.winfo_exists():
            apply_window_maximized(self)
            self._apply_windows_icon()

    def _save_window_geometry(self, w: int, h: int, x: int, y: int) -> None:
        self.config_obj.window_width = max(scale_px(960), int(w))
        self.config_obj.window_height = max(scale_px(620), int(h))
        self.config_obj.window_x = x
        self.config_obj.window_y = y
        self.config_obj.window_maximized = False
        self.config_obj.save()

    def _save_window_maximized(self, maximized: bool) -> None:
        self.config_obj.window_maximized = bool(maximized)
        self.config_obj.save()

    def _on_paned_configure(self, event: tk.Event) -> None:
        if self._closing or not self.winfo_exists() or event.widget is not self._paned:
            return
        if not self._sash_restored and event.width > scale_px(360):
            self._sash_restored = True
            self.after_idle(self._restore_sidebar_width)

    def _clamped_sidebar_width(self, requested: int, *, total_width: int) -> int:
        min_sb = scale_px(210)
        if total_width >= scale_px(520):
            return max(min_sb, min(int(requested), min(scale_px(460), total_width - scale_px(320))))
        return max(min_sb, int(requested))

    def _desired_sidebar_width(self) -> int:
        if self.config_obj.sidebar_width == 275:
            return scale_px(248)
        return max(scale_px(210), min(scale_px(460), self.config_obj.sidebar_width))

    def _restore_sidebar_width(self) -> None:
        if self._closing or not self.winfo_exists():
            return
        try:
            paned_w = self._paned.winfo_width()
            if paned_w <= scale_px(360):
                self._sash_restored = False
                return
            target = self._clamped_sidebar_width(self._desired_sidebar_width(), total_width=paned_w)
            self._initial_sidebar_px = target
            self._paned.sashpos(0, target)
            self._update_sidebar_wraplengths(sidebar_width=target)
            self.after_idle(self._sync_global_status_split)
        except tk.TclError:
            pass
        finally:
            if not self._closing and self.winfo_exists() and self._sash_restored:
                self._sash_arm_after_id = self.after(120, self._arm_sash_tracking)

    def _arm_sash_tracking(self) -> None:
        self._sash_arm_after_id = None
        if not self._closing and self.winfo_exists():
            self._sash_ready = True
            self._update_sidebar_wraplengths()
            self._sync_global_status_split()

    def _on_sidebar_configure(self, event: tk.Event) -> None:
        sb_w = getattr(event, "width", None)
        self._update_sidebar_wraplengths(sidebar_width=sb_w)
        self._sync_global_status_split()
        if self._sash_ready:
            self._schedule_save_sidebar_width()

    def _sync_global_status_split(self, _event: tk.Event | None = None) -> None:
        if self._closing or not self.winfo_exists():
            return
        try:
            left_w = 0
            if (
                hasattr(self, "_main_area")
                and self._main_area.winfo_exists()
                and self._main_area.winfo_ismapped()
                and self.winfo_ismapped()
            ):
                delta = int(self._main_area.winfo_rootx()) - int(self.winfo_rootx())
                if delta > scale_px(100):
                    left_w = delta
            if left_w <= 0:
                left_w = self._current_sidebar_width() or self._initial_sidebar_px
            if hasattr(self, "_global_status_left") and self._global_status_left.winfo_exists():
                if int(self._global_status_left.cget("width")) != left_w:
                    self._global_status_left.configure(width=left_w)
        except (tk.TclError, ValueError):
            pass

    def _update_sidebar_wraplengths(self, sidebar_width: int | None = None) -> None:
        if self._no_devices_lbl is not None and self._no_devices_lbl.winfo_exists():
            dev_w = self._devices_container.winfo_width()
            min_wrap = scale_px(140)
            if dev_w > scale_px(20):
                dev_wrap = max(min_wrap, dev_w - scale_px(12))
            else:
                sb_w = sidebar_width if sidebar_width and sidebar_width > scale_px(40) else self._desired_sidebar_width()
                dev_wrap = max(min_wrap, sb_w - scale_px(36))
            try:
                if int(self._no_devices_lbl.cget("wraplength")) != dev_wrap:
                    self._no_devices_lbl.configure(wraplength=dev_wrap)
            except (tk.TclError, ValueError):
                pass
        if hasattr(self, "_dest_photo_full"):
            self._fit_label_text(self._dest_photo_path_lbl, self._dest_photo_full, mode="middle")
        if hasattr(self, "_dest_video_full") and self._dest_video_row.winfo_ismapped():
            self._fit_label_text(self._dest_video_path_lbl, self._dest_video_full, mode="middle")

    def _current_sidebar_width(self) -> int | None:
        min_sb = scale_px(210)
        try:
            if self._paned.winfo_exists() and self._paned.winfo_width() > scale_px(360):
                sash = int(self._paned.sashpos(0))
                if sash >= min_sb:
                    return sash
            if self._sidebar.winfo_exists():
                sb_w = int(self._sidebar.winfo_width())
                if sb_w >= min_sb:
                    return sb_w
        except (tk.TclError, ValueError):
            pass
        return None

    def _schedule_save_sidebar_width(self, delay_ms: int = 250) -> None:
        if not self._sash_ready or self._closing or not self.winfo_exists():
            return
        if self._sash_save_after_id is not None:
            try:
                self.after_cancel(self._sash_save_after_id)
            except tk.TclError:
                pass
        try:
            self._sash_save_after_id = self.after(delay_ms, self._save_sidebar_width)
        except tk.TclError:
            self._sash_save_after_id = None

    def _save_sidebar_width(self) -> None:
        self._sash_save_after_id = None
        if self._closing or not self.winfo_exists():
            return
        cur = self._current_sidebar_width()
        if cur is not None and abs(cur - self._initial_sidebar_px) > 1 and cur != self.config_obj.sidebar_width:
            self.config_obj.sidebar_width = cur
            self._initial_sidebar_px = cur
            self.config_obj.save()

    # ------------------------------------------------------------------ Left Sidebar (Sources & Destination only)

    def _build_sidebar(self, parent: tk.Misc) -> tk.Frame:
        win_w = scale_px(1200) if self.config_obj.window_width == 1180 and self.config_obj.window_x is None else self.config_obj.window_width
        initial_w = self._clamped_sidebar_width(self._desired_sidebar_width(), total_width=win_w)
        self._initial_sidebar_px = initial_w

        sb = tk.Frame(parent, background=PALETTE["sidebar"], width=initial_w, padx=scale_px(12), pady=scale_px(12))
        sb.pack_propagate(False)

        # Header
        top = tk.Frame(sb, background=PALETTE["sidebar"])
        top.pack(fill="x", pady=(0, scale_px(14)))
        self._sb_top = top
        self._sb_title_lbl = tk.Label(
            top,
            text=tr("main.sidebar.title"),
            background=PALETTE["sidebar"],
            foreground=PALETTE["text"],
            font=ui_font(12, "bold"),
        )
        self._sb_title_lbl.pack(side="left")

        self._refresh_btn = IconButton(
            top,
            icon="refresh",
            variant="ghost",
            bg=PALETTE["sidebar"],
            padx=5,
            pady=4,
            icon_size=14,
            tooltip=tr("main.sidebar.refresh_tip"),
            command=self._refresh_sources,
        )
        self._refresh_btn.pack(side="right")

        # Devices & Cameras
        self._sb_devices_hdr = tk.Label(
            sb,
            text=tr("main.sidebar.devices_hdr"),
            background=PALETTE["sidebar"],
            foreground=PALETTE["muted"],
            font=ui_font(8, "bold"),
            anchor="w",
        )
        self._sb_devices_hdr.pack(fill="x", pady=(0, scale_px(6)))
        self._devices_container = tk.Frame(sb, background=PALETTE["sidebar"])
        self._devices_container.pack(fill="x", pady=(0, scale_px(16)))
        self._devices_container.bind("<Configure>", lambda _e: self._update_sidebar_wraplengths(), add="+")

        # Import Folders
        self._sb_folders_hdr = tk.Label(
            sb,
            text=tr("main.sidebar.folders_hdr"),
            background=PALETTE["sidebar"],
            foreground=PALETTE["muted"],
            font=ui_font(8, "bold"),
            anchor="w",
        )
        self._sb_folders_hdr.pack(fill="x", pady=(0, scale_px(6)))

        self._choose_import_btn = IconButton(
            sb,
            text=tr("main.sidebar.choose_folder"),
            icon="folder_plus",
            variant="surface",
            bg=PALETTE["sidebar"],
            padx=10,
            pady=6,
            bold=True,
            anchor="w",
            tooltip=tr("main.sidebar.choose_folder_tip"),
            command=self._choose_source_folder,
        )
        self._choose_import_btn.pack(fill="x", pady=(0, scale_px(8)))

        self._recent_container = tk.Frame(sb, background=PALETTE["sidebar"])
        self._recent_container.pack(fill="x", pady=(0, scale_px(8)))
        self._rebuild_recent_list()

        # Spacer pushing Destination cleanly to the bottom
        self._sb_spacer = tk.Frame(sb, background=PALETTE["sidebar"])
        self._sb_spacer.pack(fill="both", expand=True)

        # Dedicated Destination Path Card
        dest_hdr_row = tk.Frame(sb, background=PALETTE["sidebar"])
        dest_hdr_row.pack(fill="x", pady=(scale_px(8), scale_px(6)))
        self._dest_hdr_row = dest_hdr_row
        self._sb_dest_hdr = tk.Label(
            dest_hdr_row,
            text=tr("main.dest.label"),
            background=PALETTE["sidebar"],
            foreground=PALETTE["muted"],
            font=ui_font(8, "bold"),
            anchor="w",
        )
        self._sb_dest_hdr.pack(side="left")

        self._open_dest_btn = IconButton(
            dest_hdr_row,
            icon="open",
            variant="ghost",
            bg=PALETTE["sidebar"],
            padx=4,
            pady=2,
            icon_size=13,
            tooltip=tr("main.dest.open_tip"),
            command=self._on_open_dest_clicked,
        )
        self._open_dest_btn.pack(side="right")

        self._choose_dest_btn = IconButton(
            dest_hdr_row,
            icon="settings",
            variant="ghost",
            bg=PALETTE["sidebar"],
            padx=4,
            pady=2,
            icon_size=13,
            tooltip=tr("main.dest.change_tip"),
            command=lambda: self._on_settings_clicked(initial_page="folders"),
        )
        self._choose_dest_btn.pack(side="right", padx=(0, scale_px(2)))

        self._dest_card = tk.Frame(
            sb,
            background=PALETTE["surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(10),
            pady=scale_px(8),
            cursor="hand2",
        )
        self._dest_card.pack(fill="x")
        self._dest_card.bind("<Button-1>", lambda _e: self._on_settings_clicked(initial_page="folders"))

        # Photo destination row
        self._dest_photo_row = tk.Frame(self._dest_card, background=PALETTE["surface"], cursor="hand2")
        self._dest_photo_row.pack(fill="x")
        self._dest_photo_tag_box = tk.Frame(self._dest_photo_row, background=PALETTE["surface_alt"], cursor="hand2")
        self._dest_photo_tag_box.pack(side="left", padx=(0, scale_px(6)))
        self._dest_photo_tag = tk.Label(
            self._dest_photo_tag_box,
            text=tr("settings.dest.photo").rstrip(":"),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["muted"],
            font=ui_font(7, "bold"),
            anchor="center",
            padx=scale_px(5),
            pady=scale_px(1),
            cursor="hand2",
        )
        self._dest_photo_tag.pack(fill="both", expand=True)
        self._dest_photo_full = ""
        self._dest_video_full = ""
        self._dest_photo_path_lbl = tk.Label(
            self._dest_photo_row,
            text="",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=mono_font(8),
            anchor="w",
            width=1,
            cursor="hand2",
        )
        self._dest_photo_path_lbl.pack(side="left", fill="x", expand=True)
        self._dest_photo_path_lbl.bind(
            "<Configure>",
            lambda e: self._fit_label_text(self._dest_photo_path_lbl, self._dest_photo_full, e.width, mode="middle"),
            add="+",
        )

        # Video destination row (shown only when separate_video_dir is enabled)
        self._dest_video_row = tk.Frame(self._dest_card, background=PALETTE["surface"], cursor="hand2")
        self._dest_video_tag_box = tk.Frame(self._dest_video_row, background=PALETTE["surface_alt"], cursor="hand2")
        self._dest_video_tag_box.pack(side="left", padx=(0, scale_px(6)))
        self._dest_video_tag = tk.Label(
            self._dest_video_tag_box,
            text=tr("settings.dest.video").rstrip(":"),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["muted"],
            font=ui_font(7, "bold"),
            anchor="center",
            padx=scale_px(5),
            pady=scale_px(1),
            cursor="hand2",
        )
        self._dest_video_tag.pack(fill="both", expand=True)
        tag_w = max(self._dest_photo_tag.winfo_reqwidth(), self._dest_video_tag.winfo_reqwidth())
        tag_h = max(self._dest_photo_tag.winfo_reqheight(), self._dest_video_tag.winfo_reqheight())
        for box in (self._dest_photo_tag_box, self._dest_video_tag_box):
            box.configure(width=tag_w, height=tag_h)
            box.pack_propagate(False)
        self._dest_video_path_lbl = tk.Label(
            self._dest_video_row,
            text="",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=mono_font(8),
            anchor="w",
            width=1,
            cursor="hand2",
        )
        self._dest_video_path_lbl.pack(side="left", fill="x", expand=True)
        self._dest_video_path_lbl.bind(
            "<Configure>",
            lambda e: self._fit_label_text(self._dest_video_path_lbl, self._dest_video_full, e.width, mode="middle"),
            add="+",
        )

        for w in (
            self._dest_photo_row,
            self._dest_photo_tag_box,
            self._dest_photo_tag,
            self._dest_photo_path_lbl,
            self._dest_video_row,
            self._dest_video_tag_box,
            self._dest_video_tag,
            self._dest_video_path_lbl,
        ):
            w.bind("<Button-1>", lambda _e: self._on_settings_clicked(initial_page="folders"))
        self._dest_tip = ToolTip(self._dest_card, "")

        return sb

    # ------------------------------------------------------------------ Main Area

    def _build_main_area(self, parent: tk.Misc) -> tk.Frame:
        main = tk.Frame(parent, background=PALETTE["bg"])

        # ---------------- Row 1: Dedicated Source Path Bar + Mark / Unmark / Import Actions
        self._top_bar = tk.Frame(
            main,
            background=PALETTE["surface"],
            padx=scale_px(12),
            pady=scale_px(7),
        )
        self._top_bar.pack(fill="x")

        # Pack right-side action buttons FIRST so they never clip against long source paths
        top_actions = tk.Frame(self._top_bar, background=PALETTE["surface"])
        top_actions.pack(side="right")
        self._top_action_col = top_actions

        self._mark_dup_btn = IconButton(
            top_actions,
            icon=("import", "checkbox_checked"),
            variant="accent",
            bg=PALETTE["surface"],
            padx=14,
            pady=6,
            icon_size=14,
            bold=True,
            tooltip=tr("main.action.mark_downloaded_tip"),
            command=self._on_mark_downloaded_clicked,
        )
        self._mark_dup_btn.set_disabled(True)
        self._mark_dup_btn.pack(side="left", fill="y", padx=(0, scale_px(6)))

        self._unmark_dup_btn = IconButton(
            top_actions,
            icon=("import", "checkbox_empty"),
            variant="accent",
            bg=PALETTE["surface"],
            padx=14,
            pady=6,
            icon_size=14,
            bold=True,
            tooltip=tr("main.action.unmark_downloaded_tip"),
            command=self._on_unmark_downloaded_clicked,
        )
        self._unmark_dup_btn.set_disabled(True)
        self._unmark_dup_btn.pack(side="left", fill="y", padx=(0, scale_px(8)))

        self._import_btn = IconButton(
            top_actions,
            text=tr("main.action.import"),
            icon="import",
            variant="accent",
            bg=PALETTE["surface"],
            padx=14,
            pady=6,
            bold=True,
            tooltip=tr("main.action.import_tip"),
            command=self._on_import_clicked,
        )
        self._import_btn.set_disabled(True)
        self._import_btn.pack(side="left", fill="y")

        self._help_btn = IconButton(
            top_actions,
            icon="help",
            variant="ghost",
            bg=PALETTE["surface"],
            padx=6,
            pady=4,
            icon_size=15,
            tooltip=tr("main.help.tip"),
            command=self._on_help_clicked,
        )
        self._help_btn.pack(side="left", padx=(scale_px(6), 0))

        # Dedicated Source Path Pill fills remaining width on the left
        self._source_pill = tk.Frame(
            self._top_bar,
            background=PALETTE["surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(8),
            pady=scale_px(4),
        )
        self._source_pill.pack(side="left", fill="x", expand=True, padx=(0, scale_px(10)))

        # Pack pill icons right-first so copy/open buttons never clip
        self._source_open_btn = IconButton(
            self._source_pill,
            icon="open",
            variant="ghost",
            bg=PALETTE["surface_alt"],
            padx=4,
            pady=2,
            icon_size=12,
            tooltip=tr("main.source.open_path_tip"),
            command=self._on_open_source_clicked,
        )
        self._source_open_btn.pack(side="right")

        self._source_copy_btn = IconButton(
            self._source_pill,
            icon="copy",
            variant="ghost",
            bg=PALETTE["surface_alt"],
            padx=4,
            pady=2,
            icon_size=12,
            tooltip=tr("main.source.copy_path_tip"),
            command=self._on_copy_source_path_clicked,
        )
        self._source_copy_btn.pack(side="right", padx=(scale_px(4), scale_px(2)))

        self._source_icon_lbl = tk.Label(self._source_pill, background=PALETTE["surface_alt"], borderwidth=0)
        self._source_icon_lbl.pack(side="left", padx=(0, scale_px(6)))

        self._source_name_lbl = tk.Label(
            self._source_pill,
            text="",
            background=PALETTE["surface_alt"],
            foreground=PALETTE["text"],
            font=ui_font(9, "bold"),
        )
        self._source_name_lbl.pack(side="left")

        self._source_sep_lbl = tk.Label(
            self._source_pill,
            text="|",
            background=PALETTE["surface_alt"],
            foreground=PALETTE["border_strong"],
            font=ui_font(9),
        )
        self._source_sep_lbl.pack(side="left", padx=scale_px(6))

        self._source_path_lbl = tk.Label(
            self._source_pill,
            text=tr("main.source.select_prompt"),
            background=PALETTE["surface_alt"],
            foreground=PALETTE["muted"],
            font=mono_font(8),
            anchor="w",
            width=1,
        )
        self._source_path_lbl.pack(side="left", fill="x", expand=True)
        self._source_path_tip = ToolTip(self._source_pill, tr("main.source.select_prompt"))
        self._source_path_full = ""
        self._dest_preview_full = ""
        self._source_path_lbl.bind("<Configure>", lambda e: self._fit_source_path(e.width), add="+")

        self._top_sep1 = tk.Frame(main, height=1, background=PALETTE["border"])
        self._top_sep1.pack(fill="x")

        # ---------------- Row 2: Dedicated Search Bar + Filters Toggle + Sort
        self._search_row = tk.Frame(
            main,
            background=PALETTE["surface"],
            padx=scale_px(12),
            pady=scale_px(7),
        )
        self._search_row.pack(fill="x")

        self._search_bar = SearchBar(
            self._search_row,
            variable=self._search_var,
            placeholder=tr("main.search.placeholder"),
            on_search=self._apply_filters,
            debounce_ms=150,
            tooltip=tr("main.search.input_tip"),
            clear_tooltip=tr("main.search.clear_tip"),
        )
        self._search_bar.pack(side="left", fill="x", expand=True, padx=(0, scale_px(8)))

        self._filters_toggle_btn = IconButton(
            self._search_row,
            text=tr("main.search.filters_btn"),
            icon="filter",
            variant="surface",
            bg=PALETTE["surface"],
            padx=10,
            pady=5,
            tooltip=tr("main.search.filters_tip"),
            command=self._toggle_filters_drawer,
        )
        self._filters_toggle_btn.pack(side="left", padx=(0, scale_px(10)))

        self._sort_lbl = tk.Label(
            self._search_row,
            background=PALETTE["surface"],
            borderwidth=0,
        )
        self._sort_lbl.pack(side="left", padx=(0, scale_px(6)))
        ToolTip(self._sort_lbl, tr("main.search.sort_tip"))

        self._sort_labels = [tr(key) for _, key in _SORT_CODES]
        self._sort_var.set(self._sort_labels[0])
        self._sort_combo = ttk.Combobox(
            self._search_row,
            textvariable=self._sort_var,
            values=self._sort_labels,
            state="readonly",
            width=17,
        )
        self._sort_combo.pack(side="left")
        self._sort_combo.bind("<<ComboboxSelected>>", self._on_sort_combo_selected)
        ToolTip(self._sort_combo, tr("main.search.sort_tip"))

        self._settings_btn = IconButton(
            self._search_row,
            icon="settings",
            variant="ghost",
            bg=PALETTE["surface"],
            padx=6,
            pady=4,
            icon_size=15,
            tooltip=tr("main.settings.tip"),
            command=self._on_settings_clicked,
        )
        self._settings_btn.pack(side="left", padx=(scale_px(6), 0))

        # ---------------- Collapsible Advanced Filters Drawer
        self._filters_drawer = tk.Frame(
            main,
            background=PALETTE["surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=0,
            padx=scale_px(12),
            pady=scale_px(8),
        )
        self._build_filters_drawer()

        # ---------------- Row 3: Quick Filter Chips (left) & Selection Actions (right)
        self._chips_row = tk.Frame(
            main,
            background=PALETTE["bg"],
            padx=scale_px(12),
            pady=scale_px(7),
        )
        self._chips_row.pack(fill="x")

        self._chips_left = tk.Frame(self._chips_row, background=PALETTE["bg"])
        self._chips_left.pack(side="left")

        self._filter_chips: dict[str, FilterChip] = {}
        chip_defs = [
            ("all", tr("main.filter.all"), "default", tr("main.filter.all_tip")),
            ("new", tr("main.filter.new"), "default", tr("main.filter.new_tip")),
            ("photo", tr("main.filter.photo"), "default", tr("main.filter.photo_tip")),
            ("video", tr("main.filter.video"), "default", tr("main.filter.video_tip")),
            ("errors", tr("main.action.errors"), "danger", tr("main.filter.errors_tip")),
            ("missing", tr("main.filter.missing"), "warning", tr("main.filter.missing_tip")),
        ]
        for key, label, tone, tip in chip_defs:
            chip = FilterChip(
                self._chips_left,
                text=label,
                count=0,
                active=(key == "all"),
                tone=tone,
                tooltip=tip,
                command=lambda k=key: self._on_chip_selected(k),
            )
            chip.pack(side="left", padx=(0, scale_px(5)))
            self._filter_chips[key] = chip

        self._select_right = tk.Frame(self._chips_row, background=PALETTE["bg"])
        self._select_right.pack(side="right")

        # Keep Select combobox right-aligned directly below Sort combobox (matching Settings icon column)
        self._select_right_spacer = tk.Frame(
            self._select_right,
            background=PALETTE["bg"],
            width=self._settings_btn.winfo_reqwidth(),
            height=1,
        )
        self._select_right_spacer.pack(side="right", padx=(scale_px(6), 0))
        self._settings_btn.bind("<Configure>", self._sync_select_right_spacer, add="+")

        self._select_icon_lbl = tk.Label(
            self._select_right,
            background=PALETTE["bg"],
            borderwidth=0,
        )
        self._select_icon_lbl.pack(side="left", padx=(0, scale_px(6)))
        ToolTip(self._select_icon_lbl, tr("main.select.dropdown_tip"))

        self._select_modes = ("all", "new", "missing", "errors", "none")
        self._select_var = tk.StringVar(value=tr("main.select.dropdown"))
        self._select_combo = ttk.Combobox(
            self._select_right,
            textvariable=self._select_var,
            values=[
                tr("main.action.all"),
                tr("main.action.new"),
                tr("main.action.missing"),
                tr("main.select.errors"),
                tr("main.action.none"),
            ],
            state="readonly",
            width=17,
        )
        self._select_combo.pack(side="left")
        self._select_combo.bind("<<ComboboxSelected>>", self._on_select_combo_chosen)
        ToolTip(self._select_combo, tr("main.select.dropdown_tip"))

        self._select_errors_btn = IconButton(
            self._select_right,
            text=tr("main.action.errors"),
            variant="ghost",
            bg=PALETTE["bg"],
            padx=7,
            pady=2,
            font_size=8,
            tooltip=tr("main.action.errors_tip"),
            command=lambda: self._set_selection_mode("errors"),
        )

        # ---------------- Center Grid Viewport
        self._center_frame = tk.Frame(main, background=PALETTE["bg"])
        self._center_frame.pack(fill="both", expand=True)

        self._empty_frame = tk.Frame(self._center_frame, background=PALETTE["bg"])
        self._empty_title_var = tk.StringVar(value=tr("main.empty.no_source_title"))
        self._empty_desc_var = tk.StringVar(value=tr("main.empty.no_source_subtitle"))
        inner_empty = tk.Frame(self._empty_frame, background=PALETTE["bg"])
        inner_empty.place(relx=0.5, rely=0.45, anchor="center")
        self._inner_empty = inner_empty
        self._empty_icon_lbl = tk.Label(inner_empty, background=PALETTE["bg"], borderwidth=0)
        self._empty_icon_lbl.pack(pady=(0, scale_px(10)))
        self._empty_title_lbl = tk.Label(
            inner_empty,
            textvariable=self._empty_title_var,
            background=PALETTE["bg"],
            foreground=PALETTE["text"],
            font=ui_font(15, "bold"),
        )
        self._empty_title_lbl.pack(pady=(0, scale_px(6)))
        self._empty_desc_lbl = tk.Label(
            inner_empty,
            textvariable=self._empty_desc_var,
            background=PALETTE["bg"],
            foreground=PALETTE["muted"],
            font=ui_font(10),
            wraplength=scale_px(420),
            justify="center",
        )
        self._empty_desc_lbl.pack(pady=(0, scale_px(16)))
        self._empty_open_btn = IconButton(
            inner_empty,
            text=tr("main.sidebar.choose_folder"),
            icon="folder_plus",
            variant="accent",
            bg=PALETTE["bg"],
            padx=16,
            pady=8,
            bold=True,
            tooltip=tr("main.sidebar.choose_folder_tip"),
            command=self._choose_source_folder,
        )
        self._empty_open_btn.pack()

        self._grid_container = tk.Frame(self._center_frame, background=PALETTE["bg"])
        self._canvas = tk.Canvas(self._grid_container, background=PALETTE["bg"], highlightthickness=0, bd=0)
        self._vscroll = ttk.Scrollbar(self._grid_container, orient="vertical", command=self._on_vscroll)
        self._canvas.configure(yscrollcommand=self._on_canvas_yscroll)
        self._vscroll.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self._canvas.bind("<Configure>", self._on_canvas_resize)
        self._canvas.bind("<Button-1>", lambda _e: self._focus_file_list(), add="+")
        self._bind_mousewheel(self._canvas)

        self._show_empty_state(
            tr("main.empty.no_source_title"),
            tr("main.empty.no_source_subtitle"),
        )

        self._refresh_toolbar_icons()
        self._refresh_empty_icon()
        return main

    def _refresh_toolbar_icons(self) -> None:
        self._sort_icon_img = make_icon("sort", PALETTE["muted"], size=15, bg=PALETTE["surface"])
        self._sort_lbl.configure(image=self._sort_icon_img, text="", background=PALETTE["surface"])
        self._select_icon_img = make_icon("checkbox_checked", PALETTE["muted"], size=15, bg=PALETTE["bg"])
        self._select_icon_lbl.configure(image=self._select_icon_img, text="", background=PALETTE["bg"])

    # ------------------------------------------------------------------ Unified Bottom Status Bar

    def _build_global_status_contents(self) -> None:
        # Left zone under the sidebar (tracks paned sash X position)
        self._global_status_left = tk.Frame(
            self._global_status_bar,
            background=PALETTE["surface"],
            width=self._initial_sidebar_px,
            padx=scale_px(12),
            pady=scale_px(7),
        )
        self._global_status_left.pack(side="left", fill="y")
        self._global_status_left.pack_propagate(False)

        self._version_lbl = tk.Label(
            self._global_status_left,
            text=f"{APP_NAME} {__version__}",
            background=PALETTE["surface"],
            foreground=PALETTE["muted"],
            font=ui_font(9),
            anchor="w",
        )
        self._version_lbl.pack(side="left", fill="x", expand=True)

        # Right zone starting at the sidebar/main-area divider
        self._global_status_right = tk.Frame(
            self._global_status_bar,
            background=PALETTE["surface"],
            padx=scale_px(12),
            pady=scale_px(7),
        )
        self._global_status_right.pack(side="left", fill="both", expand=True)
        self._status_bar = self._global_status_right

        self._status_idle_frame = tk.Frame(self._global_status_right, background=PALETTE["surface"])
        self._status_idle_frame.pack(fill="x")

        # Left-aligned action buttons right next to the panel divider
        action_col = tk.Frame(self._status_idle_frame, background=PALETTE["surface"])
        action_col.pack(side="left")
        self._action_col = action_col

        self._selected_stats_var = tk.StringVar(value=tr("main.stats.selected_zero"))
        self._stats_var = tk.StringVar(value=tr("main.stats.totals", total=0, new=0))

        self._sum_pill = tk.Frame(
            action_col,
            background=PALETTE["surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=scale_px(8),
            pady=scale_px(3),
        )
        self._sum_pill.pack(side="left", padx=(0, scale_px(8)))
        self._sum_sel_lbl = tk.Label(
            self._sum_pill,
            textvariable=self._selected_stats_var,
            background=PALETTE["surface_alt"],
            foreground=PALETTE["text"],
            font=ui_font(8, "bold"),
        )
        self._sum_sel_lbl.pack(side="left")
        self._sum_tip = ToolTip(self._sum_pill, self._stats_var.get())

        # Right side of status bar: focused file details + destination output path preview
        info_col = tk.Frame(self._status_idle_frame, background=PALETTE["surface"])
        info_col.pack(side="left", fill="x", expand=True, padx=(scale_px(12), 0))
        self._info_col = info_col

        self._item_info_var = tk.StringVar(value=tr("main.card.hint_default"))
        self._dest_preview_var = tk.StringVar(value="")

        self._item_info_lbl = tk.Label(
            info_col,
            textvariable=self._item_info_var,
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=ui_font(9),
            anchor="e",
            justify="right",
            width=1,
        )
        self._item_info_lbl.pack(fill="x")
        self._item_info_tip = ToolTip(self._item_info_lbl, tr("main.card.hint_default"))
        self._item_info_lbl.bind("<Configure>", lambda e: self._fit_item_info_label(e.width), add="+")

        self._dest_preview_lbl = tk.Label(
            info_col,
            textvariable=self._dest_preview_var,
            background=PALETTE["surface"],
            foreground=PALETTE["muted"],
            font=mono_font(8),
            anchor="e",
            justify="right",
            width=1,
        )
        self._dest_preview_tip = ToolTip(self._dest_preview_lbl, "")
        self._dest_preview_lbl.bind("<Configure>", lambda e: self._fit_dest_preview_label(e.width), add="+")

        # Busy progress bar frame (swaps in during scan/import)
        self._status_busy_frame = tk.Frame(self._global_status_right, background=PALETTE["surface"])
        self._progress_text_var = tk.StringVar(value="")
        self._cancel_op_btn = IconButton(
            self._status_busy_frame,
            text=tr("common.cancel"),
            variant="danger",
            bg=PALETTE["surface"],
            padx=12,
            pady=5,
            bold=True,
            tooltip=tr("main.action.cancel_tip"),
            command=self._on_cancel_op_clicked,
        )
        self._cancel_op_btn.pack(side="right", padx=(scale_px(10), 0))
        progress_col = tk.Frame(self._status_busy_frame, background=PALETTE["surface"])
        progress_col.pack(side="left", fill="x", expand=True)
        self._progress_col = progress_col
        self._progress_bar = ttk.Progressbar(progress_col, mode="determinate", maximum=100)
        self._progress_bar.pack(fill="x", pady=(0, scale_px(4)))
        self._progress_lbl = tk.Label(
            progress_col,
            textvariable=self._progress_text_var,
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=ui_font(9),
            anchor="w",
        )
        self._progress_lbl.pack(fill="x")

    # ------------------------------------------------------------------ Advanced Search Filters Drawer

    def _build_filters_drawer(self) -> None:
        self._drawer_labels: list[tk.Label] = []
        self._drawer_rows: list[tk.Frame] = []
        self._drawer_btns: list[IconButton] = []

        r1 = tk.Frame(self._filters_drawer, background=PALETTE["surface_alt"])
        r1.pack(fill="x", pady=(0, scale_px(6)))
        self._drawer_rows.append(r1)

        def _mk_lbl(parent: tk.Misc, text: str) -> tk.Label:
            l = tk.Label(parent, text=text, background=PALETTE["surface_alt"], foreground=PALETTE["muted"], font=ui_font(8, "bold"))
            l.pack(side="left", padx=(0, scale_px(5)))
            self._drawer_labels.append(l)
            return l

        # Media type filter
        _mk_lbl(r1, tr("main.search.filter_type"))
        self._adv_type_codes = ["all", "photo", "raw", "video", "pair"]
        self._adv_type_labels = [
            tr("main.search.filter_any"),
            tr("main.search.type_photo"),
            tr("main.search.type_raw"),
            tr("main.search.type_video"),
            tr("main.search.type_pair"),
        ]
        self._adv_type_var.set(self._adv_type_labels[0])
        self._adv_type_combo = ttk.Combobox(r1, textvariable=self._adv_type_var, values=self._adv_type_labels, state="readonly", width=11)
        self._adv_type_combo.pack(side="left", padx=(0, scale_px(12)))
        self._adv_type_combo.bind("<<ComboboxSelected>>", self._on_adv_combo_selected)
        ToolTip(self._adv_type_combo, tr("main.search.filter_type_tip"))

        # Status filter
        _mk_lbl(r1, tr("main.search.filter_status"))
        self._adv_status_codes = ["all", "new", "downloaded", "failed", "missing"]
        self._adv_status_labels = [
            tr("main.search.filter_any"),
            tr("main.search.status_new"),
            tr("main.search.status_downloaded"),
            tr("main.search.status_failed"),
            tr("main.search.status_missing"),
        ]
        self._adv_status_var.set(self._adv_status_labels[0])
        self._adv_status_combo = ttk.Combobox(r1, textvariable=self._adv_status_var, values=self._adv_status_labels, state="readonly", width=12)
        self._adv_status_combo.pack(side="left", padx=(0, scale_px(12)))
        self._adv_status_combo.bind("<<ComboboxSelected>>", self._on_adv_combo_selected)
        ToolTip(self._adv_status_combo, tr("main.search.filter_status_tip"))

        # Extension / Format filter
        _mk_lbl(r1, tr("main.search.filter_format"))
        self._adv_ext_var.set(tr("main.search.all_formats"))
        self._adv_ext_combo = ttk.Combobox(r1, textvariable=self._adv_ext_var, values=[tr("main.search.all_formats")], state="readonly", width=12)
        self._adv_ext_combo.pack(side="left", padx=(0, scale_px(12)))
        self._adv_ext_combo.bind("<<ComboboxSelected>>", self._on_adv_combo_selected)
        ToolTip(self._adv_ext_combo, tr("main.search.filter_format_tip"))

        # Camera model filter
        _mk_lbl(r1, tr("main.search.filter_camera"))
        self._adv_cam_var.set(tr("main.search.all_cameras"))
        self._adv_cam_combo = ttk.Combobox(r1, textvariable=self._adv_cam_var, values=[tr("main.search.all_cameras")], state="readonly", width=16)
        self._adv_cam_combo.pack(side="left")
        self._adv_cam_combo.bind("<<ComboboxSelected>>", self._on_adv_combo_selected)
        ToolTip(self._adv_cam_combo, tr("main.search.filter_camera_tip"))

        # Row 2: Date range, quick presets, Min size, Reset
        r2 = tk.Frame(self._filters_drawer, background=PALETTE["surface_alt"])
        r2.pack(fill="x")
        self._drawer_rows.append(r2)

        _mk_lbl(r2, tr("main.search.filter_date_from"))
        self._date_from_entry = ttk.Entry(r2, textvariable=self._adv_date_from_var, width=11)
        self._date_from_entry.pack(side="left", padx=(0, scale_px(8)))
        self._date_from_entry.bind("<Return>", lambda _e: self._on_adv_filter_changed())
        self._date_from_entry.bind("<FocusOut>", lambda _e: self._on_adv_filter_changed())
        ToolTip(self._date_from_entry, tr("main.search.filter_date_from_tip"))

        _mk_lbl(r2, tr("main.search.filter_date_to"))
        self._date_to_entry = ttk.Entry(r2, textvariable=self._adv_date_to_var, width=11)
        self._date_to_entry.pack(side="left", padx=(0, scale_px(8)))
        self._date_to_entry.bind("<Return>", lambda _e: self._on_adv_filter_changed())
        self._date_to_entry.bind("<FocusOut>", lambda _e: self._on_adv_filter_changed())
        ToolTip(self._date_to_entry, tr("main.search.filter_date_to_tip"))

        for label, days in (
            (tr("main.search.date_today"), 0),
            (tr("main.search.date_7d"), 7),
            (tr("main.search.date_30d"), 30),
        ):
            b = IconButton(
                r2,
                text=label,
                variant="surface",
                bg=PALETTE["surface_alt"],
                padx=7,
                pady=2,
                font_size=8,
                tooltip=tr("main.search.date_quick_tip"),
                command=lambda d=days: self._set_quick_date_range(d),
            )
            b.pack(side="left", padx=(0, scale_px(4)))
            self._drawer_btns.append(b)

        spacer = tk.Frame(r2, width=scale_px(12), background=PALETTE["surface_alt"])
        spacer.pack(side="left")
        self._drawer_rows.append(spacer)

        _mk_lbl(r2, tr("main.search.filter_size"))
        self._adv_size_labels = [
            tr("main.search.filter_any"),
            "> 1 MB",
            "> 5 MB",
            "> 20 MB",
            "> 100 MB",
        ]
        self._adv_size_var.set(self._adv_size_labels[0])
        self._adv_size_combo = ttk.Combobox(r2, textvariable=self._adv_size_var, values=self._adv_size_labels, state="readonly", width=10)
        self._adv_size_combo.pack(side="left")
        self._adv_size_combo.bind("<<ComboboxSelected>>", self._on_adv_combo_selected)
        ToolTip(self._adv_size_combo, tr("main.search.filter_size_tip"))

        self._reset_filters_btn = IconButton(
            r2,
            text=tr("main.search.reset_filters"),
            icon="clear",
            variant="ghost",
            bg=PALETTE["surface_alt"],
            padx=8,
            pady=3,
            icon_size=11,
            font_size=8,
            tooltip=tr("main.search.reset_filters_tip"),
            command=self._reset_all_filters,
        )
        self._reset_filters_btn.pack(side="right")
        self._drawer_btns.append(self._reset_filters_btn)

    def _toggle_filters_drawer(self) -> None:
        self._filters_drawer_open = not self._filters_drawer_open
        if self._filters_drawer_open:
            self._filters_drawer.pack(fill="x", after=self._search_row)
        else:
            self._filters_drawer.pack_forget()
        self._sync_filter_button_badge()

    def _set_quick_date_range(self, days: int) -> None:
        today = datetime.now().date()
        start = today - timedelta(days=days)
        self._adv_date_from_var.set(start.strftime("%Y-%m-%d"))
        self._adv_date_to_var.set(today.strftime("%Y-%m-%d"))
        self._on_adv_filter_changed()

    def _count_active_advanced_filters(self) -> int:
        count = 0
        if self._adv_type_combo.current() > 0:
            count += 1
        if self._adv_status_combo.current() > 0:
            count += 1
        if self._adv_ext_combo.current() > 0:
            count += 1
        if self._adv_cam_combo.current() > 0:
            count += 1
        if self._adv_size_combo.current() > 0:
            count += 1
        if self._adv_date_from_var.get().strip():
            count += 1
        if self._adv_date_to_var.get().strip():
            count += 1
        return count

    def _sync_filter_button_badge(self) -> None:
        n = self._count_active_advanced_filters()
        if n > 0:
            self._filters_toggle_btn.set_text(tr("main.search.filters_active", count=n))
        else:
            self._filters_toggle_btn.set_text(tr("main.search.filters_btn"))
        self._filters_toggle_btn.set_active(self._filters_drawer_open or n > 0)

    def _on_adv_filter_changed(self) -> None:
        self._sync_filter_button_badge()
        self._apply_filters()

    def _on_adv_combo_selected(self, _event: tk.Event | None = None) -> None:
        self._on_adv_filter_changed()
        self._focus_file_list()

    def _on_sort_combo_selected(self, _event: tk.Event | None = None) -> None:
        self._apply_filters()
        self._focus_file_list()

    def _sync_select_right_spacer(self, event: tk.Event | None = None) -> None:
        w = int(getattr(event, "width", 0) or 0) if event is not None else 0
        if w <= 1:
            w = self._settings_btn.winfo_reqwidth()
        if w > 1 and self._select_right_spacer.winfo_exists():
            self._select_right_spacer.configure(width=w)

    def _clear_filter_controls(self) -> None:
        self._search_var.set("")
        self._search_bar._cancel_debounce()
        self._filter_var.set("all")
        self._adv_type_combo.current(0)
        self._adv_status_combo.current(0)
        self._adv_ext_combo.current(0)
        self._adv_cam_combo.current(0)
        self._adv_size_combo.current(0)
        self._adv_date_from_var.set("")
        self._adv_date_to_var.set("")
        self._sort_combo.current(0)
        self._sync_filter_button_badge()

    def _reset_all_filters(self) -> None:
        self._clear_filter_controls()
        self._apply_filters()

    def _refresh_dynamic_filter_options(self) -> None:
        exts = sorted({it.ext.upper() for it in self._all_items if it.ext})
        self._ext_values = exts
        cur_ext = self._adv_ext_var.get()
        ext_opts = [tr("main.search.all_formats")] + exts
        self._adv_ext_combo.configure(values=ext_opts)
        if cur_ext in ext_opts:
            self._adv_ext_var.set(cur_ext)
        else:
            self._adv_ext_combo.current(0)

        cams = sorted({it.camera_model.strip() for it in self._all_items if it.camera_model.strip()})
        self._cam_values = cams
        cur_cam = self._adv_cam_var.get()
        cam_opts = [tr("main.search.all_cameras")] + cams
        self._adv_cam_combo.configure(values=cam_opts)
        if cur_cam in cam_opts:
            self._adv_cam_var.set(cur_cam)
        else:
            self._adv_cam_combo.current(0)

    def _on_chip_selected(self, key: str) -> None:
        self._filter_var.set(key)
        self._apply_filters()
        self._focus_file_list()

    def _focus_file_list(self) -> None:
        target = self._canvas if self._canvas.winfo_ismapped() else self
        try:
            target.focus_set()
        except tk.TclError:
            pass

    @staticmethod
    def _is_text_input_widget(widget: object) -> bool:
        if isinstance(widget, ttk.Combobox):
            try:
                return not bool(widget.instate(["readonly"]))
            except tk.TclError:
                return False
        return isinstance(widget, (tk.Entry, ttk.Entry, tk.Text))

    def _on_focus_search(self, _event: tk.Event) -> str:
        self._search_bar.focus_input()
        return "break"

    # ------------------------------------------------------------------ Source Path Bar Actions

    def _fit_label_text(
        self,
        label: tk.Label,
        full_text: str,
        px_width: int | None = None,
        *,
        mode: str = "middle",
    ) -> None:
        if not label.winfo_exists():
            return
        if not full_text:
            label.configure(text="")
            return
        w = px_width if (px_width is not None and px_width > 20) else label.winfo_width()
        if w <= 20:
            fitted = ellipsize_middle(full_text, 22) if mode == "middle" else ellipsize_end(full_text, 22)
            label.configure(text=fitted)
            return
        avail = max(16, w - scale_px(4))
        try:
            fnt = tkfont.Font(root=self, font=label.cget("font"))
            if fnt.measure(full_text) <= avail:
                label.configure(text=full_text)
                return
            lo, hi = 4, len(full_text)
            best = "…"
            while lo <= hi:
                mid = (lo + hi) // 2
                cand = ellipsize_middle(full_text, mid) if mode == "middle" else ellipsize_end(full_text, mid)
                if fnt.measure(cand) <= avail:
                    best = cand
                    lo = mid + 1
                else:
                    hi = mid - 1
            label.configure(text=best)
        except tk.TclError:
            max_chars = max(10, int(avail // max(5.5, scale_px(6.8))))
            fitted = ellipsize_middle(full_text, max_chars) if mode == "middle" else ellipsize_end(full_text, max_chars)
            label.configure(text=fitted)

    def _fit_source_path(self, px_width: int) -> None:
        if not self._source_path_full or px_width < 40:
            return
        max_chars = max(14, int(px_width // max(5.5, scale_px(6.8))))
        self._source_path_lbl.configure(text=ellipsize_middle(self._source_path_full, max_chars))

    def _fit_item_info_label(self, px_width: int) -> None:
        if px_width < 40:
            return
        if self._item_info_full:
            max_info = max(16, int(px_width // max(5.2, scale_px(6.4))))
            self._item_info_var.set(ellipsize_end(self._item_info_full, max_info))

    def _fit_dest_preview_label(self, px_width: int) -> None:
        if px_width < 40:
            return
        if self._dest_preview_full:
            max_dest = max(16, int(px_width // max(5.5, scale_px(6.8))))
            self._dest_preview_var.set(ellipsize_middle(self._dest_preview_full, max_dest))

    def _update_source_path_bar(self) -> None:
        self._source_name_lbl.configure(background=PALETTE["surface_alt"], foreground=PALETTE["text"])
        self._source_sep_lbl.configure(background=PALETTE["surface_alt"], foreground=PALETTE["border_strong"])
        self._source_path_lbl.configure(background=PALETTE["surface_alt"], foreground=PALETTE["muted"])
        if self._active_source is None:
            self._source_name_lbl.configure(text="")
            self._source_sep_lbl.pack_forget()
            self._source_path_full = ""
            self._source_path_lbl.configure(text=tr("main.source.select_prompt"))
            self._source_path_tip._text = tr("main.source.select_prompt")
            self._source_copy_btn.set_disabled(True)
            self._source_open_btn.set_disabled(True)
            icon_name = "folder"
        else:
            src = self._active_source
            self._source_name_lbl.configure(text=src.name)
            if not self._source_sep_lbl.winfo_ismapped():
                self._source_sep_lbl.pack(side="left", padx=scale_px(6), before=self._source_path_lbl)
            self._source_path_full = src.subtitle
            w = self._source_path_lbl.winfo_width()
            if w >= 40:
                self._fit_source_path(w)
            else:
                self._source_path_lbl.configure(text=ellipsize_middle(src.subtitle, 34))
            self._source_path_tip._text = src.subtitle
            can_open = src.path is not None
            self._source_copy_btn.set_disabled(False)
            self._source_open_btn.set_disabled(not can_open)
            icon_name = "camera" if src.source_type in (SourceType.GVFS, SourceType.GPHOTO2, SourceType.WPD) else "folder"

        img = make_icon(icon_name, PALETTE["accent_text"] if self._active_source else PALETTE["muted"], size=14, bg=PALETTE["surface_alt"])
        self._source_icon_lbl.configure(image=img, background=PALETTE["surface_alt"])
        self._source_icon_img = img

    def _on_copy_source_path_clicked(self) -> None:
        if self._active_source is None:
            return
        self.clipboard_clear()
        self.clipboard_append(self._active_source.subtitle)
        prev = self._item_info_var.get()
        self._item_info_var.set(f"{tr('main.source.copied_hint')}: {self._active_source.subtitle}")
        self.after(1800, lambda p=prev: self._restore_hint_after_copy(p))

    def _restore_hint_after_copy(self, prev_hint: str) -> None:
        if not self._closing and self._item_info_var.get().startswith(tr("main.source.copied_hint")):
            if self._focused_item is not None:
                self._refresh_focused_preview()
            else:
                self._item_info_var.set(prev_hint)

    def _on_open_source_clicked(self) -> None:
        if self._active_source is None or self._active_source.path is None:
            return
        open_in_file_manager(self._active_source.path)

    # ------------------------------------------------------------------ UI Thread Queue & Events

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if not self._closing:
            self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        self._ui_queue_after_id = None
        if self._closing:
            return
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        if not self._closing:
            self._ui_queue_after_id = self.after(40, self._drain_ui_queue)

    def _on_vscroll(self, *args: object) -> None:
        self._canvas.yview(*args)
        self._schedule_viewport_cards()

    def _on_canvas_yscroll(self, first: str, last: str) -> None:
        self._vscroll.set(first, last)
        self._schedule_viewport_cards()

    def _bind_mousewheel(self, widget: tk.Widget) -> None:
        widget.bind("<Button-4>", lambda _e: self._scroll_units(-3), add="+")
        widget.bind("<Button-5>", lambda _e: self._scroll_units(3), add="+")
        widget.bind("<MouseWheel>", self._on_mousewheel, add="+")

    def _scroll_units(self, units: int) -> None:
        self._canvas.yview_scroll(units, "units")
        self._schedule_viewport_cards()

    def _on_mousewheel(self, event: tk.Event) -> None:
        if not event.delta:
            return
        if sys.platform == "darwin":
            steps = -int(event.delta) or (-1 if event.delta > 0 else 1)
        else:
            steps = int(-event.delta / 120) or (-1 if event.delta > 0 else 1)
        self._canvas.yview_scroll(steps, "units")
        self._schedule_viewport_cards()

    def _on_canvas_resize(self, event: tk.Event) -> None:
        new_cols = max(2, (event.width - scale_px(20)) // (self._card_width + scale_px(10)))
        if new_cols != self._current_cols:
            self._current_cols = new_cols
            self._relayout_cards()
        else:
            self._update_scrollregion()
        self._schedule_viewport_cards()

    # ------------------------------------------------------------------ Devices & Folders

    def _poll_devices_timer(self) -> None:
        self._poll_devices_after_id = None
        if self._closing:
            return
        if not self._is_busy:
            def _bg() -> None:
                found = discover_all_sources()
                sig = [(s.id, s.is_mounted) for s in found]
                if sig != self._last_source_sig:
                    self._post_ui(lambda: self._apply_sources(found))

            threading.Thread(target=_bg, daemon=True).start()
        if not self._closing:
            self._poll_devices_after_id = self.after(4000, self._poll_devices_timer)

    def _refresh_sources(self) -> None:
        found = discover_all_sources()
        self._apply_sources(found)

    def _apply_sources(self, found: list[MediaSource]) -> None:
        self._sources = found
        self._last_source_sig = [(s.id, s.is_mounted) for s in found]
        self._no_devices_lbl = None
        self._device_img_refs: list[object] = []
        for w in self._devices_container.winfo_children():
            w.destroy()

        if not found:
            dev_w = self._devices_container.winfo_width()
            min_wrap = scale_px(140)
            wrap_w = max(min_wrap, dev_w - scale_px(12)) if dev_w > scale_px(20) else max(min_wrap, self._desired_sidebar_width() - scale_px(36))
            self._no_devices_lbl = tk.Label(
                self._devices_container,
                text=tr("main.devices.none"),
                background=PALETTE["sidebar"],
                foreground=PALETTE["muted"],
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=wrap_w,
            )
            self._no_devices_lbl.pack(fill="x", anchor="w", pady=scale_px(2))
            return

        for src in found:
            is_active = self._active_source is not None and self._active_source.id == src.id
            bg = PALETTE["accent_soft"] if is_active else PALETTE["surface"]
            bd = PALETTE["accent"] if is_active else PALETTE["border"]
            fg = PALETTE["accent_text"] if is_active else PALETTE["text"]
            icon_name = "camera" if src.source_type in (SourceType.GVFS, SourceType.GPHOTO2, SourceType.WPD) else "drive"

            card = tk.Frame(
                self._devices_container,
                background=bg,
                highlightbackground=bd,
                highlightthickness=1,
                padx=scale_px(8),
                pady=scale_px(6),
                cursor="hand2",
            )
            card.pack(fill="x", pady=scale_px(2))
            img = make_icon(icon_name, fg, size=14, bg=bg)
            self._device_img_refs.append(img)
            ic_lbl = tk.Label(card, image=img, background=bg, borderwidth=0, cursor="hand2")
            ic_lbl.pack(side="left", padx=(0, scale_px(8)))
            tcol = tk.Frame(card, background=bg, cursor="hand2")
            tcol.pack(side="left", fill="x", expand=True)
            n_lbl = tk.Label(tcol, text=src.name, background=bg, foreground=fg, font=ui_font(9, "bold"), anchor="w", width=1, cursor="hand2")
            n_lbl.pack(fill="x")
            n_lbl.bind("<Configure>", lambda e, l=n_lbl, txt=src.name: self._fit_label_text(l, txt, e.width, mode="end"), add="+")
            s_lbl = tk.Label(tcol, text=ellipsize_middle(src.subtitle, 28), background=bg, foreground=PALETTE["muted"], font=ui_font(8), anchor="w", width=1, cursor="hand2")
            s_lbl.pack(fill="x")
            s_lbl.bind("<Configure>", lambda e, l=s_lbl, txt=src.subtitle: self._fit_label_text(l, txt, e.width, mode="middle"), add="+")
            for w in (card, ic_lbl, tcol, n_lbl, s_lbl):
                w.bind("<Button-1>", lambda _e, s=src: self._on_device_clicked(s))
            ToolTip(card, src.subtitle)

    def _rebuild_recent_list(self) -> None:
        self._recent_img_refs: list[object] = []
        for w in self._recent_container.winfo_children():
            w.destroy()

        active_path = str(self._active_source.path) if (self._active_source and self._active_source.path) else ""

        for folder_str in self.config_obj.recent_folders[:6]:
            p = Path(folder_str)
            if not p.exists():
                continue
            is_active = bool(active_path and str(p) == active_path)
            bg = PALETTE["accent_soft"] if is_active else PALETTE["sidebar"]
            fg = PALETTE["accent_text"] if is_active else PALETTE["text"]
            row = tk.Frame(self._recent_container, background=bg, padx=scale_px(8), pady=scale_px(5), cursor="hand2")
            row.pack(fill="x", pady=scale_px(1))

            img = make_icon("folder", fg if is_active else PALETTE["muted"], size=13, bg=bg)
            self._recent_img_refs.append(img)
            ic = tk.Label(row, image=img, background=bg, borderwidth=0, cursor="hand2")
            ic.pack(side="left", padx=(0, scale_px(7)))
            display_name = p.name or folder_str
            lbl = tk.Label(
                row,
                text=ellipsize_end(display_name, 24),
                background=bg,
                foreground=fg,
                font=ui_font(9, "bold" if is_active else "normal"),
                anchor="w",
                width=1,
                cursor="hand2",
            )
            lbl.pack(side="left", fill="x", expand=True)
            lbl.bind("<Configure>", lambda e, l=lbl, txt=display_name: self._fit_label_text(l, txt, e.width, mode="end"), add="+")

            def _enter(_e: tk.Event, r: tk.Frame = row, i: tk.Label = ic, l: tk.Label = lbl, act: bool = is_active) -> None:
                if not act:
                    r.configure(background=PALETTE["control_bg"])
                    i.configure(background=PALETTE["control_bg"])
                    l.configure(background=PALETTE["control_bg"])

            def _leave(_e: tk.Event, r: tk.Frame = row, i: tk.Label = ic, l: tk.Label = lbl, act: bool = is_active) -> None:
                if not act:
                    r.configure(background=PALETTE["sidebar"])
                    i.configure(background=PALETTE["sidebar"])
                    l.configure(background=PALETTE["sidebar"])

            def _on_right_click(e: tk.Event, fp: str = folder_str) -> str:
                return self._on_recent_folder_context_menu(fp, e)

            for w in (row, ic, lbl):
                w.bind("<Button-1>", lambda _e, fp=folder_str: self._open_local_folder(fp))
                w.bind("<Button-3>", _on_right_click, add="+")
                if sys.platform == "darwin":
                    w.bind("<Button-2>", _on_right_click, add="+")
                    w.bind("<Control-Button-1>", _on_right_click, add="+")
                w.bind("<Enter>", _enter)
                w.bind("<Leave>", _leave)
            ToolTip(row, folder_str)

    def _on_recent_folder_context_menu(self, folder_str: str, event: tk.Event) -> str:
        menu: tk.Menu | None = getattr(self, "_recent_context_menu", None)
        if menu is None or not menu.winfo_exists():
            menu = tk.Menu(self, tearoff=0)
            self._recent_context_menu = menu

        menu.delete(0, "end")
        menu.configure(
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            activebackground=PALETTE["accent"],
            activeforeground=PALETTE.get("accent_fg", "#ffffff"),
            disabledforeground=PALETTE["muted"],
            font=ui_font(9),
        )
        menu.add_command(
            label=tr("main.recent.menu.remove"),
            command=lambda fp=folder_str: self._remove_recent_folder(fp),
        )
        if len(self.config_obj.recent_folders) > 1:
            menu.add_separator()
            menu.add_command(
                label=tr("main.recent.menu.clear_all"),
                command=self._clear_recent_folders,
            )
        popup_context_menu(menu, self, event.x_root, event.y_root)
        return "break"

    def _remove_recent_folder(self, folder_str: str) -> None:
        if self.config_obj.remove_recent_folder(folder_str):
            self.config_obj.save()
            self._rebuild_recent_list()

    def _clear_recent_folders(self) -> None:
        if self.config_obj.recent_folders:
            self.config_obj.clear_recent_folders()
            self.config_obj.save()
            self._rebuild_recent_list()

    def _on_device_clicked(self, src: MediaSource) -> None:
        if self._is_busy:
            return
        if not src.is_mounted and src.uri:
            self._is_busy = True
            self._show_progress(tr("main.status.connecting", name=src.name), 0.0, indeterminate=True)

            def _mount_worker() -> None:
                try:
                    if src.source_type == SourceType.GVFS:
                        mnt_path = mount_gvfs_uri(src.uri or "")
                    else:
                        mnt_path = mount_block_device(src.uri or "")
                    self._post_ui(lambda: self._on_mount_success(src, mnt_path))
                except Exception as exc:
                    self._post_ui(lambda err=str(exc): self._on_mount_error(err))

            threading.Thread(target=_mount_worker, daemon=True).start()
            return

        self._start_scan(src)

    def _on_mount_success(self, src: MediaSource, mnt_path: Path) -> None:
        self._is_busy = False
        self._hide_progress()
        self._refresh_sources()
        if src.source_type == SourceType.GVFS:
            mounted = MediaSource(
                id=f"gvfs:{mnt_path}",
                name=src.name,
                subtitle=tr("device.mtp_ptp"),
                source_type=SourceType.GVFS,
                path=mnt_path,
                is_mounted=True,
                has_dcim=True,
            )
        else:
            mounted = MediaSource(
                id=f"mount:{mnt_path}",
                name=src.name,
                subtitle=str(mnt_path),
                source_type=SourceType.MOUNT,
                path=mnt_path,
                is_mounted=True,
                has_dcim=(mnt_path / "DCIM").is_dir(),
            )
        self._start_scan(mounted)

    def _on_mount_error(self, err: str) -> None:
        self._is_busy = False
        self._hide_progress()
        messagebox.showerror(tr("main.err.connect_title"), err, parent=self)

    def _choose_source_folder(self) -> None:
        if self._is_busy:
            return
        initial = self.config_obj.recent_folders[0] if self.config_obj.recent_folders else str(Path.home())
        if not Path(initial).exists():
            initial = str(Path.home())
        picked = pick_directory(
            self,
            config=self.config_obj,
            title=tr("main.pick_source_title"),
            initialdir=initial,
        )
        if picked:
            self._open_local_folder(picked)

    def _open_local_folder(self, folder_path: str) -> None:
        p = Path(folder_path)
        if not p.is_dir():
            messagebox.showwarning(
                tr("main.err.folder_missing_title"),
                tr("main.err.folder_missing_body", path=folder_path),
                parent=self,
            )
            return
        self.config_obj.add_recent_folder(str(p))
        self.config_obj.save()
        self._start_scan(
            MediaSource(
                id=f"folder:{p}",
                name=p.name or str(p),
                subtitle=str(p),
                source_type=SourceType.FOLDER,
                path=p,
            )
        )

    # ------------------------------------------------------------------ Scanning

    def _start_scan(self, source: MediaSource) -> None:
        if self._is_busy:
            return
        is_new_source = self._active_source is None or self._active_source.id != source.id
        self._active_source = source
        self._usb_access_missing = False
        self._scan_generation += 1
        gen = self._scan_generation

        self._rebuild_recent_list()
        self._apply_sources(self._sources)
        self._update_source_path_bar()
        self._focus_file_list()

        self._is_busy = True
        self.thumbs.pause()
        self._import_btn.set_disabled(True)
        self._scan_cancel = threading.Event()
        self._import_cancel = None
        cancel = self._scan_cancel

        self._show_progress(tr("main.status.scanning"), 0.0, indeterminate=True)

        def _progress(msg: str, cur: int, total: int) -> None:
            def _ui() -> None:
                if gen != self._scan_generation:
                    return
                if total > 0:
                    self._show_progress(msg, (cur / total) * 100.0, indeterminate=False)
                else:
                    self._show_progress(msg, 0.0, indeterminate=True)

            self._post_ui(_ui)

        def _worker() -> None:
            items: list[MediaItem] = []
            err_msg: str | None = None
            usb_access_missing = False
            scan_meta: dict[str, object] = {}
            try:
                if source.source_type == SourceType.WPD:
                    self.thumbs.wait_until_wpd_idle(timeout=15.0, cancel=cancel)
                if not cancel.is_set():
                    items = scan_source(
                        source,
                        exiftool=self.exiftool,
                        history=self.history,
                        pair_raw_jpeg=self.config_obj.pair_raw_jpeg,
                        camera_folders_only=self.config_obj.scan_camera_folders_only,
                        ignore_system_hidden=self.config_obj.ignore_system_and_hidden_dirs,
                        include_local_subfolders=self.config_obj.include_local_subfolders,
                        cancel=cancel,
                        on_progress=_progress,
                        scan_meta=scan_meta,
                    )
                    if not cancel.is_set():
                        usb_access_missing = _is_device_usb_access_missing(source, items, scan_meta)
            except Exception as exc:
                err_msg = str(exc) or exc.__class__.__name__

            def _finish() -> None:
                if gen != self._scan_generation:
                    return
                self._is_busy = False
                self._scan_cancel = None
                self._hide_progress()
                if not self._closing:
                    self.thumbs.resume()
                if err_msg:
                    messagebox.showerror(tr("main.err.scan_title"), err_msg, parent=self)
                for it in items:
                    it.selected = not it.is_duplicate
                self._usb_access_missing = usb_access_missing
                self._all_items = items
                self._focused_item = None
                self._selection_anchor = None
                self._photo_images.clear()
                self._thumb_requested.clear()
                self._refresh_dynamic_filter_options()
                if is_new_source:
                    self._clear_filter_controls()
                self._apply_filters()
                if usb_access_missing and not err_msg and not self._closing:
                    messagebox.showinfo(
                        tr("main.usb_access.title"),
                        tr("main.usb_access.body", name=source.name),
                        parent=self,
                    )

            self._post_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------ Filtering, Sorting & Grid

    def _parse_date_bound(self, raw: str):
        s = raw.strip()
        if not s:
            return None
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except ValueError:
            return None

    def _apply_filters(self) -> None:
        flt = self._filter_var.get()
        query = self._search_var.get().strip().lower()

        adv_type_idx = self._adv_type_combo.current()
        adv_type = self._adv_type_codes[adv_type_idx] if 0 <= adv_type_idx < len(self._adv_type_codes) else "all"

        adv_status_idx = self._adv_status_combo.current()
        adv_status = self._adv_status_codes[adv_status_idx] if 0 <= adv_status_idx < len(self._adv_status_codes) else "all"

        adv_ext_idx = self._adv_ext_combo.current()
        adv_ext = self._ext_values[adv_ext_idx - 1] if adv_ext_idx > 0 and (adv_ext_idx - 1) < len(self._ext_values) else ""

        adv_cam_idx = self._adv_cam_combo.current()
        adv_cam = self._cam_values[adv_cam_idx - 1] if adv_cam_idx > 0 and (adv_cam_idx - 1) < len(self._cam_values) else ""

        size_idx = self._adv_size_combo.current()
        min_bytes = _SIZE_THRESHOLDS[size_idx][1] if 0 <= size_idx < len(_SIZE_THRESHOLDS) else 0

        date_from = self._parse_date_bound(self._adv_date_from_var.get())
        date_to = self._parse_date_bound(self._adv_date_to_var.get())

        visible: list[MediaItem] = []
        for it in self._all_items:
            # Quick chip filter
            if flt == "new" and it.is_duplicate:
                continue
            if flt == "errors" and not it.has_copy_error:
                continue
            if flt == "missing" and not it.is_missing_dest:
                continue
            if flt == "photo" and it.media_type == MediaType.VIDEO:
                continue
            if flt == "video" and it.media_type != MediaType.VIDEO:
                continue

            # Advanced type filter
            if adv_type == "photo" and it.media_type != MediaType.PHOTO:
                continue
            if adv_type == "raw" and it.media_type != MediaType.RAW:
                continue
            if adv_type == "video" and it.media_type != MediaType.VIDEO:
                continue
            if adv_type == "pair" and not it.is_paired:
                continue

            # Advanced status filter
            if adv_status == "new" and it.is_duplicate:
                continue
            if adv_status == "downloaded" and not it.is_duplicate:
                continue
            if adv_status == "failed" and not it.has_copy_error:
                continue
            if adv_status == "missing" and not it.is_missing_dest:
                continue

            # Extension filter
            if adv_ext and it.ext.upper() != adv_ext:
                continue

            # Camera filter
            if adv_cam and it.camera_model.strip() != adv_cam:
                continue

            # Size filter
            if min_bytes > 0 and it.total_size < min_bytes:
                continue

            # Date bounds
            it_date = it.taken_at.date()
            if date_from is not None and it_date < date_from:
                continue
            if date_to is not None and it_date > date_to:
                continue

            # Free-text search query
            if query:
                hay = f"{it.filename} {it.camera_model} {it.ext} {it.taken_at.strftime('%Y-%m-%d')}".lower()
                if query not in hay:
                    continue
            visible.append(it)

        # Sorting
        sort_idx = self._sort_combo.current()
        sort_code = _SORT_CODES[sort_idx][0] if 0 <= sort_idx < len(_SORT_CODES) else "date_desc"
        if sort_code == "date_desc":
            visible.sort(key=lambda i: i.taken_at, reverse=True)
        elif sort_code == "date_asc":
            visible.sort(key=lambda i: i.taken_at)
        elif sort_code == "name_asc":
            visible.sort(key=lambda i: i.filename.lower())
        elif sort_code == "name_desc":
            visible.sort(key=lambda i: i.filename.lower(), reverse=True)
        elif sort_code == "size_desc":
            visible.sort(key=lambda i: i.total_size, reverse=True)
        elif sort_code == "size_asc":
            visible.sort(key=lambda i: i.total_size)

        self._visible_items = visible
        self._rebuild_grid()
        self._update_counters()

    def _show_empty_state(self, title: str, desc: str) -> None:
        self._grid_container.pack_forget()
        self._empty_title_var.set(title)
        self._empty_desc_var.set(desc)
        self._refresh_empty_icon()
        self._empty_frame.pack(fill="both", expand=True)

    def _refresh_empty_icon(self) -> None:
        img = make_icon("folder", PALETTE["muted"], size=40, bg=PALETTE["bg"])
        self._empty_icon_lbl.configure(image=img, background=PALETTE["bg"])
        self._empty_icon_img = img

    def _show_grid_state(self) -> None:
        self._empty_frame.pack_forget()
        self._grid_container.pack(fill="both", expand=True)

    def _cancel_viewport_timers(self) -> None:
        for attr in ("_viewport_after_id", "_scroll_sync_after_id"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _grid_metrics(self) -> tuple[int, int, int, int]:
        pad = scale_px(12)
        gap = scale_px(10)
        return pad, gap, self._card_width + gap, self._card_height + gap

    def _card_xy(self, idx: int) -> tuple[int, int]:
        pad, _gap, col_step, row_step = self._grid_metrics()
        cols = max(1, self._current_cols)
        row, col = divmod(idx, cols)
        return pad + col * col_step, pad + row * row_step

    def _update_scrollregion(self) -> None:
        pad, gap, _col_step, row_step = self._grid_metrics()
        cols = max(1, self._current_cols)
        total_items = len(self._visible_items)
        total_rows = (total_items + cols - 1) // cols if total_items else 0
        total_h = max(1, pad * 2 + total_rows * row_step - gap) if total_rows else 1
        try:
            canvas_w = max(1, self._canvas.winfo_width())
            self._canvas.configure(scrollregion=(0, 0, canvas_w, total_h))
        except tk.TclError:
            pass

    def _visible_index_windows(self) -> tuple[int, int, int, int]:
        total = len(self._visible_items)
        if not total:
            return 0, 0, 0, 0
        pad, _gap, _col_step, row_step = self._grid_metrics()
        cols = max(1, self._current_cols)
        total_rows = (total + cols - 1) // cols
        try:
            top_y = float(self._canvas.canvasy(0))
            view_h = float(max(scale_px(600), self._canvas.winfo_height()))
        except tk.TclError:
            top_y = 0.0
            view_h = float(scale_px(600))
        first_vis_row = max(0, int((top_y - pad) // row_step))
        last_vis_row = min(total_rows - 1, int((top_y + view_h - pad) // row_step))

        want_first = max(0, first_vis_row - 2)
        want_last = min(total_rows - 1, last_vis_row + 3)
        keep_first = max(0, first_vis_row - 6)
        keep_last = min(total_rows - 1, last_vis_row + 8)
        return (
            want_first * cols,
            min(total, (want_last + 1) * cols),
            keep_first * cols,
            min(total, (keep_last + 1) * cols),
        )

    def _schedule_viewport_cards(self, delay_ms: int = 12) -> None:
        if self._closing or not self._visible_items:
            return
        if self._scroll_sync_after_id is not None:
            try:
                self.after_cancel(self._scroll_sync_after_id)
            except tk.TclError:
                pass
        gen = self._grid_build_gen
        try:
            self._scroll_sync_after_id = self.after(delay_ms, lambda g=gen: self._on_scroll_sync_tick(g))
        except tk.TclError:
            self._scroll_sync_after_id = None

    def _on_scroll_sync_tick(self, build_gen: int) -> None:
        self._scroll_sync_after_id = None
        self._materialize_viewport_cards(build_gen)

    def _rebuild_grid(self) -> None:
        self._grid_build_gen += 1
        build_gen = self._grid_build_gen
        self._cancel_viewport_timers()

        for card in self._cards.values():
            try:
                card.frame.destroy()
            except tk.TclError:
                pass
        self._cards.clear()
        try:
            self._canvas.delete("all")
        except tk.TclError:
            pass

        if not self._all_items and self._active_source is None:
            self._update_scrollregion()
            self._show_empty_state(
                tr("main.empty.no_source_title"),
                tr("main.empty.no_source_subtitle"),
            )
            return

        if not self._visible_items:
            self._update_scrollregion()
            if not self._all_items and self._usb_access_missing:
                self._show_empty_state(
                    tr("main.empty.usb_access_title"),
                    tr("main.empty.usb_access_subtitle"),
                )
            else:
                self._show_empty_state(
                    tr("main.empty.no_media_title"),
                    tr("main.empty.no_media_subtitle"),
                )
            return

        self._show_grid_state()
        if self._focused_item not in self._visible_items:
            self._focused_item = self._visible_items[0]
        if self._selection_anchor not in self._visible_items:
            self._selection_anchor = None
        self._update_scrollregion()
        self._canvas.yview_moveto(0.0)
        self._refresh_focused_preview()
        self._materialize_viewport_cards(build_gen)

    def _materialize_viewport_cards(self, build_gen: int, batch_size: int = 16) -> None:
        self._viewport_after_id = None
        if self._closing or build_gen != self._grid_build_gen or not self._visible_items:
            return

        want_start, want_end, keep_start, keep_end = self._visible_index_windows()

        for uid in list(self._cards):
            card = self._cards[uid]
            idx = card.seq - 1
            if idx < keep_start or idx >= keep_end:
                self._cards.pop(uid, None)
                try:
                    self._canvas.delete(card.canvas_id)
                except tk.TclError:
                    pass
                try:
                    card.frame.destroy()
                except tk.TclError:
                    pass

        created = 0
        more_pending = False
        for idx in range(want_start, want_end):
            item = self._visible_items[idx]
            if item.uid in self._cards:
                continue
            if created >= batch_size:
                more_pending = True
                break
            card = self._create_card(item, seq=idx + 1)
            x, y = self._card_xy(idx)
            card.canvas_id = self._canvas.create_window(x, y, window=card.frame, anchor="nw")
            self._cards[item.uid] = card
            created += 1

        self._request_visible_thumbs()
        if more_pending:
            try:
                self._viewport_after_id = self.after(
                    5, lambda g=build_gen: self._materialize_viewport_cards(g, batch_size)
                )
            except tk.TclError:
                self._viewport_after_id = None

    def _schedule_visible_thumbs(self) -> None:
        if self._closing:
            return
        self._request_visible_thumbs()

    def _request_visible_thumbs(self) -> None:
        if not self._cards or self._closing or self._is_busy or self.thumbs.is_paused:
            return
        try:
            top_y = float(self._canvas.canvasy(0))
            view_h = float(max(scale_px(600), self._canvas.winfo_height()))
        except tk.TclError:
            return
        pad, _gap, _col_step, row_step = self._grid_metrics()
        min_y = top_y - row_step
        max_y = top_y + view_h + row_step * 2
        cols = max(1, self._current_cols)
        gen = self._scan_generation

        for card in self._cards.values():
            uid = card.item.uid
            if uid in self._photo_images or uid in self._thumb_requested:
                continue
            est_y = pad + ((card.seq - 1) // cols) * row_step
            if min_y <= est_y <= max_y:
                self._thumb_requested.add(uid)
                self._thumb_pool.submit(self._load_thumb_worker, card.item, gen)

    # ------------------------------------------------------------------ Card Formatting & Rendering

    def _recorded_destination_path(self, item: MediaItem) -> Path | None:
        if not item.is_duplicate:
            return None
        raw = item.duplicate_dest.strip()
        return Path(raw) if raw else None

    def _format_card_subfolder(self, item: MediaItem, seq: int) -> str:
        recorded = self._recorded_destination_path(item)
        if recorded is not None:
            parent = recorded.parent
            parent_str = str(parent)
            if not parent_str or parent_str == ".":
                return tr("main.card.no_subfolder")
            is_video = item.media_type == MediaType.VIDEO
            base_dir = Path(
                self.config_obj.effective_video_dest_dir() if is_video else self.config_obj.photo_dest_dir
            ).expanduser()
            rel: Path | None = None
            try:
                rel = parent.relative_to(base_dir)
            except ValueError:
                try:
                    rel = parent.resolve().relative_to(base_dir.resolve())
                except ValueError:
                    rel = None
            if rel is not None:
                rel_str = str(rel)
                if not rel_str or rel_str == ".":
                    return tr("main.card.no_subfolder")
                return f"{rel_str}/"
            return f"{parent_str}/"

        is_video = item.media_type == MediaType.VIDEO
        sub_tpl = self.config_obj.video_subfolder_template if is_video else self.config_obj.photo_subfolder_template
        subfolder = build_relative_subfolder(sub_tpl, item, seq=seq)
        sub_str = str(subfolder)
        if not sub_str or sub_str == ".":
            return tr("main.card.no_subfolder")
        return f"{sub_str}/"

    def _format_card_new_name(self, item: MediaItem, seq: int) -> tuple[str, bool]:
        recorded = self._recorded_destination_path(item)
        suffix = f" (+{item.companion.ext})" if item.companion else ""
        if recorded is not None:
            changed = recorded.name != item.filename
            return f"→ {recorded.name}{suffix}", changed

        dest = preview_destination(item, self.config_obj, seq=seq)
        changed = dest.name != item.filename
        return f"→ {dest.name}{suffix}", changed

    def _refresh_card_dest_labels(self, card: _CardRef) -> None:
        sub_text = self._format_card_subfolder(card.item, card.seq)
        card.subfolder_lbl.configure(text=ellipsize_middle(sub_text, 26))
        text, changed = self._format_card_new_name(card.item, card.seq)
        fg = PALETTE["accent_text"] if changed else PALETTE["muted"]
        card.new_name_lbl.configure(text=ellipsize_end(text, 27), foreground=fg)

    def _refresh_card_new_names(self) -> None:
        for card in self._cards.values():
            self._refresh_card_dest_labels(card)

    def _relayout_cards(self) -> None:
        self._update_scrollregion()
        if not self._visible_items:
            return
        for card in self._cards.values():
            if card.canvas_id:
                x, y = self._card_xy(card.seq - 1)
                try:
                    self._canvas.coords(card.canvas_id, x, y)
                except tk.TclError:
                    pass

    @staticmethod
    def _card_type_icon_spec(item: MediaItem) -> tuple[str, str, str]:
        if item.is_paired:
            ext1 = item.ext.lstrip(".").upper()
            ext2 = item.companion.ext.lstrip(".").upper() if item.companion else ""
            tip = f"{item.badge_label} ({ext1} + {ext2})" if ext2 else item.badge_label
            return "media_pair", PALETTE["badge_pair"], tip
        if item.media_type == MediaType.RAW:
            return "media_raw", PALETTE["badge_raw"], item.badge_label
        if item.media_type == MediaType.VIDEO:
            return "media_video", PALETTE["badge_video"], item.badge_label
        return "media_photo", PALETTE["muted"], item.badge_label

    def _apply_card_badge_icons(self, card: _CardRef, bg_color: str) -> None:
        item = card.item
        icon_name, icon_color, type_tip_text = self._card_type_icon_spec(item)
        card._type_img = make_icon(icon_name, icon_color, size=14, bg=bg_color)
        card.type_badge.configure(image=card._type_img, background=bg_color)
        card.type_tip._text = type_tip_text

        # Repack status icons cleanly right-to-left (Downloaded rightmost, then Missing, then Error)
        for badge in (card.dup_badge, card.missing_badge, card.err_badge):
            badge.pack_forget()

        if item.is_duplicate:
            card._dup_img = make_icon("checkbox_checked", PALETTE["badge_dup"], size=14, bg=bg_color)
            card.dup_badge.configure(image=card._dup_img, background=bg_color)
            card.dup_tip._text = tr("main.card.already_downloaded")
            card.dup_badge.pack(side="right")

        if item.is_missing_dest:
            card._missing_img = make_icon("checkbox_crossed", PALETTE["warning"], size=14, bg=bg_color)
            card.missing_badge.configure(image=card._missing_img, background=bg_color)
            card.missing_tip._text = tr(
                "main.card.missing_tip",
                path="\n".join(item.missing_dest_paths) or item.duplicate_dest,
            )
            card.missing_badge.pack(side="right", padx=(0, scale_px(5)))

        if item.has_copy_error:
            card._err_img = make_icon("alert", PALETTE["danger"], size=14, bg=bg_color)
            card.err_badge.configure(image=card._err_img, background=bg_color)
            card.err_tip._text = item.copy_error_message or tr("main.card.copy_error")
            card.err_badge.pack(side="right", padx=(0, scale_px(5)))

    def _create_card(self, item: MediaItem, seq: int = 1) -> _CardRef:
        if item.selected:
            border_color = PALETTE["accent"]
        elif item.has_copy_error:
            border_color = PALETTE["danger"]
        else:
            border_color = PALETTE["border"]
        bg_color = PALETTE["accent_soft"] if item.selected else PALETTE["surface"]

        frame = tk.Frame(
            self._canvas,
            width=self._card_width,
            height=self._card_height,
            background=bg_color,
            highlightbackground=border_color,
            highlightthickness=scale_px(2 if item.selected else 1),
            padx=0,
            pady=0,
        )
        frame.pack_propagate(False)

        # Full-bleed thumbnail area flush against the outer card border (no inner margins or overlays)
        thumb_box = tk.Frame(frame, width=self._thumb_w, height=self._thumb_h, background=PALETTE["thumb_bg"])
        thumb_box.pack_propagate(False)
        thumb_box.pack(fill="x")

        placeholder = "VIDEO" if item.media_type == MediaType.VIDEO else item.badge_label
        img_lbl = tk.Label(
            thumb_box,
            text=placeholder,
            background=PALETTE["thumb_bg"],
            foreground=PALETTE["muted"],
            font=ui_font(10, "bold"),
            borderwidth=0,
            highlightthickness=0,
        )
        img_lbl.pack(fill="both", expand=True)

        cached_img = self._photo_images.get(item.uid)
        if cached_img is not None:
            img_lbl.configure(image=cached_img, text="")

        var = tk.BooleanVar(value=item.selected)

        body = tk.Frame(frame, background=bg_color, padx=scale_px(7), pady=scale_px(5))
        body.pack(fill="both", expand=True)

        # Compact icon strip directly below the thumbnail (left: media type, right: status icons)
        badges_row = tk.Frame(body, background=bg_color)
        badges_row.pack(fill="x", pady=(0, scale_px(3)))

        type_badge = tk.Label(badges_row, background=bg_color, borderwidth=0, highlightthickness=0)
        type_badge.pack(side="left")
        type_tip = ToolTip(type_badge, item.badge_label)

        dup_badge = tk.Label(badges_row, background=bg_color, borderwidth=0, highlightthickness=0)
        dup_tip = ToolTip(dup_badge, tr("main.card.already_downloaded"))

        missing_badge = tk.Label(badges_row, background=bg_color, borderwidth=0, highlightthickness=0)
        missing_tip_text = (
            tr("main.card.missing_tip", path="\n".join(item.missing_dest_paths))
            if item.missing_dest_paths
            else ""
        )
        missing_tip = ToolTip(missing_badge, missing_tip_text)

        err_badge = tk.Label(badges_row, background=bg_color, borderwidth=0, highlightthickness=0)
        err_tip = ToolTip(err_badge, item.copy_error_message or tr("main.card.copy_error"))

        name_lbl = tk.Label(
            body,
            text=ellipsize_end(item.filename, 23),
            background=bg_color,
            foreground=PALETTE["text"],
            font=ui_font(9, "bold"),
            anchor="w",
        )
        name_lbl.pack(fill="x")
        ToolTip(name_lbl, item.filename)

        meta_lbl = tk.Label(
            body,
            text=f"{item.taken_at.strftime('%Y-%m-%d %H:%M')} • {format_bytes(item.total_size)}",
            background=bg_color,
            foreground=PALETTE["muted"],
            font=ui_font(8),
            anchor="w",
        )
        meta_lbl.pack(fill="x")

        sub_text = self._format_card_subfolder(item, seq)
        subfolder_lbl = tk.Label(
            body,
            text=ellipsize_middle(sub_text, 26),
            background=bg_color,
            foreground=PALETTE["muted"],
            font=mono_font(7),
            anchor="w",
        )
        subfolder_lbl.pack(fill="x", pady=(scale_px(2), 0))

        new_text, is_renamed = self._format_card_new_name(item, seq)
        new_name_lbl = tk.Label(
            body,
            text=ellipsize_end(new_text, 27),
            background=bg_color,
            foreground=PALETTE["accent_text"] if is_renamed else PALETTE["muted"],
            font=mono_font(7, "bold" if is_renamed else "normal"),
            anchor="w",
        )
        new_name_lbl.pack(fill="x", pady=(scale_px(1), 0))

        card_ref = _CardRef(
            item=item,
            seq=seq,
            frame=frame,
            thumb_box=thumb_box,
            body_frame=body,
            badges_row=badges_row,
            img_label=img_lbl,
            var=var,
            type_badge=type_badge,
            type_tip=type_tip,
            dup_badge=dup_badge,
            dup_tip=dup_tip,
            missing_badge=missing_badge,
            missing_tip=missing_tip,
            err_badge=err_badge,
            err_tip=err_tip,
            name_lbl=name_lbl,
            meta_lbl=meta_lbl,
            subfolder_lbl=subfolder_lbl,
            new_name_lbl=new_name_lbl,
        )
        self._apply_card_badge_icons(card_ref, bg_color)

        def _on_click(event: tk.Event) -> None:
            self._on_card_click(item, event)

        def _on_right_click(event: tk.Event) -> str:
            return self._on_card_context_menu(item, event)

        for widget in (
            frame,
            thumb_box,
            img_lbl,
            body,
            badges_row,
            type_badge,
            dup_badge,
            missing_badge,
            err_badge,
            name_lbl,
            meta_lbl,
            subfolder_lbl,
            new_name_lbl,
        ):
            widget.bind("<Button-1>", _on_click, add="+")
            widget.bind("<Button-3>", _on_right_click, add="+")
            if sys.platform == "darwin":
                widget.bind("<Button-2>", _on_right_click, add="+")
                widget.bind("<Control-Button-1>", _on_right_click, add="+")
            self._bind_mousewheel(widget)

        return card_ref

    def _sync_card_visual(self, card: _CardRef) -> None:
        item = card.item
        if item.selected:
            border_color = PALETTE["accent"]
        elif item.has_copy_error:
            border_color = PALETTE["danger"]
        else:
            border_color = PALETTE["border"]
        bg_color = PALETTE["accent_soft"] if item.selected else PALETTE["surface"]
        card.frame.configure(
            background=bg_color,
            highlightbackground=border_color,
            highlightthickness=scale_px(2 if item.selected else 1),
        )
        card.body_frame.configure(background=bg_color)
        card.badges_row.configure(background=bg_color)
        card.name_lbl.configure(background=bg_color, foreground=PALETTE["text"])
        card.meta_lbl.configure(background=bg_color, foreground=PALETTE["muted"])
        card.subfolder_lbl.configure(background=bg_color, foreground=PALETTE["muted"])
        card.new_name_lbl.configure(background=bg_color)
        card.var.set(item.selected)
        self._apply_card_badge_icons(card, bg_color)
        self._refresh_card_dest_labels(card)

    def _unmark_thumb_if_same_gen(self, uid: str, gen: int) -> None:
        if gen == self._scan_generation and uid not in self._photo_images:
            self._thumb_requested.discard(uid)

    def _load_thumb_worker(self, item: MediaItem, gen: int) -> None:
        if gen != self._scan_generation or self._closing:
            return
        if self.thumbs.is_paused or self._is_busy:
            self._post_ui(lambda uid=item.uid, g=gen: self._unmark_thumb_if_same_gen(uid, g))
            return
        jpeg_bytes = self.thumbs.get_thumbnail_bytes(item)
        if not jpeg_bytes:
            if self.thumbs.is_paused and gen == self._scan_generation and not self._closing:
                self._post_ui(lambda uid=item.uid, g=gen: self._unmark_thumb_if_same_gen(uid, g))
            return
        if gen != self._scan_generation:
            return
        try:
            ppm_bytes = jpeg_bytes_to_tk_ppm(jpeg_bytes, (self._thumb_w, self._thumb_h))
        except Exception:
            return

        def _apply() -> None:
            if gen != self._scan_generation or self._closing:
                return
            try:
                tk_img = tk.PhotoImage(data=ppm_bytes)
            except tk.TclError:
                return
            self._photo_images[item.uid] = tk_img
            if len(self._photo_images) > 450:
                for old_uid in list(self._photo_images):
                    if len(self._photo_images) <= 400:
                        break
                    if old_uid not in self._cards and old_uid != item.uid:
                        self._photo_images.pop(old_uid, None)
                        self._thumb_requested.discard(old_uid)
            card = self._cards.get(item.uid)
            if card and card.img_label.winfo_exists():
                card.img_label.configure(image=tk_img, text="")

        self._post_ui(_apply)

    def _sync_visible_card_visuals(self) -> None:
        for card in self._cards.values():
            if card.var.get() != card.item.selected:
                self._sync_card_visual(card)

    def _on_card_click(self, item: MediaItem, event: tk.Event | None = None) -> None:
        state = int(getattr(event, "state", 0)) if event is not None else 0
        ctrl_mask = (0x0004 | 0x0008) if sys.platform == "darwin" else 0x0004
        ctrl = bool(state & ctrl_mask)
        shift = bool(state & 0x0001)

        if shift:
            try:
                end_idx = self._visible_items.index(item)
            except ValueError:
                return
            anchor = self._selection_anchor if self._selection_anchor in self._visible_items else self._focused_item
            try:
                start_idx = self._visible_items.index(anchor) if anchor is not None else end_idx
            except ValueError:
                start_idx = end_idx
            lo, hi = min(start_idx, end_idx), max(start_idx, end_idx)
            if ctrl:
                for idx in range(lo, hi + 1):
                    self._visible_items[idx].selected = True
            else:
                for idx, vis in enumerate(self._visible_items):
                    vis.selected = lo <= idx <= hi
            if self._selection_anchor not in self._visible_items:
                self._selection_anchor = self._visible_items[start_idx]
        elif ctrl:
            item.selected = not item.selected
            self._selection_anchor = item
        else:
            for vis in self._visible_items:
                vis.selected = vis is item
            self._selection_anchor = item

        self._focused_item = item
        self._sync_visible_card_visuals()
        self._update_counters()
        self._focus_file_list()

    def _on_card_check(self, item: MediaItem, var: tk.BooleanVar) -> None:
        item.selected = var.get()
        self._focused_item = item
        self._selection_anchor = item
        card = self._cards.get(item.uid)
        if card:
            self._sync_card_visual(card)
        self._update_counters()
        self._focus_file_list()

    def _on_space_pressed(self, event: tk.Event) -> None:
        if self._is_text_input_widget(getattr(event, "widget", None)):
            return
        if self._focused_item is None:
            return
        self._focused_item.selected = not self._focused_item.selected
        self._selection_anchor = self._focused_item
        card = self._cards.get(self._focused_item.uid)
        if card:
            self._sync_card_visual(card)
        self._update_counters()

    def _on_ctrl_cmd_keypress(self, event: tk.Event) -> str | None:
        letter = resolve_ctrl_shortcut_key(event)
        if not letter:
            return None
        shift = bool(int(getattr(event, "state", 0)) & 0x0001)
        if letter == "a":
            return self._on_deselect_all_pressed(event) if shift else self._on_select_all_pressed(event)
        if letter == "f" and not shift:
            return self._on_focus_search(event)
        return None

    def _on_select_all_pressed(self, event: tk.Event) -> str | None:
        if self._is_text_input_widget(getattr(event, "widget", None)):
            return None
        if not self._visible_items:
            return None
        self._set_selection_mode("all")
        return "break"

    def _on_deselect_all_pressed(self, event: tk.Event) -> str | None:
        if self._is_text_input_widget(getattr(event, "widget", None)):
            return None
        if not self._visible_items:
            return None
        self._set_selection_mode("none")
        return "break"

    def _on_select_combo_chosen(self, _event: tk.Event | None = None) -> None:
        idx = self._select_combo.current()
        if 0 <= idx < len(self._select_modes):
            self._set_selection_mode(self._select_modes[idx])
        self._select_var.set(tr("main.select.dropdown"))
        try:
            self._select_combo.selection_clear()
        except tk.TclError:
            pass
        self._focus_file_list()

    def _set_selection_mode(self, mode: str) -> None:
        if self._is_busy:
            return
        if (
            mode == "errors"
            and not any(i.has_copy_error for i in self._visible_items)
            and any(i.has_copy_error for i in self._all_items)
        ):
            for item in self._all_items:
                item.selected = item.has_copy_error
            self._search_var.set("")
            self._filter_var.set("errors")
            self._apply_filters()
            return
        if (
            mode == "missing"
            and not any(i.is_missing_dest for i in self._visible_items)
            and any(i.is_missing_dest for i in self._all_items)
        ):
            for item in self._all_items:
                item.selected = item.is_missing_dest
            self._search_var.set("")
            self._filter_var.set("missing")
            self._apply_filters()
            return
        for item in self._visible_items:
            if mode == "all":
                item.selected = True
            elif mode == "none":
                item.selected = False
            elif mode == "new":
                item.selected = not item.is_duplicate
            elif mode == "errors":
                item.selected = item.has_copy_error
            elif mode == "missing":
                item.selected = item.is_missing_dest
        self._sync_visible_card_visuals()
        self._update_counters()

    def _update_counters(self) -> None:
        total = len(self._all_items)
        new_cnt = sum(1 for i in self._all_items if not i.is_duplicate)
        err_cnt = sum(1 for i in self._all_items if i.has_copy_error)
        missing_cnt = sum(1 for i in self._all_items if i.is_missing_dest)
        photo_cnt = sum(1 for i in self._all_items if i.media_type != MediaType.VIDEO)
        video_cnt = sum(1 for i in self._all_items if i.media_type == MediaType.VIDEO)

        counts = {
            "all": total,
            "new": new_cnt,
            "photo": photo_cnt,
            "video": video_cnt,
            "errors": err_cnt,
            "missing": missing_cnt,
        }
        active_flt = self._filter_var.get()
        for key, chip in self._filter_chips.items():
            chip.update_state(active=(key == active_flt), count=counts[key])

        # Only show Failed quick-select button when relevant to avoid clutter
        if err_cnt > 0 and not self._is_busy:
            self._select_errors_btn.set_text(tr("main.action.errors_count", count=err_cnt))
            if not self._select_errors_btn.winfo_ismapped():
                self._select_errors_btn.pack(side="left", padx=(0, scale_px(6)), before=self._select_icon_lbl)
        else:
            self._select_errors_btn.pack_forget()

        selected = [i for i in self._all_items if i.selected]
        sel_cnt = len(selected)
        sel_bytes = sum(i.total_size for i in selected)

        self._selected_stats_var.set(
            tr("main.stats.selected", count=sel_cnt, size=format_bytes(sel_bytes))
            if sel_cnt
            else tr("main.stats.selected_zero")
        )
        self._stats_var.set(tr("main.stats.totals", total=total, new=new_cnt))
        self._sum_tip._text = f"{self._selected_stats_var.get()}\n{self._stats_var.get()}"

        if sel_cnt > 0 and not self._is_busy:
            self._import_btn.set_text(tr("main.action.import_count", count=sel_cnt))
            self._import_btn.set_disabled(False)
            self._mark_dup_btn.set_disabled(False)
        else:
            self._import_btn.set_text(tr("main.action.import"))
            self._import_btn.set_disabled(True)
            self._mark_dup_btn.set_disabled(True)

        self._unmark_dup_btn.set_disabled(not (any(i.is_duplicate for i in selected) and not self._is_busy))
        self._refresh_focused_preview()

    def _refresh_focused_preview(self) -> None:
        it = self._focused_item
        if it is None:
            hint = tr("main.card.hint_default")
            self._item_info_full = ""
            self._dest_preview_full = ""
            self._item_info_var.set(hint)
            self._item_info_tip._text = hint
            self._dest_preview_var.set("")
            self._dest_preview_tip._text = ""
            if self._dest_preview_lbl.winfo_ismapped():
                self._dest_preview_lbl.pack_forget()
            return

        parts = [it.filename, format_bytes(it.total_size), it.taken_at.strftime("%Y-%m-%d %H:%M")]
        if it.camera_model:
            parts.append(it.camera_model)
        if it.is_duplicate:
            parts.append(tr("main.card.already_downloaded"))
        if it.is_missing_dest:
            parts.append(tr("main.card.missing_status"))
        if it.has_copy_error:
            err_msg = it.copy_error_message
            parts.append(f"{tr('main.card.copy_error')}: {err_msg}" if err_msg else tr("main.card.copy_error"))
        self._item_info_full = " • ".join(parts)
        self._item_info_tip._text = self._item_info_full

        recorded = self._recorded_destination_path(it)
        dest = recorded if recorded is not None else preview_destination(it, self.config_obj)
        suffix = f" (+ {it.companion.ext})" if it.companion else ""
        self._dest_preview_full = f"→ {dest}{suffix}"
        info_w = self._item_info_lbl.winfo_width()
        if info_w >= 40:
            self._fit_item_info_label(info_w)
        else:
            self._item_info_var.set(ellipsize_end(self._item_info_full, 96))
        if not self._dest_preview_lbl.winfo_ismapped():
            self._dest_preview_lbl.pack(fill="x", pady=(scale_px(1), 0))
        dest_w = self._dest_preview_lbl.winfo_width()
        if dest_w >= 40:
            self._fit_dest_preview_label(dest_w)
        else:
            self._dest_preview_var.set(ellipsize_middle(self._dest_preview_full, 40))
        self._dest_preview_tip._text = str(dest)

    def _update_dest_summary(self) -> None:
        photo_dir = self.config_obj.photo_dest_dir
        self._dest_photo_full = photo_dir
        self._fit_label_text(self._dest_photo_path_lbl, photo_dir, mode="middle")
        tip_lines = [f"{tr('settings.dest.photo')} {photo_dir}"]

        if self.config_obj.separate_video_dir and self.config_obj.video_dest_dir.strip():
            video_dir = self.config_obj.effective_video_dest_dir()
            self._dest_video_full = video_dir
            if not self._dest_video_row.winfo_ismapped():
                self._dest_video_row.pack(fill="x", pady=(scale_px(5), 0))
            self._fit_label_text(self._dest_video_path_lbl, video_dir, mode="middle")
            tip_lines.append(f"{tr('settings.dest.video')} {video_dir}")
        else:
            self._dest_video_full = ""
            self._dest_video_row.pack_forget()

        self._dest_tip._text = "\n".join(tip_lines)

    # ------------------------------------------------------------------ Import & Context Menu

    def _prompt_custom_label_if_needed(self, selected: list[MediaItem]) -> str | None:
        active_templates: list[str] = []
        if any(i.media_type != MediaType.VIDEO for i in selected):
            active_templates.extend(
                (self.config_obj.photo_subfolder_template, self.config_obj.photo_filename_template)
            )
        if any(i.media_type == MediaType.VIDEO for i in selected):
            active_templates.extend(
                (self.config_obj.video_subfolder_template, self.config_obj.video_filename_template)
            )
        if not template_uses_label(*active_templates):
            return ""

        dlg = LabelPromptDialog(
            parent=self,
            config=self.config_obj,
            sample_item=selected[0],
            initial_label=self.config_obj.last_custom_label,
        )
        self.wait_window(dlg)
        if dlg.result is None:
            return None
        custom_label = dlg.result
        self.config_obj.last_custom_label = custom_label
        if custom_label:
            self.config_obj.add_custom_label(custom_label)
        self.config_obj.save()
        return custom_label

    def _on_card_context_menu(self, item: MediaItem, event: tk.Event) -> str:
        self._focused_item = item
        self._refresh_focused_preview()

        targets = [i for i in self._all_items if i.selected] if item.selected else [item]
        dups = [i for i in targets if i.is_duplicate]

        menu: tk.Menu | None = getattr(self, "_card_context_menu", None)
        if menu is None or not menu.winfo_exists():
            menu = tk.Menu(self, tearoff=0)
            self._card_context_menu = menu

        menu.delete(0, "end")
        menu.configure(
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            activebackground=PALETTE["accent"],
            activeforeground=PALETTE.get("accent_fg", "#ffffff"),
            disabledforeground=PALETTE["muted"],
            font=ui_font(9),
        )

        mark_label = tr("main.card.menu.mark_one") if len(targets) == 1 else tr("main.action.mark_downloaded")
        menu.add_command(
            label=mark_label,
            state="normal" if (targets and not self._is_busy) else "disabled",
            command=lambda t=list(targets): self._prompt_and_mark_downloaded(t),
        )
        menu.add_command(
            label=tr("main.action.unmark_downloaded"),
            state="normal" if (dups and not self._is_busy) else "disabled",
            command=lambda t=list(dups): self._prompt_and_unmark_downloaded(t),
        )
        popup_context_menu(menu, self, event.x_root, event.y_root)
        return "break"

    def _on_mark_downloaded_clicked(self) -> None:
        if self._is_busy or not self._all_items:
            return
        selected = [i for i in self._all_items if i.selected]
        if not selected:
            return
        self._prompt_and_mark_downloaded(selected)

    def _prompt_and_mark_downloaded(self, targets: list[MediaItem]) -> None:
        if self._is_busy or not targets:
            return
        if not messagebox.askyesno(
            tr("main.mark.confirm_title"),
            tr("main.mark.confirm_body", count=len(targets)),
            parent=self,
        ):
            return
        custom_label = self._prompt_custom_label_if_needed(targets)
        if custom_label is None:
            return
        self._apply_mark_downloaded(targets, custom_label=custom_label)

    def _apply_mark_downloaded(self, items_to_mark: list[MediaItem], *, custom_label: str = "") -> None:
        mark_items_as_imported(
            items_to_mark,
            history=self.history,
            config=self.config_obj,
            custom_label=custom_label,
            require_selected=False,
        )
        if self._filter_var.get() == "new":
            self._apply_filters()
            return
        for card in self._cards.values():
            self._sync_card_visual(card)
        self._update_counters()

    def _on_unmark_downloaded_clicked(self) -> None:
        if self._is_busy or not self._all_items:
            return
        dups = [i for i in self._all_items if i.selected and i.is_duplicate]
        if not dups:
            return
        self._prompt_and_unmark_downloaded(dups)

    def _prompt_and_unmark_downloaded(self, targets: list[MediaItem]) -> None:
        if self._is_busy or not targets:
            return
        if not messagebox.askyesno(
            tr("main.unmark.confirm_title"),
            tr("main.unmark.confirm_body", count=len(targets)),
            parent=self,
        ):
            return
        self._apply_unmark_downloaded(targets)

    def _apply_unmark_downloaded(self, items_to_unmark: list[MediaItem]) -> None:
        unmark_items_as_imported(items_to_unmark, history=self.history, require_selected=False)
        if self._filter_var.get() == "new":
            self._apply_filters()
            return
        for card in self._cards.values():
            self._sync_card_visual(card)
        self._update_counters()

    def _on_import_clicked(self) -> None:
        if self._is_busy or not self._all_items:
            return
        selected = [i for i in self._all_items if i.selected]
        if not selected:
            return

        dup_items = [i for i in selected if i.is_duplicate]
        force_reimport = False
        if dup_items:
            if len(dup_items) == len(selected):
                if not messagebox.askyesno(
                    tr("main.reimport.confirm_title"),
                    tr("main.reimport.confirm_body", count=len(selected)),
                    parent=self,
                ):
                    return
                force_reimport = True
            else:
                ans = messagebox.askyesnocancel(
                    tr("main.reimport.mixed_confirm_title"),
                    tr(
                        "main.reimport.mixed_confirm_body",
                        dup_count=len(dup_items),
                        total=len(selected),
                        new_count=len(selected) - len(dup_items),
                    ),
                    parent=self,
                )
                if ans is None:
                    return
                force_reimport = bool(ans)

        label_targets = selected if force_reimport else [i for i in selected if not i.is_duplicate]
        custom_label = self._prompt_custom_label_if_needed(label_targets)
        if custom_label is None:
            return

        self._is_busy = True
        self.thumbs.pause()
        self._import_btn.set_disabled(True)
        self._import_cancel = threading.Event()
        cancel = self._import_cancel
        gphoto_port = self._active_source.gphoto_port if self._active_source else None

        self._show_progress(tr("main.status.preparing_import"), 0.0, indeterminate=False)

        def _on_prog(prog: ImportProgress) -> None:
            def _ui() -> None:
                msg, pct = self._format_import_status(prog)
                self._show_progress(msg, pct, indeterminate=False)

            self._post_ui(_ui)

        def _worker() -> None:
            summary: ImportSummary | None = None
            err_msg: str | None = None
            try:
                self.thumbs.wait_until_wpd_idle(timeout=15.0, cancel=cancel)
                if cancel.is_set():
                    summary = ImportSummary(cancelled=True)
                else:
                    summary = run_import(
                        self._all_items,
                        config=self.config_obj,
                        history=self.history,
                        exiftool=self.exiftool,
                        gphoto_port=gphoto_port,
                        wpd_session=self.thumbs.get_wpd_session(),
                        force_reimport=force_reimport,
                        skip_duplicates=True,
                        custom_label=custom_label,
                        cancel=cancel,
                        on_progress=_on_prog,
                    )
            except Exception as exc:
                err_msg = str(exc) or exc.__class__.__name__

            def _done() -> None:
                self._is_busy = False
                self._import_cancel = None
                self._hide_progress()

                if err_msg or summary is None:
                    messagebox.showerror(
                        tr("main.err.import_title"),
                        err_msg or tr("main.err.unknown"),
                        parent=self,
                    )
                    self._update_counters()
                    if not self._closing:
                        self.thumbs.resume()
                        self._schedule_visible_thumbs()
                    return

                if self._filter_var.get() in ("new", "errors", "missing"):
                    self._apply_filters()
                else:
                    for card in self._cards.values():
                        self._sync_card_visual(card)
                    self._update_counters()
                if not self._closing:
                    self.thumbs.resume()
                    self._schedule_visible_thumbs()

                parts = [tr("main.import.summary.imported", count=summary.imported_count)]
                if summary.skipped_duplicates:
                    parts.append(tr("main.import.summary.dup_skipped", count=summary.skipped_duplicates))
                if summary.skipped_collisions:
                    parts.append(tr("main.import.summary.col_skipped", count=summary.skipped_collisions))
                if summary.failed_count:
                    parts.append(tr("main.import.summary.errors", count=summary.failed_count))
                if summary.cancelled:
                    parts.append(tr("main.import.summary.cancelled"))

                msg = " • ".join(parts)
                if summary.errors:
                    messagebox.showwarning(
                        tr("main.import.done_with_errors"),
                        f"{msg}\n\n" + "\n".join(summary.errors[:10]),
                        parent=self,
                    )
                else:
                    messagebox.showinfo(tr("main.import.done"), msg, parent=self)

            self._post_ui(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_cancel_op_clicked(self) -> None:
        if self._scan_cancel:
            self._scan_cancel.set()
        if self._import_cancel:
            self._import_cancel.set()

    # ------------------------------------------------------------------ Progress, Theme, Dialogs, Close

    def _format_import_status(self, prog: ImportProgress) -> tuple[str, float]:
        if prog.total_bytes > 0:
            pct = min(100.0, prog.bytes_copied / prog.total_bytes * 100.0)
        elif prog.total_files > 0:
            pct = min(100.0, prog.copied_files / prog.total_files * 100.0)
        else:
            pct = 0.0
        speed_str = tr("unit.speed", size=format_bytes(int(prog.speed_bps))) if prog.speed_bps > 0 else "—"
        eta_str = format_eta(prog.eta_seconds)
        msg = (
            tr(
                "main.import.progress_line",
                copied=prog.copied_files,
                total=prog.total_files,
                speed=speed_str,
                eta=eta_str,
            )
            + f" • {prog.current_filename}"
        )
        return msg, pct

    def _show_progress(self, text: str, percent: float, *, indeterminate: bool) -> None:
        self._progress_text_var.set(text)
        if indeterminate:
            self._progress_bar.configure(mode="indeterminate")
            self._progress_bar.start(12)
        else:
            self._progress_bar.stop()
            self._progress_bar.configure(mode="determinate", value=max(0.0, min(100.0, percent)))
        if self._status_idle_frame.winfo_ismapped():
            self._status_idle_frame.pack_forget()
        if not self._status_busy_frame.winfo_ismapped():
            self._status_busy_frame.pack(fill="x")

    def _hide_progress(self) -> None:
        self._progress_bar.stop()
        if self._status_busy_frame.winfo_ismapped():
            self._status_busy_frame.pack_forget()
        if not self._status_idle_frame.winfo_ismapped():
            self._status_idle_frame.pack(fill="x")

    def apply_current_theme(self) -> None:
        apply_theme(self, self.config_obj.theme)

        # Sidebar
        self._sidebar.configure(background=PALETTE["sidebar"])
        self._sb_top.configure(background=PALETTE["sidebar"])
        self._sb_title_lbl.configure(background=PALETTE["sidebar"], foreground=PALETTE["text"])
        self._sb_devices_hdr.configure(background=PALETTE["sidebar"], foreground=PALETTE["muted"])
        self._devices_container.configure(background=PALETTE["sidebar"])
        self._sb_folders_hdr.configure(background=PALETTE["sidebar"], foreground=PALETTE["muted"])
        self._recent_container.configure(background=PALETTE["sidebar"])
        self._sb_spacer.configure(background=PALETTE["sidebar"])
        self._dest_hdr_row.configure(background=PALETTE["sidebar"])
        self._sb_dest_hdr.configure(background=PALETTE["sidebar"], foreground=PALETTE["muted"])
        self._refresh_btn.refresh(bg=PALETTE["sidebar"])
        self._choose_import_btn.refresh(bg=PALETTE["sidebar"])
        self._open_dest_btn.refresh(bg=PALETTE["sidebar"])
        self._choose_dest_btn.refresh(bg=PALETTE["sidebar"])

        self._dest_card.configure(background=PALETTE["surface"], highlightbackground=PALETTE["border"])
        for f in (self._dest_photo_row, self._dest_video_row):
            f.configure(background=PALETTE["surface"])
        for b in (self._dest_photo_tag_box, self._dest_video_tag_box):
            b.configure(background=PALETTE["surface_alt"])
        for t in (self._dest_photo_tag, self._dest_video_tag):
            t.configure(background=PALETTE["surface_alt"], foreground=PALETTE["muted"])
        for p in (self._dest_photo_path_lbl, self._dest_video_path_lbl):
            p.configure(background=PALETTE["surface"], foreground=PALETTE["text"])

        # Main top bars
        self._main_area.configure(background=PALETTE["bg"])
        self._top_bar.configure(background=PALETTE["surface"])
        self._top_action_col.configure(background=PALETTE["surface"])
        self._mark_dup_btn.refresh(bg=PALETTE["surface"])
        self._unmark_dup_btn.refresh(bg=PALETTE["surface"])
        self._import_btn.refresh(bg=PALETTE["surface"])
        self._help_btn.refresh(bg=PALETTE["surface"])
        self._source_pill.configure(background=PALETTE["surface_alt"], highlightbackground=PALETTE["border"])
        self._source_sep_lbl.configure(background=PALETTE["surface_alt"], foreground=PALETTE["border_strong"])
        self._source_copy_btn.refresh(bg=PALETTE["surface_alt"])
        self._source_open_btn.refresh(bg=PALETTE["surface_alt"])
        self._update_source_path_bar()
        self._top_sep1.configure(background=PALETTE["border"])

        # Search row & drawer
        self._search_row.configure(background=PALETTE["surface"])
        self._search_bar.refresh()
        self._filters_toggle_btn.refresh(bg=PALETTE["surface"])
        self._settings_btn.refresh(bg=PALETTE["surface"])
        self._filters_drawer.configure(background=PALETTE["surface_alt"])
        for r in self._drawer_rows:
            r.configure(background=PALETTE["surface_alt"])
        for l in self._drawer_labels:
            l.configure(background=PALETTE["surface_alt"], foreground=PALETTE["muted"])
        for b in self._drawer_btns:
            b.refresh(bg=PALETTE["surface_alt"])

        # Chips row
        self._chips_row.configure(background=PALETTE["bg"])
        self._chips_left.configure(background=PALETTE["bg"])
        self._select_right.configure(background=PALETTE["bg"])
        self._select_right_spacer.configure(background=PALETTE["bg"])
        self._refresh_toolbar_icons()
        for chip in self._filter_chips.values():
            chip.refresh()
        self._select_errors_btn.refresh(bg=PALETTE["bg"])

        # Center empty & grid
        self._center_frame.configure(background=PALETTE["bg"])
        self._empty_frame.configure(background=PALETTE["bg"])
        self._inner_empty.configure(background=PALETTE["bg"])
        self._empty_title_lbl.configure(background=PALETTE["bg"], foreground=PALETTE["text"])
        self._empty_desc_lbl.configure(background=PALETTE["bg"], foreground=PALETTE["muted"])
        self._empty_open_btn.refresh(bg=PALETTE["bg"])
        self._refresh_empty_icon()
        self._grid_container.configure(background=PALETTE["bg"])
        self._canvas.configure(background=PALETTE["bg"])

        # Unified global bottom status bar
        self._global_status_sep.configure(background=PALETTE["border"])
        self._global_status_bar.configure(background=PALETTE["surface"])
        self._global_status_left.configure(background=PALETTE["surface"])
        self._global_status_right.configure(background=PALETTE["surface"])
        self._version_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["muted"])
        self._status_idle_frame.configure(background=PALETTE["surface"])
        self._info_col.configure(background=PALETTE["surface"])
        self._item_info_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["text"])
        self._dest_preview_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["muted"])
        self._action_col.configure(background=PALETTE["surface"])
        self._sum_pill.configure(background=PALETTE["surface_alt"], highlightbackground=PALETTE["border"])
        self._sum_sel_lbl.configure(background=PALETTE["surface_alt"], foreground=PALETTE["text"])
        self._status_busy_frame.configure(background=PALETTE["surface"])
        self._progress_col.configure(background=PALETTE["surface"])
        self._progress_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["text"])
        self._cancel_op_btn.refresh(bg=PALETTE["surface"])

        self._apply_sources(self._sources)
        self._rebuild_recent_list()
        self._rebuild_grid()
        if self._help_dlg is not None and self._help_dlg.winfo_exists():
            self._help_dlg.apply_current_theme()

    def _on_help_clicked(self) -> None:
        if self._help_dlg is not None and self._help_dlg.winfo_exists():
            self._help_dlg.deiconify()
            self._help_dlg.lift()
            self._help_dlg.focus_set()
            return
        self._help_dlg = HelpDialog(parent=self, config=self.config_obj)

    def _start_startup_update_check(self) -> None:
        self._startup_update_after_id = None
        if self._closing or not self.config_obj.check_updates_on_startup:
            return

        def worker() -> None:
            try:
                result = check_for_updates(current_version=__version__, repo_url=APP_REPO_URL)
            except Exception:
                return
            if result.has_update:
                self._post_ui(lambda r=result: self._show_startup_update_dialog(r))

        threading.Thread(target=worker, daemon=True, name="startup-update-check").start()

    def _show_startup_update_dialog(self, result: UpdateCheckResult) -> None:
        if self._closing or not self.winfo_exists() or not result.has_update:
            return
        if self._update_dlg is not None and self._update_dlg.winfo_exists():
            self._update_dlg.deiconify()
            self._update_dlg.lift()
            return
        self._update_dlg = UpdateAvailableDialog(self, result)

    def _on_settings_clicked(self, *, initial_tab: int = 0, initial_page: str | None = None) -> None:
        if self._settings_dlg is not None and self._settings_dlg.winfo_exists():
            if initial_page:
                self._settings_dlg._select_page(initial_page)
            self._settings_dlg.deiconify()
            self._settings_dlg.lift()
            self._settings_dlg.focus_set()
            return

        prev_pair = self.config_obj.pair_raw_jpeg
        prev_cam_only = self.config_obj.scan_camera_folders_only
        prev_ignore_sys = self.config_obj.ignore_system_and_hidden_dirs
        prev_local_subfolders = self.config_obj.include_local_subfolders
        prev_hist = self.history.count()
        prev_theme = self.config_obj.theme

        def _changed() -> None:
            nonlocal prev_pair, prev_cam_only, prev_ignore_sys, prev_local_subfolders, prev_hist, prev_theme
            self._rebuild_recent_list()
            self._update_dest_summary()
            self._refresh_focused_preview()
            self._refresh_card_new_names()
            if self.config_obj.theme != prev_theme:
                prev_theme = self.config_obj.theme
                self.apply_current_theme()
            cur_hist = self.history.count()
            if cur_hist == 0 and prev_hist > 0:
                for it in self._all_items:
                    for sub in it.all_files:
                        sub.is_duplicate = False
                        sub.duplicate_dest = ""
                        sub.dest_missing = False
                self._apply_filters()
                self._refresh_focused_preview()
            prev_hist = cur_hist

            need_rescan = (
                self.config_obj.pair_raw_jpeg != prev_pair
                or self.config_obj.scan_camera_folders_only != prev_cam_only
                or self.config_obj.ignore_system_and_hidden_dirs != prev_ignore_sys
                or self.config_obj.include_local_subfolders != prev_local_subfolders
            )
            if need_rescan:
                local_only_change = (
                    self.config_obj.include_local_subfolders != prev_local_subfolders
                    and self.config_obj.pair_raw_jpeg == prev_pair
                    and self.config_obj.scan_camera_folders_only == prev_cam_only
                    and self.config_obj.ignore_system_and_hidden_dirs == prev_ignore_sys
                )
                prev_pair = self.config_obj.pair_raw_jpeg
                prev_cam_only = self.config_obj.scan_camera_folders_only
                prev_ignore_sys = self.config_obj.ignore_system_and_hidden_dirs
                prev_local_subfolders = self.config_obj.include_local_subfolders
                if self._active_source and not self._is_busy:
                    if not local_only_change or self._active_source.source_type == SourceType.FOLDER:
                        self._start_scan(self._active_source)

        self._settings_dlg = SettingsDialog(
            parent=self,
            config=self.config_obj,
            history=self.history,
            on_changed=_changed,
            thumbs=self.thumbs,
            initial_tab=initial_tab,
            initial_page=initial_page,
        )

    def _on_open_dest_clicked(self) -> None:
        dest = Path(self.config_obj.photo_dest_dir).expanduser()
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if not open_in_file_manager(dest):
            messagebox.showinfo(tr("main.dest.info_title"), str(dest), parent=self)

    def restart_after_update(self, relaunch_fn: Callable[[], None]) -> None:
        self._on_close()
        relaunch_fn()

    def _on_close(self) -> None:
        self._closing = True
        for attr in (
            "_startup_update_after_id",
            "_sash_save_after_id",
            "_ui_queue_after_id",
            "_poll_devices_after_id",
            "_init_folder_after_id",
            "_sash_arm_after_id",
        ):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._cancel_viewport_timers()
        self._geom_tracker.dispose()
        self.thumbs.pause()
        if self._help_dlg is not None and self._help_dlg.winfo_exists():
            self._help_dlg.save_geometry()
        sash_changed = False
        cur_sash = self._current_sidebar_width()
        if (
            cur_sash is not None
            and abs(cur_sash - self._initial_sidebar_px) > 1
            and cur_sash != self.config_obj.sidebar_width
        ):
            self.config_obj.sidebar_width = cur_sash
            sash_changed = True
        geom_saved = self._geom_tracker.save_now()
        if sash_changed and not geom_saved:
            self.config_obj.save()

        if self._scan_cancel:
            self._scan_cancel.set()
        if self._import_cancel:
            self._import_cancel.set()
        self._thumb_pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()
