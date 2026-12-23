"""Main Tkinter window for Just Photo Copier."""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import ttk
from typing import Callable
from urllib.parse import urlparse
from urllib.request import url2pathname

from .. import APP_NAME, APP_REPO_URL, __version__
from ..config import AppConfig
from ..devices import discover_all_sources, format_bytes, format_eta, mount_block_device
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
    configure_hidpi,
    load_app_icons,
    load_windows_icon_path,
    pick_directory,
    scale_px,
)

_CARD_WIDTH = 182
_THUMB_W = 168
_THUMB_H = 122


class _CardRef:
    """Holds widget references for one thumbnail card in the grid."""

    def __init__(
        self,
        item: MediaItem,
        seq: int,
        frame: tk.Frame,
        img_label: tk.Label,
        var: tk.BooleanVar,
        dup_badge: tk.Label,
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
        self.img_label = img_label
        self.var = var
        self.dup_badge = dup_badge
        self.missing_badge = missing_badge
        self.missing_tip = missing_tip
        self.err_badge = err_badge
        self.err_tip = err_tip
        self.name_lbl = name_lbl
        self.meta_lbl = meta_lbl
        self.subfolder_lbl = subfolder_lbl
        self.new_name_lbl = new_name_lbl
        self.canvas_id = canvas_id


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

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)

        ttk.Label(
            outer,
            text=tr("label_dlg.prompt"),
            font=("Sans", 10, "bold"),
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
            width=42,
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
            selectforeground="#ffffff",
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            relief="flat",
            font=("Sans", 9),
        )
        self._suggest_box.pack(fill="x", expand=True)
        self._suggest_box.bind("<ButtonRelease-1>", self._on_suggest_click)
        self._suggest_box.bind("<Return>", self._on_suggest_return)

        self._preview_var = tk.StringVar(value="")
        self._preview_lbl = ttk.Label(
            outer,
            textvariable=self._preview_var,
            style="Muted.TLabel",
            wraplength=scale_px(440),
        )
        self._preview_lbl.pack(anchor="w", pady=(4, 12))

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
                self._suggest_frame.pack(fill="x", before=self._preview_lbl, pady=(0, 4))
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
    """Primary Tkinter application window."""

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
        min_w = scale_px(920)
        min_h = scale_px(600)
        self.minsize(min_w, min_h)
        apply_saved_window_geometry(
            self,
            width=config.window_width,
            height=config.window_height,
            x=config.window_x,
            y=config.window_y,
            min_width=min_w,
            min_height=min_h,
            default_width=1180,
            default_height=760,
        )
        apply_theme(self, config.theme)
        self._card_width = scale_px(_CARD_WIDTH)
        self._card_height = scale_px(230)
        self._thumb_w = scale_px(_THUMB_W)
        self._thumb_h = scale_px(_THUMB_H)
        self._app_icons = load_app_icons()
        win_ico_applied = False
        if sys.platform == "win32":
            ico_path = load_windows_icon_path()
            if ico_path is not None:
                try:
                    self.iconbitmap(default=str(ico_path))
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
        self._update_dlg: UpdateAvailableDialog | None = None
        self._startup_update_after_id: str | None = None
        self._sash_ready = False
        self._sash_restored = False
        self._sash_save_after_id: str | None = None
        self._initial_sidebar_px = scale_px(275) if config.sidebar_width == 275 else config.sidebar_width
        self._no_devices_lbl: ttk.Label | None = None

        self._sources: list[MediaSource] = []
        self._last_source_sig: list[tuple[str, bool]] = []
        self._active_source: MediaSource | None = None
        self._all_items: list[MediaItem] = []
        self._visible_items: list[MediaItem] = []
        self._focused_item: MediaItem | None = None
        self._selection_anchor: MediaItem | None = None

        self._cards: dict[str, _CardRef] = {}
        self._photo_images: dict[str, tk.PhotoImage] = {}
        self._thumb_requested: set[str] = set()
        self._current_cols = 4

        self._filter_var = tk.StringVar(value="all")
        self._search_var = tk.StringVar(value="")
        self._reimport_var = tk.BooleanVar(value=not config.skip_duplicates)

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
        self._refresh_sources()
        self._update_dest_summary()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F1>", lambda _e: self._on_help_clicked())
        self.bind("<space>", self._on_space_pressed)
        self.bind("<Control-a>", self._on_select_all_pressed)
        self.bind("<Control-A>", self._on_select_all_pressed)
        if sys.platform == "darwin":
            self.bind("<Command-a>", self._on_select_all_pressed)
            self.bind("<Command-A>", self._on_select_all_pressed)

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
        self._paned = ttk.PanedWindow(self, orient="horizontal")
        self._paned.pack(fill="both", expand=True)

        self._sidebar = self._build_sidebar(self._paned)
        main_area = self._build_main_area(self._paned)
        self._paned.add(self._sidebar, weight=0)
        self._paned.add(main_area, weight=1)

        self._paned.bind("<Configure>", self._on_paned_configure, add="+")
        self._paned.bind(
            "<ButtonRelease-1>",
            lambda _e: self._schedule_save_sidebar_width(delay_ms=20),
            add="+",
        )
        self._sidebar.bind("<Configure>", self._on_sidebar_configure, add="+")

    def _restore_window_maximized(self) -> None:
        if not self._closing and self.winfo_exists():
            apply_window_maximized(self)

    def _save_window_geometry(self, w: int, h: int, x: int, y: int) -> None:
        self.config_obj.window_width = max(scale_px(920), int(w))
        self.config_obj.window_height = max(scale_px(600), int(h))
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
        min_sb = scale_px(180)
        if total_width >= scale_px(480):
            return max(min_sb, min(int(requested), total_width - scale_px(280)))
        return max(min_sb, int(requested))

    def _desired_sidebar_width(self) -> int:
        if self.config_obj.sidebar_width == 275:
            return scale_px(275)
        return self.config_obj.sidebar_width

    def _restore_sidebar_width(self) -> None:
        if self._closing or not self.winfo_exists():
            return
        try:
            paned_w = self._paned.winfo_width()
            if paned_w <= scale_px(360):
                self._sash_restored = False
                return
            target = self._clamped_sidebar_width(
                self._desired_sidebar_width(),
                total_width=paned_w,
            )
            self._initial_sidebar_px = target
            self._paned.sashpos(0, target)
            self._update_sidebar_wraplengths(sidebar_width=target)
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

    def _on_sidebar_configure(self, event: tk.Event) -> None:
        self._update_sidebar_wraplengths(sidebar_width=getattr(event, "width", None))
        if self._sash_ready:
            self._schedule_save_sidebar_width()

    def _update_sidebar_wraplengths(self, sidebar_width: int | None = None) -> None:
        min_wrap = scale_px(120)
        pad_lbl = scale_px(4)
        if hasattr(self, "_sum_dest_lbl") and self._sum_dest_lbl.winfo_exists():
            lbl_w = self._sum_dest_lbl.winfo_width()
            if lbl_w > scale_px(20):
                dest_wrap = max(min_wrap, lbl_w - pad_lbl)
            else:
                sb_w = sidebar_width if sidebar_width and sidebar_width > scale_px(40) else self._desired_sidebar_width()
                dest_wrap = max(min_wrap, sb_w - scale_px(44))
            try:
                if int(self._sum_dest_lbl.cget("wraplength")) != dest_wrap:
                    self._sum_dest_lbl.configure(wraplength=dest_wrap)
            except (tk.TclError, ValueError):
                pass
        if self._no_devices_lbl is not None and self._no_devices_lbl.winfo_exists():
            dev_w = self._devices_container.winfo_width()
            if dev_w > scale_px(20):
                dev_wrap = max(min_wrap, dev_w - pad_lbl)
            else:
                sb_w = sidebar_width if sidebar_width and sidebar_width > scale_px(40) else self._desired_sidebar_width()
                dev_wrap = max(min_wrap, sb_w - scale_px(24))
            try:
                if int(self._no_devices_lbl.cget("wraplength")) != dev_wrap:
                    self._no_devices_lbl.configure(wraplength=dev_wrap)
            except (tk.TclError, ValueError):
                pass

    def _current_sidebar_width(self) -> int | None:
        min_sb = scale_px(180)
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
        if (
            cur is not None
            and abs(cur - self._initial_sidebar_px) > 1
            and cur != self.config_obj.sidebar_width
        ):
            self.config_obj.sidebar_width = cur
            self._initial_sidebar_px = cur
            self.config_obj.save()

    def _build_sidebar(self, parent: tk.Misc) -> ttk.Frame:
        win_w = scale_px(1180) if self.config_obj.window_width == 1180 and self.config_obj.window_x is None else self.config_obj.window_width
        initial_w = self._clamped_sidebar_width(
            self._desired_sidebar_width(),
            total_width=win_w,
        )
        self._initial_sidebar_px = initial_w
        sb = ttk.Frame(parent, style="Sidebar.TFrame", width=initial_w, padding=scale_px(10))
        sb.pack_propagate(False)

        # Header
        top = ttk.Frame(sb, style="Sidebar.TFrame")
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text=tr("main.sidebar.title"), style="Sidebar.TLabel", font=("Sans", 12, "bold")).pack(side="left")
        ref_btn = ttk.Button(top, text="↻", width=3, command=self._refresh_sources)
        ref_btn.pack(side="right")
        ToolTip(ref_btn, tr("main.sidebar.refresh_tip"))

        # Devices & Cameras
        ttk.Label(sb, text=tr("main.sidebar.devices_hdr"), style="Section.TLabel").pack(anchor="w", pady=(4, 4))
        self._devices_container = ttk.Frame(sb, style="Sidebar.TFrame")
        self._devices_container.pack(fill="x", pady=(0, 8))
        self._devices_container.bind("<Configure>", lambda _e: self._update_sidebar_wraplengths(), add="+")

        # Folders
        ttk.Label(sb, text=tr("main.sidebar.folders_hdr"), style="Section.TLabel").pack(anchor="w", pady=(6, 4))
        self._choose_import_btn = ttk.Button(sb, text=tr("main.sidebar.choose_folder"), command=self._choose_source_folder)
        self._choose_import_btn.pack(fill="x", pady=(0, 4))
        self._recent_container = ttk.Frame(sb, style="Sidebar.TFrame")
        self._recent_container.pack(fill="x", pady=(0, 8))
        self._rebuild_recent_list()

        # Filters
        ttk.Label(sb, text=tr("main.sidebar.filter_hdr"), style="Section.TLabel").pack(anchor="w", pady=(6, 4))
        self._filter_buttons: dict[str, ttk.Radiobutton] = {}
        self._filter_labels_base = {
            "all": tr("main.filter.all"),
            "new": tr("main.filter.new"),
            "errors": tr("main.filter.errors"),
            "photo": tr("main.filter.photo"),
            "video": tr("main.filter.video"),
        }
        for key, title in self._filter_labels_base.items():
            rb = ttk.Radiobutton(
                sb,
                text=f"{title} (0)",
                value=key,
                variable=self._filter_var,
                style="Sidebar.TRadiobutton",
                command=self._apply_filters,
            )
            rb.pack(fill="x", anchor="w")
            self._filter_buttons[key] = rb

        # Spacer + Destination root folder + Summary card
        ttk.Frame(sb, style="Sidebar.TFrame").pack(fill="both", expand=True)

        ttk.Label(sb, text=tr("main.sidebar.dest_hdr"), style="Section.TLabel").pack(anchor="w", pady=(6, 4))
        self._dest_card = tk.Frame(
            sb,
            background=PALETTE["surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=8,
            pady=6,
        )
        self._dest_card.pack(fill="x", pady=(0, 4))
        self._dest_summary_var = tk.StringVar(value="")
        self._sum_dest_lbl = tk.Label(
            self._dest_card,
            textvariable=self._dest_summary_var,
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=("Sans", 9),
            anchor="w",
            wraplength=max(scale_px(120), initial_w - scale_px(44)),
            justify="left",
        )
        self._sum_dest_lbl.pack(fill="x")
        self._sum_dest_lbl.bind("<Configure>", lambda _e: self._update_sidebar_wraplengths(), add="+")
        self._dest_tip = ToolTip(self._dest_card, "")

        self._choose_dest_btn = ttk.Button(
            sb,
            text=tr("main.sidebar.choose_dest"),
            command=lambda: self._on_settings_clicked(initial_tab=0),
        )
        self._choose_dest_btn.pack(fill="x", pady=(0, scale_px(4)))
        ToolTip(self._choose_dest_btn, tr("main.sidebar.dest_tip"))

        self._open_dest_btn = ttk.Button(
            sb,
            text=tr("main.status.open_folder"),
            command=self._on_open_dest_clicked,
        )
        self._open_dest_btn.pack(fill="x", pady=(0, scale_px(8)))

        self._sum_card = tk.Frame(
            sb,
            background=PALETTE["surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        self._sum_card.pack(fill="x", pady=(0, 0))

        self._selected_stats_var = tk.StringVar(value=tr("main.stats.selected_zero"))
        self._stats_var = tk.StringVar(value=tr("main.stats.totals", total=0, new=0))

        self._sum_sel_lbl = tk.Label(
            self._sum_card,
            textvariable=self._selected_stats_var,
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            font=("Sans", 10, "bold"),
            anchor="w",
        )
        self._sum_sel_lbl.pack(fill="x")
        self._sum_stats_lbl = tk.Label(
            self._sum_card,
            textvariable=self._stats_var,
            background=PALETTE["surface"],
            foreground=PALETTE["muted"],
            font=("Sans", 9),
            anchor="w",
        )
        self._sum_stats_lbl.pack(fill="x", pady=(2, 0))

        return sb

    def _build_main_area(self, parent: tk.Misc) -> ttk.Frame:
        main = ttk.Frame(parent)

        # Top bar row 1: Source title, settings, help
        top_bar = ttk.Frame(main, style="Toolbar.TFrame", padding=(scale_px(10), scale_px(8), scale_px(10), scale_px(4)))
        top_bar.pack(fill="x")

        self._source_title_var = tk.StringVar(value=tr("main.source.select_prompt"))
        ttk.Label(top_bar, textvariable=self._source_title_var, style="SurfaceMuted.TLabel").pack(
            side="left", fill="x", expand=True
        )

        ttk.Button(top_bar, text=tr("main.settings.btn"), command=self._on_settings_clicked).pack(
            side="left", padx=(0, scale_px(6))
        )
        help_btn = ttk.Button(top_bar, text=tr("main.help.btn"), command=self._on_help_clicked)
        help_btn.pack(side="left")
        ToolTip(help_btn, tr("main.help.tip"))

        # Top bar row 2: Selection controls (left) & import actions (right)
        action_bar = ttk.Frame(main, style="Toolbar.TFrame", padding=(10, 4, 10, 8))
        action_bar.pack(fill="x")

        left_col = ttk.Frame(action_bar, style="Toolbar.TFrame")
        left_col.pack(side="left", anchor="n")
        left_row1 = ttk.Frame(left_col, style="Toolbar.TFrame")
        left_row1.pack(anchor="w")
        ttk.Button(left_row1, text=tr("main.action.new"), command=lambda: self._set_selection_mode("new")).pack(side="left", padx=(0, 4))
        ttk.Button(left_row1, text=tr("main.action.all"), command=lambda: self._set_selection_mode("all")).pack(side="left", padx=(0, 4))
        ttk.Button(left_row1, text=tr("main.action.none"), command=lambda: self._set_selection_mode("none")).pack(side="left")

        left_row2 = ttk.Frame(left_col, style="Toolbar.TFrame")
        left_row2.pack(anchor="w", pady=(4, 0))
        self._select_errors_btn = ttk.Button(
            left_row2,
            text=tr("main.action.errors"),
            state="disabled",
            command=lambda: self._set_selection_mode("errors"),
        )
        self._select_errors_btn.pack(side="left")
        ToolTip(self._select_errors_btn, tr("main.action.errors_tip"))

        self._select_missing_btn = ttk.Button(
            left_row2,
            text=tr("main.action.missing"),
            state="disabled",
            command=lambda: self._set_selection_mode("missing"),
        )
        self._select_missing_btn.pack(side="left", padx=(4, 0))
        ToolTip(self._select_missing_btn, tr("main.action.missing_tip"))

        ttk.Frame(action_bar, style="Toolbar.TFrame").pack(side="left", fill="x", expand=True)

        right_col = ttk.Frame(action_bar, style="Toolbar.TFrame")
        right_col.pack(side="right", anchor="n")
        right_row1 = ttk.Frame(right_col, style="Toolbar.TFrame")
        right_row1.pack(fill="x")

        self._mark_dup_btn = ttk.Button(
            right_row1,
            text=tr("main.action.mark_downloaded"),
            state="disabled",
            command=self._on_mark_downloaded_clicked,
        )
        self._mark_dup_btn.pack(side="left", padx=(0, 4))
        ToolTip(self._mark_dup_btn, tr("main.action.mark_downloaded_tip"))

        self._unmark_dup_btn = ttk.Button(
            right_row1,
            text=tr("main.action.unmark_downloaded"),
            state="disabled",
            command=self._on_unmark_downloaded_clicked,
        )
        self._unmark_dup_btn.pack(side="left", padx=(0, 6))
        ToolTip(self._unmark_dup_btn, tr("main.action.unmark_downloaded_tip"))

        self._import_btn = ttk.Button(
            right_row1,
            text=tr("main.action.import"),
            style="Accent.TButton",
            state="disabled",
            command=self._on_import_clicked,
        )
        self._import_btn.pack(side="left")

        right_row2 = ttk.Frame(right_col, style="Toolbar.TFrame")
        right_row2.pack(fill="x", pady=(4, 0))
        self._reimport_chk = ttk.Checkbutton(
            right_row2,
            text=tr("main.action.reimport"),
            variable=self._reimport_var,
            style="Toolbar.TCheckbutton",
            command=self._on_reimport_toggled,
        )
        self._reimport_chk.pack(side="right")
        ToolTip(self._reimport_chk, tr("main.action.reimport_tip"))

        # Search row placed right underneath the filter/selection action bar
        self._search_bar = ttk.Frame(
            main,
            style="Toolbar.TFrame",
            padding=(scale_px(10), scale_px(2), scale_px(10), scale_px(8)),
        )
        self._search_bar.pack(fill="x")
        self._search_btn = ttk.Button(
            self._search_bar,
            text=tr("main.search.btn"),
            command=self._apply_filters,
        )
        self._search_btn.pack(side="left", padx=(0, scale_px(6)))
        self._search_entry = ttk.Entry(self._search_bar, textvariable=self._search_var, width=40)
        self._search_entry.pack(side="left")
        self._search_entry.bind("<Return>", self._on_search_enter)
        self._search_entry.bind("<KP_Enter>", self._on_search_enter)

        ttk.Separator(main, orient="horizontal").pack(fill="x")

        # Center area: stack-like swap between empty message and scrollable grid
        self._center_frame = ttk.Frame(main)
        self._center_frame.pack(fill="both", expand=True)

        self._empty_frame = ttk.Frame(self._center_frame)
        self._empty_title_var = tk.StringVar(value=tr("main.empty.no_source_title"))
        self._empty_desc_var = tk.StringVar(
            value=tr("main.empty.no_source_subtitle")
        )
        inner_empty = ttk.Frame(self._empty_frame)
        inner_empty.place(relx=0.5, rely=0.45, anchor="center")
        ttk.Label(inner_empty, textvariable=self._empty_title_var, font=("Sans", 15, "bold")).pack(pady=(0, 6))
        ttk.Label(
            inner_empty,
            textvariable=self._empty_desc_var,
            style="Muted.TLabel",
            wraplength=scale_px(420),
            justify="center",
        ).pack(
            pady=(0, 14)
        )
        ttk.Button(inner_empty, text=tr("main.sidebar.choose_folder"), style="Accent.TButton", command=self._choose_source_folder).pack()

        # Grid canvas (virtualized viewport placement)
        self._grid_container = ttk.Frame(self._center_frame)
        self._canvas = tk.Canvas(self._grid_container, background=PALETTE["bg"], highlightthickness=0)
        self._vscroll = ttk.Scrollbar(self._grid_container, orient="vertical", command=self._on_vscroll)
        self._canvas.configure(yscrollcommand=self._on_canvas_yscroll)
        self._vscroll.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self._canvas.bind("<Configure>", self._on_canvas_resize)
        self._bind_mousewheel(self._canvas)

        self._show_empty_state(
            tr("main.empty.no_source_title"),
            tr("main.empty.no_source_subtitle"),
        )

        # Bottom status bar (switches between idle preview and active scan/copy progress)
        ttk.Separator(main, orient="horizontal").pack(fill="x")
        self._status_bar = ttk.Frame(main, style="Toolbar.TFrame", padding=(10, 6))
        self._status_bar.pack(fill="x")

        self._status_idle_frame = ttk.Frame(self._status_bar, style="Toolbar.TFrame")
        self._status_idle_frame.pack(fill="x")

        self._item_info_var = tk.StringVar(
            value=tr("main.card.hint_default")
        )
        self._dest_preview_var = tk.StringVar(value="")

        ttk.Label(self._status_idle_frame, textvariable=self._item_info_var, style="SurfaceMuted.TLabel").pack(
            side="left", fill="x", expand=True
        )
        ttk.Label(self._status_idle_frame, textvariable=self._dest_preview_var, style="Mono.TLabel").pack(
            side="left", padx=(scale_px(8), 0)
        )

        self._status_busy_frame = ttk.Frame(self._status_bar, style="Toolbar.TFrame")
        self._progress_text_var = tk.StringVar(value="")
        ttk.Button(
            self._status_busy_frame,
            text=tr("common.cancel"),
            style="Danger.TButton",
            command=self._on_cancel_op_clicked,
        ).pack(side="right", padx=(scale_px(8), 0), anchor="center")
        progress_col = ttk.Frame(self._status_busy_frame, style="Toolbar.TFrame")
        progress_col.pack(side="left", fill="x", expand=True)
        self._progress_bar = ttk.Progressbar(progress_col, mode="determinate", maximum=100)
        self._progress_bar.pack(fill="x", pady=(0, scale_px(4)))
        self._progress_lbl = ttk.Label(
            progress_col,
            textvariable=self._progress_text_var,
            style="Surface.TLabel",
            anchor="w",
        )
        self._progress_lbl.pack(fill="x")

        return main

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
        for w in self._devices_container.winfo_children():
            w.destroy()

        if not found:
            dev_w = self._devices_container.winfo_width()
            min_wrap = scale_px(120)
            wrap_w = (
                max(min_wrap, dev_w - scale_px(4))
                if dev_w > scale_px(20)
                else max(min_wrap, self._desired_sidebar_width() - scale_px(24))
            )
            self._no_devices_lbl = ttk.Label(
                self._devices_container,
                text=tr("main.devices.none"),
                style="Sidebar.TLabel",
                foreground=PALETTE["muted"],
                font=("Sans", 9),
                wraplength=wrap_w,
            )
            self._no_devices_lbl.pack(fill="x", anchor="w", pady=4)
            return

        for src in found:
            prefix = tr("main.devices.badge.camera") if src.source_type in (SourceType.GVFS, SourceType.GPHOTO2, SourceType.WPD) else (
                tr("main.devices.badge.dcim") if src.has_dcim else (
                    tr("main.devices.badge.drive") if src.is_mounted else tr("main.devices.badge.unmounted")
                )
            )
            btn = tk.Button(
                self._devices_container,
                text=f"{prefix} {src.name}\n{src.subtitle}",
                anchor="w",
                justify="left",
                relief="flat",
                background=PALETTE["surface"],
                activebackground=PALETTE["accent_soft"],
                foreground=PALETTE["text"],
                font=("Sans", 9),
                padx=8,
                pady=5,
                cursor="hand2",
                command=lambda s=src: self._on_device_clicked(s),
            )
            btn.pack(fill="x", pady=2)

    def _rebuild_recent_list(self) -> None:
        for w in self._recent_container.winfo_children():
            w.destroy()

        for folder_str in self.config_obj.recent_folders[:5]:
            p = Path(folder_str)
            if not p.exists():
                continue
            btn = tk.Button(
                self._recent_container,
                text=f"📁 {p.name or folder_str}",
                anchor="w",
                relief="flat",
                background=PALETTE["sidebar"],
                activebackground=PALETTE["accent_soft"],
                foreground=PALETTE["text"],
                font=("Sans", 9),
                padx=6,
                pady=3,
                cursor="hand2",
                command=lambda fp=folder_str: self._open_local_folder(fp),
            )
            btn.pack(fill="x", pady=1)
            ToolTip(btn, folder_str)

    def _on_device_clicked(self, src: MediaSource) -> None:
        if self._is_busy:
            return
        if not src.is_mounted and src.uri:
            self._show_progress(tr("main.status.connecting", name=src.name), 0.0, indeterminate=True)

            def _mount_worker() -> None:
                try:
                    mnt_path = mount_block_device(src.uri or "")
                    self._post_ui(lambda: self._on_mount_success(src.name, mnt_path))
                except Exception as exc:
                    self._post_ui(lambda err=str(exc): self._on_mount_error(err))

            threading.Thread(target=_mount_worker, daemon=True).start()
            return

        self._start_scan(src)

    def _on_mount_success(self, name: str, mnt_path: Path) -> None:
        self._hide_progress()
        self._refresh_sources()
        self._start_scan(
            MediaSource(
                id=f"mount:{mnt_path}",
                name=name,
                subtitle=str(mnt_path),
                source_type=SourceType.MOUNT,
                path=mnt_path,
                is_mounted=True,
                has_dcim=(mnt_path / "DCIM").is_dir(),
            )
        )

    def _on_mount_error(self, err: str) -> None:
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
        self._rebuild_recent_list()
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
        self._active_source = source
        self._scan_generation += 1
        gen = self._scan_generation

        self._is_busy = True
        self.thumbs.pause()
        self._import_btn.configure(state="disabled")
        self._scan_cancel = threading.Event()
        self._import_cancel = None
        cancel = self._scan_cancel

        self._source_title_var.set(f"{source.name} — {source.subtitle}")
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
                        cancel=cancel,
                        on_progress=_progress,
                    )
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
                self._all_items = items
                self._focused_item = None
                self._selection_anchor = None
                self._photo_images.clear()
                self._thumb_requested.clear()
                self._apply_filters()

            self._post_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------ Filtering & Grid

    def _on_search_enter(self, _event: tk.Event) -> str:
        self._apply_filters()
        return "break"

    def _apply_filters(self) -> None:
        flt = self._filter_var.get()
        query = self._search_var.get().strip().lower()

        visible: list[MediaItem] = []
        for it in self._all_items:
            if flt == "new" and it.is_duplicate:
                continue
            if flt == "errors" and not it.has_copy_error:
                continue
            if flt == "photo" and it.media_type == MediaType.VIDEO:
                continue
            if flt == "video" and it.media_type != MediaType.VIDEO:
                continue
            if query:
                hay = f"{it.filename} {it.camera_model} {it.taken_at.strftime('%Y-%m-%d')}".lower()
                if query not in hay:
                    continue
            visible.append(it)

        self._visible_items = visible
        self._rebuild_grid()
        self._update_counters()

    def _show_empty_state(self, title: str, desc: str) -> None:
        self._grid_container.pack_forget()
        self._empty_title_var.set(title)
        self._empty_desc_var.set(desc)
        self._empty_frame.pack(fill="both", expand=True)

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
        pad = scale_px(10)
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
            self._scroll_sync_after_id = self.after(
                delay_ms, lambda g=gen: self._on_scroll_sync_tick(g)
            )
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

        # Evict distant cards outside the retention band to stay well below Windows HWND limits.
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

    def _recorded_destination_path(self, item: MediaItem) -> Path | None:
        """Return recorded destination Path from import history when ``item`` is a duplicate."""
        if not item.is_duplicate:
            return None
        raw = item.duplicate_dest.strip()
        if not raw:
            return None
        return Path(raw)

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
        card.subfolder_lbl.configure(text=sub_text)
        text, changed = self._format_card_new_name(card.item, card.seq)
        fg = PALETTE["accent"] if changed else PALETTE["muted"]
        card.new_name_lbl.configure(text=text, foreground=fg)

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

    def _create_card(self, item: MediaItem, seq: int = 1) -> _CardRef:
        if item.selected:
            border_color = PALETTE["accent"]
        elif item.has_copy_error:
            border_color = PALETTE["danger"]
        else:
            border_color = PALETTE["border"]
        bg_color = PALETTE["accent_soft"] if item.selected else PALETTE["surface"]
        pad = scale_px(5)
        edge = scale_px(4)

        frame = tk.Frame(
            self._canvas,
            width=self._card_width,
            height=self._card_height,
            background=bg_color,
            highlightbackground=border_color,
            highlightthickness=scale_px(2),
            padx=pad,
            pady=pad,
        )
        frame.pack_propagate(False)

        thumb_box = tk.Frame(frame, width=self._thumb_w, height=self._thumb_h, background=PALETTE["thumb_bg"])
        thumb_box.pack_propagate(False)
        thumb_box.pack(pady=(0, pad))

        placeholder = "VIDEO" if item.media_type == MediaType.VIDEO else item.badge_label
        img_lbl = tk.Label(
            thumb_box,
            text=placeholder,
            background=PALETTE["thumb_bg"],
            foreground=PALETTE["muted"],
            font=("Sans", 11, "bold"),
        )
        img_lbl.pack(fill="both", expand=True)

        # Cached Tk image (viewport loader triggers background decoding on demand)
        cached_img = self._photo_images.get(item.uid)
        if cached_img is not None:
            img_lbl.configure(image=cached_img, text="")

        # Checkbox top-left
        var = tk.BooleanVar(value=item.selected)
        chk = tk.Checkbutton(
            thumb_box,
            variable=var,
            background=PALETTE["surface"],
            activebackground=PALETTE["surface"],
            foreground=PALETTE["text"],
            activeforeground=PALETTE["text"],
            selectcolor=PALETTE["surface"],
            borderwidth=0,
            highlightthickness=0,
            cursor="hand2",
            command=lambda it=item, v=var: self._on_card_check(it, v),
        )
        chk.place(x=edge, y=edge)

        # Type badge top-right
        if item.is_paired:
            badge_bg = PALETTE["badge_pair"]
        elif item.media_type == MediaType.RAW:
            badge_bg = PALETTE["badge_raw"]
        elif item.media_type == MediaType.VIDEO:
            badge_bg = PALETTE["badge_video"]
        else:
            badge_bg = PALETTE["badge_jpg"]

        b_padx = scale_px(5)
        b_pady = scale_px(1)
        type_badge = tk.Label(
            thumb_box,
            text=item.badge_label,
            background=badge_bg,
            foreground="#ffffff",
            font=("Sans", 8, "bold"),
            padx=b_padx,
            pady=b_pady,
        )
        type_badge.place(relx=1.0, x=-edge, y=edge, anchor="ne")

        # Duplicate badge bottom-right
        dup_badge = tk.Label(
            thumb_box,
            text=tr("main.card.downloaded_badge"),
            background=PALETTE["badge_dup"],
            foreground="#ffffff",
            font=("Sans", 8, "bold"),
            padx=b_padx,
            pady=b_pady,
        )
        if item.is_duplicate:
            dup_badge.place(relx=1.0, rely=1.0, x=-edge, y=-edge, anchor="se")

        # Warning badge bottom-left when recorded file is missing on disk
        missing_badge = tk.Label(
            thumb_box,
            text=tr("main.card.missing_badge"),
            background=PALETTE["badge_warn"],
            foreground=PALETTE["badge_warn_fg"],
            font=("Sans", 8, "bold"),
            padx=b_padx,
            pady=b_pady,
        )
        missing_tip_text = (
            tr("main.card.missing_tip", path="\n".join(item.missing_dest_paths))
            if item.missing_dest_paths
            else ""
        )
        missing_tip = ToolTip(missing_badge, missing_tip_text)
        if item.is_missing_dest:
            y_off = -scale_px(25) if item.has_copy_error else -edge
            missing_badge.place(relx=0.0, rely=1.0, x=edge, y=y_off, anchor="sw")

        # Copy error badge bottom-left
        err_badge = tk.Label(
            thumb_box,
            text=tr("main.card.copy_error_badge"),
            background=PALETTE["danger"],
            foreground="#ffffff",
            font=("Sans", 8, "bold"),
            padx=b_padx,
            pady=b_pady,
        )
        err_tip = ToolTip(err_badge, item.copy_error_message or tr("main.card.copy_error"))
        if item.has_copy_error:
            err_badge.place(relx=0.0, rely=1.0, x=edge, y=-edge, anchor="sw")

        name_lbl = tk.Label(
            frame,
            text=item.filename,
            background=bg_color,
            foreground=PALETTE["text"],
            font=("Sans", 9, "bold"),
            anchor="w",
        )
        name_lbl.pack(fill="x")

        meta_lbl = tk.Label(
            frame,
            text=f"{item.taken_at.strftime('%Y-%m-%d %H:%M')} • {format_bytes(item.total_size)}",
            background=bg_color,
            foreground=PALETTE["muted"],
            font=("Sans", 8),
            anchor="w",
        )
        meta_lbl.pack(fill="x")

        sub_text = self._format_card_subfolder(item, seq)
        subfolder_lbl = tk.Label(
            frame,
            text=sub_text,
            background=bg_color,
            foreground=PALETTE["muted"],
            font=("Sans", 8),
            anchor="w",
        )
        subfolder_lbl.pack(fill="x", pady=(1, 0))

        new_text, is_renamed = self._format_card_new_name(item, seq)
        new_name_lbl = tk.Label(
            frame,
            text=new_text,
            background=bg_color,
            foreground=PALETTE["accent"] if is_renamed else PALETTE["muted"],
            font=("Sans", 8, "bold"),
            anchor="w",
        )
        new_name_lbl.pack(fill="x", pady=(1, 0))

        card_ref = _CardRef(
            item=item,
            seq=seq,
            frame=frame,
            img_label=img_lbl,
            var=var,
            dup_badge=dup_badge,
            missing_badge=missing_badge,
            missing_tip=missing_tip,
            err_badge=err_badge,
            err_tip=err_tip,
            name_lbl=name_lbl,
            meta_lbl=meta_lbl,
            subfolder_lbl=subfolder_lbl,
            new_name_lbl=new_name_lbl,
        )

        def _on_click(event: tk.Event) -> None:
            self._on_card_click(item, event)

        def _on_right_click(event: tk.Event) -> str:
            return self._on_card_context_menu(item, event)

        for widget in (
            frame,
            thumb_box,
            img_lbl,
            name_lbl,
            meta_lbl,
            subfolder_lbl,
            new_name_lbl,
            type_badge,
            dup_badge,
            missing_badge,
            err_badge,
        ):
            widget.bind("<Button-1>", _on_click, add="+")
            widget.bind("<Button-3>", _on_right_click, add="+")
            if sys.platform == "darwin":
                widget.bind("<Button-2>", _on_right_click, add="+")
                widget.bind("<Control-Button-1>", _on_right_click, add="+")
            self._bind_mousewheel(widget)

        chk.bind("<Button-3>", _on_right_click, add="+")
        if sys.platform == "darwin":
            chk.bind("<Button-2>", _on_right_click, add="+")
            chk.bind("<Control-Button-1>", _on_right_click, add="+")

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
        card.frame.configure(background=bg_color, highlightbackground=border_color)
        card.name_lbl.configure(background=bg_color)
        card.meta_lbl.configure(background=bg_color)
        card.subfolder_lbl.configure(background=bg_color)
        card.new_name_lbl.configure(background=bg_color)
        card.var.set(item.selected)
        edge = scale_px(4)
        if item.is_duplicate:
            card.dup_badge.place(relx=1.0, rely=1.0, x=-edge, y=-edge, anchor="se")
        else:
            card.dup_badge.place_forget()
        if item.is_missing_dest:
            card.missing_tip._text = tr(
                "main.card.missing_tip",
                path="\n".join(item.missing_dest_paths) or item.duplicate_dest,
            )
            card.missing_badge.configure(
                background=PALETTE["badge_warn"],
                foreground=PALETTE["badge_warn_fg"],
            )
            y_off = -scale_px(25) if item.has_copy_error else -edge
            card.missing_badge.place(relx=0.0, rely=1.0, x=edge, y=y_off, anchor="sw")
        else:
            card.missing_badge.place_forget()
        if item.has_copy_error:
            card.err_tip._text = item.copy_error_message or tr("main.card.copy_error")
            card.err_badge.configure(background=PALETTE["danger"])
            card.err_badge.place(relx=0.0, rely=1.0, x=edge, y=-edge, anchor="sw")
        else:
            card.err_badge.place_forget()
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
            # Cap in-memory PhotoImage cache on very large folders while keeping visible cards.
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
            anchor = (
                self._selection_anchor
                if self._selection_anchor in self._visible_items
                else self._focused_item
            )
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

    def _on_card_check(self, item: MediaItem, var: tk.BooleanVar) -> None:
        item.selected = var.get()
        self._focused_item = item
        self._selection_anchor = item
        card = self._cards.get(item.uid)
        if card:
            self._sync_card_visual(card)
        self._update_counters()

    def _on_space_pressed(self, event: tk.Event) -> None:
        # Don't intercept spacebar inside Entry/Combobox widgets
        if isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)):
            return
        if self._focused_item is None:
            return
        self._focused_item.selected = not self._focused_item.selected
        self._selection_anchor = self._focused_item
        card = self._cards.get(self._focused_item.uid)
        if card:
            self._sync_card_visual(card)
        self._update_counters()

    def _on_select_all_pressed(self, event: tk.Event) -> str | None:
        if isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)):
            return None
        if not self._visible_items:
            return None
        self._set_selection_mode("all")
        return "break"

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
            if self._search_var.get():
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
            if self._search_var.get():
                self._search_var.set("")
            self._filter_var.set("all")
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
            "errors": err_cnt,
            "photo": photo_cnt,
            "video": video_cnt,
        }
        for key, rb in self._filter_buttons.items():
            rb.configure(text=f"{self._filter_labels_base[key]} ({counts[key]})")

        if err_cnt > 0 and not self._is_busy:
            self._select_errors_btn.configure(
                text=tr("main.action.errors_count", count=err_cnt),
                state="normal",
            )
        else:
            self._select_errors_btn.configure(
                text=tr("main.action.errors"),
                state="disabled",
            )

        if missing_cnt > 0 and not self._is_busy:
            self._select_missing_btn.configure(
                text=tr("main.action.missing_count", count=missing_cnt),
                state="normal",
            )
        else:
            self._select_missing_btn.configure(
                text=tr("main.action.missing"),
                state="disabled",
            )

        selected = [i for i in self._all_items if i.selected]
        sel_cnt = len(selected)
        sel_bytes = sum(i.total_size for i in selected)

        self._selected_stats_var.set(
            tr("main.stats.selected", count=sel_cnt, size=format_bytes(sel_bytes))
            if sel_cnt
            else tr("main.stats.selected_zero")
        )
        self._stats_var.set(tr("main.stats.totals", total=total, new=new_cnt))

        if sel_cnt > 0 and not self._is_busy:
            self._import_btn.configure(text=tr("main.action.import_count", count=sel_cnt), state="normal")
            self._mark_dup_btn.configure(state="normal")
        else:
            self._import_btn.configure(text=tr("main.action.import"), state="disabled")
            self._mark_dup_btn.configure(state="disabled")

        if any(i.is_duplicate for i in selected) and not self._is_busy:
            self._unmark_dup_btn.configure(state="normal")
        else:
            self._unmark_dup_btn.configure(state="disabled")

        self._refresh_focused_preview()

    def _refresh_focused_preview(self) -> None:
        it = self._focused_item
        if it is None:
            self._item_info_var.set(tr("main.card.hint_default"))
            self._dest_preview_var.set("")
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
            parts.append(
                f"{tr('main.card.copy_error')}: {err_msg}" if err_msg else tr("main.card.copy_error")
            )
        self._item_info_var.set(" • ".join(parts))

        recorded = self._recorded_destination_path(it)
        dest = recorded if recorded is not None else preview_destination(it, self.config_obj)
        suffix = f" (+ {it.companion.ext})" if it.companion else ""
        self._dest_preview_var.set(f"→ {dest}{suffix}")

    def _update_dest_summary(self) -> None:
        photo_dir = self.config_obj.photo_dest_dir
        photo_line = f"{tr('settings.dest.photo')} {photo_dir}"
        if self.config_obj.separate_video_dir and self.config_obj.video_dest_dir.strip():
            video_dir = self.config_obj.effective_video_dest_dir()
            text = f"{photo_line}\n{tr('settings.dest.video')} {video_dir}"
        else:
            text = photo_line
        self._dest_summary_var.set(text)
        self._dest_tip._text = text

    # ------------------------------------------------------------------ Import

    def _on_reimport_toggled(self) -> None:
        self.config_obj.skip_duplicates = not self._reimport_var.get()
        self.config_obj.save()

    def _prompt_custom_label_if_needed(self, selected: list[MediaItem]) -> str | None:
        """Ask for {label} if active photo/video templates require it; return None on cancel."""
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
        """Open a theme-aware right-click context menu for thumbnail cards."""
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
            activeforeground="#ffffff",
            disabledforeground=PALETTE["muted"],
        )

        mark_label = (
            tr("main.card.menu.mark_one")
            if len(targets) == 1
            else tr("main.action.mark_downloaded")
        )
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
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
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
        confirmed = messagebox.askyesno(
            tr("main.mark.confirm_title"),
            tr("main.mark.confirm_body", count=len(targets)),
            parent=self,
        )
        if not confirmed:
            return

        custom_label = self._prompt_custom_label_if_needed(targets)
        if custom_label is None:
            return
        self._apply_mark_downloaded(targets, custom_label=custom_label)

    def _apply_mark_downloaded(
        self, items_to_mark: list[MediaItem], *, custom_label: str = ""
    ) -> None:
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
        confirmed = messagebox.askyesno(
            tr("main.unmark.confirm_title"),
            tr("main.unmark.confirm_body", count=len(targets)),
            parent=self,
        )
        if not confirmed:
            return
        self._apply_unmark_downloaded(targets)

    def _apply_unmark_downloaded(self, items_to_unmark: list[MediaItem]) -> None:
        unmark_items_as_imported(
            items_to_unmark,
            history=self.history,
            require_selected=False,
        )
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

        force_reimport = self._reimport_var.get()
        if self.config_obj.skip_duplicates and not force_reimport and all(i.is_duplicate for i in selected):
            confirmed = messagebox.askyesno(
                tr("main.reimport.confirm_title"),
                tr("main.reimport.confirm_body", count=len(selected)),
                parent=self,
            )
            if not confirmed:
                return
            force_reimport = True

        custom_label = self._prompt_custom_label_if_needed(selected)
        if custom_label is None:
            return

        self._is_busy = True
        self.thumbs.pause()
        self._import_btn.configure(state="disabled")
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

                if self._filter_var.get() in ("new", "errors"):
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

    # ------------------------------------------------------------------ Progress, Settings, Close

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
        self._dest_card.configure(background=PALETTE["surface"], highlightbackground=PALETTE["border"])
        self._sum_dest_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["text"])
        self._sum_card.configure(background=PALETTE["surface"], highlightbackground=PALETTE["border"])
        self._sum_sel_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["text"])
        self._sum_stats_lbl.configure(background=PALETTE["surface"], foreground=PALETTE["muted"])
        self._canvas.configure(background=PALETTE["bg"])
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
        """Silently check GitHub Releases after launch and open changelog if an update exists."""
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

    def _on_settings_clicked(self, *, initial_tab: int = 0) -> None:
        prev_pair = self.config_obj.pair_raw_jpeg
        prev_cam_only = self.config_obj.scan_camera_folders_only
        prev_ignore_sys = self.config_obj.ignore_system_and_hidden_dirs
        prev_hist = self.history.count()
        prev_theme = self.config_obj.theme

        def _changed() -> None:
            nonlocal prev_pair, prev_cam_only, prev_ignore_sys, prev_hist, prev_theme
            self._reimport_var.set(not self.config_obj.skip_duplicates)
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
            )
            if need_rescan:
                prev_pair = self.config_obj.pair_raw_jpeg
                prev_cam_only = self.config_obj.scan_camera_folders_only
                prev_ignore_sys = self.config_obj.ignore_system_and_hidden_dirs
                if self._active_source and not self._is_busy:
                    self._start_scan(self._active_source)

        SettingsDialog(
            parent=self,
            config=self.config_obj,
            history=self.history,
            on_changed=_changed,
            thumbs=self.thumbs,
            initial_tab=initial_tab,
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
        """Close the current window cleanly and start the updated application instance."""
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
