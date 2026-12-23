"""Tkinter settings dialog for destination folders, templates, EXIF tag hints, and deduplication."""

from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Callable, Literal

from .. import APP_AUTHOR, APP_EMAIL, APP_LICENSE, APP_NAME, APP_REPO_URL, __version__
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
    PALETTE,
    ToolTip,
    WindowGeometryTracker,
    apply_saved_window_geometry,
    apply_theme,
    apply_windows_titlebar_theme,
    pick_directory,
    scale_px,
)


def _group_tag_specs() -> list[tuple[str, list[TagSpec]]]:
    groups: dict[str, list[TagSpec]] = {}
    for spec in get_tag_specs():
        groups.setdefault(spec.category, []).append(spec)
    return list(groups.items())


class SettingsDialog(tk.Toplevel):
    """Modal preferences window with EXIF tag hints and live template previews."""

    def __init__(
        self,
        *,
        parent: tk.Misc,
        config: AppConfig,
        history: HistoryDB,
        on_changed: Callable[[], None],
        thumbs: ThumbnailService | None = None,
        initial_tab: int = 0,
    ) -> None:
        super().__init__(parent)
        self._session_lang = get_locale()
        self.title(tr("settings.title"))
        self.configure(background=PALETTE["bg"])
        min_w = scale_px(640)
        min_h = scale_px(520)
        apply_saved_window_geometry(
            self,
            width=config.settings_width,
            height=config.settings_height,
            x=config.settings_x,
            y=config.settings_y,
            min_width=min_w,
            min_height=min_h,
            default_width=820,
            default_height=710,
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

        self._build_ui()
        if 0 <= initial_tab < self._notebook.index("end"):
            self._notebook.select(initial_tab)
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
        self.protocol("WM_DELETE_WINDOW", self._close)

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

    def _on_check_updates_startup_toggled(self) -> None:
        self._config.check_updates_on_startup = bool(self._check_updates_startup_var.get())
        self._notify_change()

    def _on_check_updates_clicked(self) -> None:
        """Query GitHub Releases in the background and show status or newer changelogs."""
        self._start_release_fetch("update")

    def _on_version_history_clicked(self) -> None:
        """Query GitHub Releases in the background and display release history up to current."""
        self._start_release_fetch("history")

    def _start_release_fetch(self, mode: Literal["update", "history"]) -> None:
        if getattr(self, "_checking_updates", False):
            return
        self._checking_updates = True
        self._update_fetch_mode = mode
        loc = self._session_lang
        self._check_updates_btn.configure(
            state="disabled",
            text=tr_for(
                loc,
                "settings.about.checking_updates" if mode == "update" else "settings.about.check_updates_btn",
            ),
        )
        self._version_history_btn.configure(
            state="disabled",
            text=tr_for(
                loc,
                "settings.about.loading_history" if mode == "history" else "settings.about.version_history_btn",
            ),
        )
        result_queue: queue.SimpleQueue[tuple[UpdateCheckResult | None, str | None]] = (
            queue.SimpleQueue()
        )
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

    def _handle_update_result(
        self,
        result: UpdateCheckResult | None,
        err_msg: str | None,
    ) -> None:
        self._checking_updates = False
        mode = getattr(self, "_update_fetch_mode", "update")
        if not self.winfo_exists():
            return
        loc = self._session_lang
        self._check_updates_btn.configure(
            state="normal",
            text=tr_for(loc, "settings.about.check_updates_btn"),
        )
        self._version_history_btn.configure(
            state="normal",
            text=tr_for(loc, "settings.about.version_history_btn"),
        )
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
        self._restore_empty_dest_dirs()
        self._close_tag_popup()
        self.destroy()

    def _notify_change(self) -> None:
        self._config.save()
        self._on_changed()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)

        # Pack bottom button bar before the notebook so Close is never clipped on resize.
        btn_bar = ttk.Frame(outer)
        btn_bar.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(
            btn_bar,
            text=tr_for(self._session_lang, "main.help.btn"),
            command=self._on_help_clicked,
        ).pack(side="left")
        self._close_btn = ttk.Button(btn_bar, text=tr("common.close"), command=self._close)
        self._close_btn.pack(side="right")

        notebook = ttk.Notebook(outer)
        self._notebook = notebook
        notebook.pack(fill="both", expand=True)

        paths_tab = ttk.Frame(notebook, padding=12)
        behavior_tab = ttk.Frame(notebook, padding=12)
        about_tab = ttk.Frame(notebook, padding=12)
        notebook.add(paths_tab, text=tr("settings.tab.paths"))
        notebook.add(behavior_tab, text=tr("settings.tab.behavior"))
        notebook.add(about_tab, text=tr("settings.tab.about"))

        self._build_paths_tab(paths_tab)
        self._build_behavior_tab(behavior_tab)
        self._build_about_tab(about_tab)

    # ------------------------------------------------------------------ Tab 1: Paths & Templates

    def _build_paths_tab(self, parent: ttk.Frame) -> None:
        canvas = tk.Canvas(parent, background=PALETTE["bg"], highlightthickness=0)
        self._paths_canvas = canvas
        vscroll = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        body = ttk.Frame(canvas)
        win_id = canvas.create_window((0, 0), window=body, anchor="nw")

        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))

        # Destination folders
        dest_lf = ttk.LabelFrame(body, text=tr("settings.dest.frame"), padding=10)
        dest_lf.pack(fill="x", pady=(0, 10))
        dest_lf.columnconfigure(1, weight=1)

        self._photo_dir_var = tk.StringVar(value=self._config.photo_dest_dir)
        ttk.Label(dest_lf, text=tr("settings.dest.photo_raw")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_dir_entry = ttk.Entry(dest_lf, textvariable=self._photo_dir_var)
        self._photo_dir_entry.grid(row=0, column=1, sticky="ew", pady=3)
        self._photo_dir_entry.bind("<FocusOut>", lambda _e: self._restore_empty_dest_dirs(), add="+")
        ttk.Button(dest_lf, text=tr("common.choose_ellipsis"), command=self._on_pick_photo_dir).grid(
            row=0, column=2, padx=(8, 0), pady=3
        )

        self._sep_video_var = tk.BooleanVar(value=self._config.separate_video_dir)
        ttk.Checkbutton(
            dest_lf,
            text=tr("settings.dest.separate_video"),
            variable=self._sep_video_var,
            command=self._on_sep_video_toggled,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 3))

        self._video_dir_var = tk.StringVar(value=self._config.video_dest_dir)
        ttk.Label(dest_lf, text=tr("settings.dest.video")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_dir_entry = ttk.Entry(dest_lf, textvariable=self._video_dir_var)
        self._video_dir_entry.grid(row=2, column=1, sticky="ew", pady=3)
        self._video_dir_entry.bind("<FocusOut>", lambda _e: self._restore_empty_dest_dirs(), add="+")
        self._video_pick_btn = ttk.Button(dest_lf, text=tr("common.choose_ellipsis"), command=self._on_pick_video_dir)
        self._video_pick_btn.grid(row=2, column=2, padx=(8, 0), pady=3)
        self._photo_dir_var.trace_add("write", lambda *_: self._apply_edited_dest_dir(self._photo_dir_var, "photo_dest_dir"))
        self._video_dir_var.trace_add("write", lambda *_: self._apply_edited_dest_dir(self._video_dir_var, "video_dest_dir"))
        self._sync_video_dir_state()

        # Photo/RAW templates
        photo_lf = ttk.LabelFrame(
            body,
            text=tr("settings.photo_tpl.frame"),
            padding=10,
        )
        photo_lf.pack(fill="x", pady=(0, 10))
        photo_lf.columnconfigure(1, weight=1)

        sub_labels = [label for label, _ in self._sub_presets] + [tr("preset.custom")]
        self._photo_sub_preset_var = tk.StringVar()
        ttk.Label(photo_lf, text=tr("settings.tpl.subfolder_preset")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_sub_combo = ttk.Combobox(
            photo_lf, textvariable=self._photo_sub_preset_var, values=sub_labels, state="readonly"
        )
        self._photo_sub_combo.grid(row=0, column=1, columnspan=2, sticky="ew", pady=3)
        self._photo_sub_combo.bind("<<ComboboxSelected>>", self._on_photo_sub_preset)

        self._photo_sub_var = tk.StringVar(value=self._config.photo_subfolder_template)
        ttk.Label(photo_lf, text=tr("settings.tpl.subfolder_tpl")).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_sub_entry = ttk.Entry(photo_lf, textvariable=self._photo_sub_var)
        self._photo_sub_entry.grid(row=1, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(photo_lf, self._photo_sub_entry, row=1, col=2)

        name_labels = [label for label, _ in self._name_presets] + [tr("preset.custom")]
        self._photo_name_preset_var = tk.StringVar()
        ttk.Label(photo_lf, text=tr("settings.tpl.filename_preset")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_name_combo = ttk.Combobox(
            photo_lf, textvariable=self._photo_name_preset_var, values=name_labels, state="readonly"
        )
        self._photo_name_combo.grid(row=2, column=1, columnspan=2, sticky="ew", pady=3)
        self._photo_name_combo.bind("<<ComboboxSelected>>", self._on_photo_name_preset)

        self._photo_name_var = tk.StringVar(value=self._config.photo_filename_template)
        ttk.Label(photo_lf, text=tr("settings.tpl.filename_tpl")).grid(row=3, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_name_entry = ttk.Entry(photo_lf, textvariable=self._photo_name_var)
        self._photo_name_entry.grid(row=3, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(photo_lf, self._photo_name_entry, row=3, col=2)
        self._active_entry = self._photo_name_entry

        ttk.Label(photo_lf, text=tr("settings.tpl.example_path")).grid(row=4, column=0, sticky="w", padx=(0, 8), pady=(6, 2))
        self._photo_preview_lbl = ttk.Label(photo_lf, text="", style="Muted.TLabel")
        self._photo_preview_lbl.grid(row=4, column=1, columnspan=2, sticky="w", pady=(6, 2))

        self._sync_combo_to_value(self._sub_presets, self._photo_sub_combo, self._photo_sub_var.get())
        self._sync_combo_to_value(self._name_presets, self._photo_name_combo, self._photo_name_var.get())
        self._photo_sub_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._photo_name_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._update_photo_preview()

        # Video templates
        video_lf = ttk.LabelFrame(body, text=tr("settings.video_tpl.frame"), padding=10)
        video_lf.pack(fill="x", pady=(0, 10))
        video_lf.columnconfigure(1, weight=1)

        self._video_sub_var = tk.StringVar(value=self._config.video_subfolder_template)
        ttk.Label(video_lf, text=tr("settings.tpl.subfolder_tpl")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_sub_entry = ttk.Entry(video_lf, textvariable=self._video_sub_var)
        self._video_sub_entry.grid(row=0, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(video_lf, self._video_sub_entry, row=0, col=2)

        self._video_name_var = tk.StringVar(value=self._config.video_filename_template)
        ttk.Label(video_lf, text=tr("settings.tpl.video_filename_tpl")).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_name_entry = ttk.Entry(video_lf, textvariable=self._video_name_var)
        self._video_name_entry.grid(row=1, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(video_lf, self._video_name_entry, row=1, col=2)

        ttk.Label(video_lf, text=tr("settings.tpl.example_path")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 2))
        self._video_preview_lbl = ttk.Label(video_lf, text="", style="Muted.TLabel")
        self._video_preview_lbl.grid(row=2, column=1, columnspan=2, sticky="w", pady=(6, 2))

        self._video_sub_var.trace_add("write", lambda *_: self._on_video_tpl_changed())
        self._video_name_var.trace_add("write", lambda *_: self._on_video_tpl_changed())
        self._update_video_preview()

        # Cheatsheet
        self._build_cheatsheet(body)

    def _build_cheatsheet(self, parent: ttk.Frame) -> None:
        lf = ttk.LabelFrame(
            parent,
            text=tr("settings.exif.frame"),
            padding=10,
        )
        lf.pack(fill="x", pady=(0, 6))

        self._cheatsheet_open = False
        self._cheatsheet_btn = ttk.Button(
            lf,
            text=tr("settings.exif.show_all"),
            command=self._toggle_cheatsheet,
        )
        self._cheatsheet_btn.pack(anchor="w")

        self._cheatsheet_body = ttk.Frame(lf)
        for cat_name, specs in _group_tag_specs():
            ttk.Label(self._cheatsheet_body, text=cat_name, font=("Sans", 9, "bold")).pack(
                anchor="w", pady=(8, 3)
            )
            chips_row = ttk.Frame(self._cheatsheet_body)
            chips_row.pack(fill="x")
            for idx, spec in enumerate(specs):
                btn = ttk.Button(
                    chips_row,
                    text=spec.token,
                    style="Tag.TButton",
                    command=lambda t=spec.token: self._insert_into_active(t),
                )
                btn.grid(row=idx // 5, column=idx % 5, padx=3, pady=3, sticky="w")
                ToolTip(
                    btn,
                    tr("settings.exif.tooltip_chip", label=spec.label, example=spec.example),
                )

    def _toggle_cheatsheet(self) -> None:
        self._cheatsheet_open = not self._cheatsheet_open
        if self._cheatsheet_open:
            self._cheatsheet_btn.configure(text=tr("settings.exif.hide_all"))
            self._cheatsheet_body.pack(fill="x", pady=(6, 0))
        else:
            self._cheatsheet_btn.configure(text=tr("settings.exif.show_all"))
            self._cheatsheet_body.pack_forget()

    def _attach_tag_picker(self, parent: ttk.Frame, entry: ttk.Entry, *, row: int, col: int) -> None:
        entry.bind("<FocusIn>", lambda _e, ent=entry: setattr(self, "_active_entry", ent), add="+")
        btn = ttk.Button(
            parent,
            text="{…}",
            style="Tag.TButton",
            width=4,
            command=lambda ent=entry, b=None: None,
        )
        btn.configure(command=lambda ent=entry, widget=btn: self._open_tag_popup(widget, ent))
        btn.grid(row=row, column=col, padx=(6, 0), pady=3)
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

        x = anchor_widget.winfo_rootx() - scale_px(320)
        y = anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + scale_px(4)
        popup.geometry(f"{scale_px(410)}x{scale_px(380)}+{max(10, x)}+{max(10, y)}")

        header = ttk.Label(
            popup,
            text=tr("settings.exif.popup_hint"),
            style="SurfaceMuted.TLabel",
            padding=(10, 8, 10, 4),
        )
        header.pack(fill="x")

        canvas = tk.Canvas(popup, background=PALETTE["surface"], highlightthickness=0)
        scroll = ttk.Scrollbar(popup, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = ttk.Frame(canvas, style="Card.TFrame", padding=8)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))

        for cat_name, specs in _group_tag_specs():
            ttk.Label(
                inner,
                text=cat_name.upper(),
                background=PALETTE["surface"],
                foreground=PALETTE["muted"],
                font=("Sans", 8, "bold"),
            ).pack(anchor="w", pady=(8, 2))

            for spec in specs:
                row_btn = tk.Frame(inner, background=PALETTE["surface"], cursor="hand2")
                row_btn.pack(fill="x", pady=1)

                tok = tk.Label(
                    row_btn,
                    text=spec.token,
                    font=("Monospace", 9, "bold"),
                    background=PALETTE["accent_soft"],
                    foreground=PALETTE["accent"],
                    width=15,
                    anchor="w",
                    padx=6,
                    pady=3,
                )
                tok.pack(side="left")

                desc = tk.Label(
                    row_btn,
                    text=spec.label,
                    font=("Sans", 9),
                    background=PALETTE["surface"],
                    foreground=PALETTE["text"],
                    anchor="w",
                    padx=6,
                )
                desc.pack(side="left", fill="x", expand=True)

                ex = tk.Label(
                    row_btn,
                    text=spec.example,
                    font=("Sans", 9),
                    background=PALETTE["surface"],
                    foreground=PALETTE["muted"],
                    anchor="e",
                    padx=6,
                )
                ex.pack(side="right")

                def _pick(_e: tk.Event, t: str = spec.token) -> None:
                    self._close_tag_popup()
                    self._insert_tag_into_entry(entry, t)

                for w in (row_btn, tok, desc, ex):
                    w.bind("<Button-1>", _pick)

        popup.bind("<Escape>", lambda _e: self._close_tag_popup())

    # ------------------------------------------------------------------ Tab 2: Behavior & History

    def _build_behavior_tab(self, parent: ttk.Frame) -> None:
        rules_lf = ttk.LabelFrame(parent, text=tr("settings.rules.frame"), padding=12)
        rules_lf.pack(fill="x", pady=(0, 12))

        self._pair_var = tk.BooleanVar(value=self._config.pair_raw_jpeg)
        ttk.Checkbutton(
            rules_lf,
            text=tr("settings.rules.pair_raw_jpeg"),
            variable=self._pair_var,
            command=self._on_pair_toggled,
        ).pack(anchor="w", pady=4)

        self._dedup_var = tk.BooleanVar(value=self._config.skip_duplicates)
        ttk.Checkbutton(
            rules_lf,
            text=tr("settings.rules.skip_duplicates"),
            variable=self._dedup_var,
            command=self._on_dedup_toggled,
        ).pack(anchor="w", pady=4)

        self._verify_integrity_var = tk.BooleanVar(value=self._config.verify_integrity)
        ttk.Checkbutton(
            rules_lf,
            text=tr("settings.rules.verify_integrity"),
            variable=self._verify_integrity_var,
            command=self._on_verify_integrity_toggled,
        ).pack(anchor="w", pady=4)

        self._camera_only_var = tk.BooleanVar(value=self._config.scan_camera_folders_only)
        ttk.Checkbutton(
            rules_lf,
            text=tr("settings.rules.camera_only"),
            variable=self._camera_only_var,
            command=self._on_camera_only_toggled,
        ).pack(anchor="w", pady=4)

        self._ignore_sys_var = tk.BooleanVar(value=self._config.ignore_system_and_hidden_dirs)
        ttk.Checkbutton(
            rules_lf,
            text=tr("settings.rules.ignore_system"),
            variable=self._ignore_sys_var,
            command=self._on_ignore_sys_toggled,
        ).pack(anchor="w", pady=4)

        col_row = ttk.Frame(rules_lf)
        col_row.pack(fill="x", pady=(8, 2))
        ttk.Label(col_row, text=tr("settings.rules.collision_label")).pack(side="left", padx=(0, 8))

        self._collision_policies = ["rename", "skip", "overwrite"]
        self._collision_labels = [
            tr("settings.collision.rename"),
            tr("settings.collision.skip"),
            tr("settings.collision.overwrite"),
        ]
        idx = (
            self._collision_policies.index(self._config.collision_policy)
            if self._config.collision_policy in self._collision_policies
            else 0
        )
        self._collision_var = tk.StringVar(value=self._collision_labels[idx])
        self._collision_combo = ttk.Combobox(
            col_row,
            textvariable=self._collision_var,
            values=self._collision_labels,
            state="readonly",
            width=26,
        )
        self._collision_combo.pack(side="left")
        self._collision_combo.bind("<<ComboboxSelected>>", self._on_collision_changed)

        hist_lf = ttk.LabelFrame(parent, text=tr("settings.history.frame"), padding=12)
        hist_lf.pack(fill="x", pady=(0, 12))

        self._history_count_var = tk.StringVar(
            value=tr("settings.history.count", count=self._history.count())
        )
        ttk.Label(hist_lf, textvariable=self._history_count_var).pack(side="left")
        ttk.Button(
            hist_lf,
            text=tr("settings.history.clear_btn"),
            style="Danger.TButton",
            command=self._on_clear_history_clicked,
        ).pack(side="right")

        labels_lf = ttk.LabelFrame(parent, text=tr("settings.labels.frame"), padding=12)
        labels_lf.pack(fill="x", pady=(0, 12))

        self._labels_count_var = tk.StringVar(
            value=tr("settings.labels.count", count=len(self._config.custom_label_history))
        )
        ttk.Label(labels_lf, textvariable=self._labels_count_var).pack(side="left")
        ttk.Button(
            labels_lf,
            text=tr("settings.labels.clear_btn"),
            style="Danger.TButton",
            command=self._on_clear_labels_clicked,
        ).pack(side="right")

        thumb_lf = ttk.LabelFrame(parent, text=tr("settings.thumb_cache.frame"), padding=12)
        thumb_lf.pack(fill="x")

        self._thumb_cache_var = tk.StringVar(value="")
        self._refresh_thumb_cache_label()
        ttk.Label(thumb_lf, textvariable=self._thumb_cache_var).pack(side="left")
        ttk.Button(
            thumb_lf,
            text=tr("settings.thumb_cache.clear_btn"),
            style="Danger.TButton",
            command=self._on_clear_thumb_cache_clicked,
        ).pack(side="right")

    # ------------------------------------------------------------------ Tab 3: About

    def _build_about_tab(self, parent: ttk.Frame) -> None:
        header_lf = ttk.LabelFrame(parent, text=tr("settings.about.app_frame"), padding=10)
        header_lf.pack(fill="x", pady=(0, 8))

        ttk.Label(header_lf, text=APP_NAME, font=("Sans", 14, "bold")).pack(anchor="w")
        ttk.Label(
            header_lf,
            text=tr("settings.about.tagline"),
            wraplength=scale_px(640),
            justify="left",
        ).pack(anchor="w", pady=(2, 8))

        ver_row = ttk.Frame(header_lf)
        ver_row.pack(fill="x", pady=(0, 4))
        ttk.Label(
            ver_row,
            text=tr_for(self._session_lang, "settings.about.version", version=__version__),
            style="Muted.TLabel",
        ).pack(side="left", anchor="w")
        self._checking_updates = False
        self._update_fetch_mode: Literal["update", "history"] = "update"
        self._update_poll_after_id: str | None = None
        self._update_result_queue: queue.SimpleQueue[tuple[UpdateCheckResult | None, str | None]] = (
            queue.SimpleQueue()
        )
        self._update_dialog: UpdateAvailableDialog | None = None
        self._history_dialog: VersionHistoryDialog | None = None
        self._check_updates_btn = ttk.Button(
            ver_row,
            text=tr_for(self._session_lang, "settings.about.check_updates_btn"),
            command=self._on_check_updates_clicked,
        )
        self._check_updates_btn.pack(side="right")
        self._version_history_btn = ttk.Button(
            ver_row,
            text=tr_for(self._session_lang, "settings.about.version_history_btn"),
            command=self._on_version_history_clicked,
        )
        self._version_history_btn.pack(side="right", padx=(0, 8))

        startup_row = ttk.Frame(header_lf)
        startup_row.pack(fill="x")
        self._check_updates_startup_var = tk.BooleanVar(
            value=self._config.check_updates_on_startup
        )
        self._check_updates_startup_cb = ttk.Checkbutton(
            startup_row,
            text="",
            variable=self._check_updates_startup_var,
            command=self._on_check_updates_startup_toggled,
        )
        self._check_updates_startup_cb.pack(side="right")
        self._check_updates_startup_lbl = ttk.Label(
            startup_row,
            text=tr_for(self._session_lang, "settings.about.check_updates_startup"),
            cursor="hand2",
        )
        self._check_updates_startup_lbl.pack(side="right", padx=(0, 6))
        self._check_updates_startup_lbl.bind(
            "<Button-1>", lambda _e: self._check_updates_startup_cb.invoke()
        )

        info_lf = ttk.LabelFrame(parent, text=tr("settings.about.author_repo_frame"), padding=10)
        info_lf.pack(fill="x", pady=(0, 8))
        info_lf.columnconfigure(1, weight=1)

        ttk.Label(info_lf, text=tr("settings.about.author"), font=("Sans", 10, "bold")).grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self._about_author_lbl = ttk.Label(info_lf, text=APP_AUTHOR)
        self._about_author_lbl.grid(row=0, column=1, sticky="w", pady=4)

        ttk.Label(info_lf, text=tr("settings.about.email"), font=("Sans", 10, "bold")).grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self._about_email_lbl = ttk.Label(
            info_lf,
            text=APP_EMAIL,
            style="Link.TLabel",
            cursor="hand2",
        )
        self._about_email_lbl.grid(row=1, column=1, sticky="w", pady=4)
        self._about_email_lbl.bind("<Button-1>", lambda _e: webbrowser.open(f"mailto:{APP_EMAIL}"))
        ToolTip(self._about_email_lbl, tr("settings.about.email_tooltip"))
        ttk.Button(
            info_lf,
            text=tr("common.copy"),
            command=lambda: self._copy_text(APP_EMAIL),
        ).grid(row=1, column=2, padx=(8, 0), pady=4)

        ttk.Label(info_lf, text=tr("settings.about.github"), font=("Sans", 10, "bold")).grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self._about_repo_lbl = ttk.Label(
            info_lf,
            text=APP_REPO_URL,
            style="Link.TLabel",
            cursor="hand2",
        )
        self._about_repo_lbl.grid(row=2, column=1, sticky="w", pady=4)
        self._about_repo_lbl.bind("<Button-1>", lambda _e: webbrowser.open(APP_REPO_URL))
        ToolTip(self._about_repo_lbl, tr("settings.about.repo_tooltip"))
        ttk.Button(
            info_lf,
            text=tr("common.open"),
            command=lambda: webbrowser.open(APP_REPO_URL),
        ).grid(row=2, column=2, padx=(8, 0), pady=4)

        ttk.Label(info_lf, text=tr("settings.about.license"), font=("Sans", 10, "bold")).grid(
            row=3, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self._about_license_lbl = ttk.Label(info_lf, text=APP_LICENSE)
        self._about_license_lbl.grid(row=3, column=1, sticky="w", pady=4)

        theme_lf = ttk.LabelFrame(parent, text=tr("settings.appearance.frame"), padding=10)
        theme_lf.pack(fill="x", pady=(0, 8))
        theme_lf.columnconfigure(1, weight=1)

        ttk.Label(theme_lf, text=tr("settings.appearance.theme_label")).grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 8)
        )
        self._theme_codes = ["light", "dark", "gray"]
        self._theme_labels = [
            tr("settings.appearance.light"),
            tr("settings.appearance.dark"),
            tr("settings.appearance.gray"),
        ]
        cur_theme = self._config.theme if self._config.theme in self._theme_codes else "light"
        self._theme_var = tk.StringVar(value=self._theme_labels[self._theme_codes.index(cur_theme)])
        self._theme_combo = ttk.Combobox(
            theme_lf,
            textvariable=self._theme_var,
            values=self._theme_labels,
            state="readonly",
            width=22,
        )
        self._theme_combo.grid(row=0, column=1, sticky="w", pady=(0, 8))
        self._theme_combo.bind("<<ComboboxSelected>>", self._on_theme_changed)

        ttk.Label(theme_lf, text=tr("settings.language.label")).grid(
            row=1, column=0, sticky="w", padx=(0, 10)
        )
        self._language_codes = list(SUPPORTED_LOCALES)
        self._language_labels = [LOCALE_DISPLAY_NAMES[c] for c in self._language_codes]
        current_lang = normalize_locale(self._config.language)
        lang_idx = self._language_codes.index(current_lang)
        self._language_var = tk.StringVar(value=self._language_labels[lang_idx])
        self._language_combo = ttk.Combobox(
            theme_lf,
            textvariable=self._language_var,
            values=self._language_labels,
            state="readonly",
            width=22,
        )
        self._language_combo.grid(row=1, column=1, sticky="w")
        self._language_combo.bind("<<ComboboxSelected>>", self._on_language_changed)

        backup_lf = ttk.LabelFrame(parent, text=tr("settings.backup.frame"), padding=10)
        backup_lf.pack(fill="x")
        ttk.Button(
            backup_lf,
            text=tr("settings.backup.export_btn"),
            command=self._on_export_settings_clicked,
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            backup_lf,
            text=tr("settings.backup.import_btn"),
            command=self._on_import_settings_clicked,
        ).pack(side="left")
        ttk.Button(
            backup_lf,
            text=tr("settings.backup.reset_btn"),
            style="Danger.TButton",
            command=self._on_reset_settings_clicked,
        ).pack(side="right")

    def _copy_text(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)

    # ------------------------------------------------------------------ Callbacks & Preview

    def _sync_combo_to_value(
        self,
        presets: list[tuple[str, str]],
        combo: ttk.Combobox,
        value: str,
    ) -> None:
        self._syncing_presets = True
        try:
            for idx, (_, tpl) in enumerate(presets):
                if tpl == value:
                    combo.current(idx)
                    return
            combo.current(len(presets))
        finally:
            self._syncing_presets = False
        self._syncing_dest_dirs = False

    def _update_preview_label(self, label: ttk.Label, sub: str, name: str, media_type: MediaType) -> None:
        example = format_example(sub, name, media_type)
        unknown = find_unknown_tokens(sub, name)
        if unknown:
            label.configure(
                text=tr("settings.tpl.unknown_tags", example=example, tags=", ".join(unknown)),
                style="Warning.TLabel",
            )
        else:
            label.configure(text=example, style="Muted.TLabel")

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
        state = "normal" if self._sep_video_var.get() else "disabled"
        btn_state = "normal" if self._sep_video_var.get() else "disabled"
        self._video_dir_entry.configure(state=state)
        self._video_pick_btn.configure(state=btn_state)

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
        self._config.separate_video_dir = self._sep_video_var.get()
        self._sync_video_dir_state()
        self._notify_change()

    def _on_photo_sub_preset(self, _event: tk.Event) -> None:
        if self._syncing_presets:
            return
        idx = self._photo_sub_combo.current()
        if 0 <= idx < len(self._sub_presets):
            self._syncing_presets = True
            self._photo_sub_var.set(self._sub_presets[idx][1])
            self._syncing_presets = False
            self._config.photo_subfolder_template = self._sub_presets[idx][1]
            self._update_photo_preview()
            self._notify_change()

    def _on_photo_name_preset(self, _event: tk.Event) -> None:
        if self._syncing_presets:
            return
        idx = self._photo_name_combo.current()
        if 0 <= idx < len(self._name_presets):
            self._syncing_presets = True
            self._photo_name_var.set(self._name_presets[idx][1])
            self._syncing_presets = False
            self._config.photo_filename_template = self._name_presets[idx][1]
            self._update_photo_preview()
            self._notify_change()

    def _on_photo_tpl_changed(self) -> None:
        if self._syncing_presets:
            return
        sub = self._photo_sub_var.get()
        name = self._photo_name_var.get()
        self._config.photo_subfolder_template = sub
        self._config.photo_filename_template = name
        self._sync_combo_to_value(self._sub_presets, self._photo_sub_combo, sub)
        self._sync_combo_to_value(self._name_presets, self._photo_name_combo, name)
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
        self._config.pair_raw_jpeg = self._pair_var.get()
        self._notify_change()

    def _on_dedup_toggled(self) -> None:
        self._config.skip_duplicates = self._dedup_var.get()
        self._notify_change()

    def _on_verify_integrity_toggled(self) -> None:
        self._config.verify_integrity = self._verify_integrity_var.get()
        self._notify_change()

    def _on_camera_only_toggled(self) -> None:
        self._config.scan_camera_folders_only = self._camera_only_var.get()
        self._notify_change()

    def _on_ignore_sys_toggled(self) -> None:
        self._config.ignore_system_and_hidden_dirs = self._ignore_sys_var.get()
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

    def _on_theme_changed(self, _event: tk.Event | None = None) -> None:
        idx = self._theme_combo.current()
        if not (0 <= idx < len(self._theme_codes)):
            return
        theme = self._theme_codes[idx]
        if theme == self._config.theme:
            return
        self._config.theme = theme
        apply_theme(self, theme)
        self._paths_canvas.configure(background=PALETTE["bg"])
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
        """Refresh all dialog controls from self._config after import or reset."""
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

        self._sync_combo_to_value(
            self._sub_presets, self._photo_sub_combo, self._config.photo_subfolder_template
        )
        self._sync_combo_to_value(
            self._name_presets, self._photo_name_combo, self._config.photo_filename_template
        )
        self._update_photo_preview()
        self._update_video_preview()

        self._pair_var.set(self._config.pair_raw_jpeg)
        self._dedup_var.set(self._config.skip_duplicates)
        self._verify_integrity_var.set(self._config.verify_integrity)
        self._camera_only_var.set(self._config.scan_camera_folders_only)
        self._ignore_sys_var.set(self._config.ignore_system_and_hidden_dirs)

        col_idx = (
            self._collision_policies.index(self._config.collision_policy)
            if self._config.collision_policy in self._collision_policies
            else 0
        )
        self._collision_combo.current(col_idx)
        self._labels_count_var.set(
            tr("settings.labels.count", count=len(self._config.custom_label_history))
        )

        theme_idx = (
            self._theme_codes.index(self._config.theme)
            if self._config.theme in self._theme_codes
            else 0
        )
        self._theme_combo.current(theme_idx)
        self._check_updates_startup_var.set(self._config.check_updates_on_startup)
        lang_idx = self._language_codes.index(normalize_locale(self._config.language))
        self._language_combo.current(lang_idx)

    def _finish_config_replace(self, title_key: str, body_key: str) -> None:
        self._sync_widgets_from_config()
        apply_theme(self, self._config.theme)
        self._paths_canvas.configure(background=PALETTE["bg"])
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
            messagebox.showerror(
                tr_for(self._session_lang, "settings.backup.export_err_title"),
                str(exc),
                parent=self,
            )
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
            messagebox.showerror(
                tr_for(self._session_lang, "settings.backup.import_err_title"),
                msg,
                parent=self,
            )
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
