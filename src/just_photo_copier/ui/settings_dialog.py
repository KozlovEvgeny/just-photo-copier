"""Tkinter settings dialog for destination folders, templates, EXIF tag hints, and deduplication."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from ..config import AppConfig
from ..history import HistoryDB
from ..models import MediaType
from ..templates import (
    FILENAME_PRESETS,
    SUBFOLDER_PRESETS,
    TAG_SPECS,
    TagSpec,
    find_unknown_tokens,
    format_example,
)
from .theme import PALETTE, ToolTip, apply_theme


def _group_tag_specs() -> list[tuple[str, list[TagSpec]]]:
    groups: dict[str, list[TagSpec]] = {}
    for spec in TAG_SPECS:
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
    ) -> None:
        super().__init__(parent)
        self.title("Настройки импорта")
        self.configure(background=PALETTE["bg"])
        self.geometry("760x660")
        self.minsize(640, 520)
        self.transient(parent)
        self.after(20, self._safe_grab)

        self._config = config
        self._history = history
        self._on_changed = on_changed
        self._syncing_presets = False
        self._active_entry: ttk.Entry | None = None
        self._tag_popup: tk.Toplevel | None = None

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _safe_grab(self) -> None:
        try:
            if self.winfo_exists() and self.winfo_viewable():
                self.grab_set()
        except tk.TclError:
            pass

    def _close(self) -> None:
        self._close_tag_popup()
        self.destroy()

    def _notify_change(self) -> None:
        self._config.save()
        self._on_changed()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)

        notebook = ttk.Notebook(outer)
        notebook.pack(fill="both", expand=True)

        paths_tab = ttk.Frame(notebook, padding=12)
        behavior_tab = ttk.Frame(notebook, padding=12)
        notebook.add(paths_tab, text="Папки и шаблоны")
        notebook.add(behavior_tab, text="Импорт и дубликаты")

        self._build_paths_tab(paths_tab)
        self._build_behavior_tab(behavior_tab)

        btn_bar = ttk.Frame(outer)
        btn_bar.pack(fill="x", pady=(10, 0))
        ttk.Button(btn_bar, text="Закрыть", command=self._close).pack(side="right")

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
        dest_lf = ttk.LabelFrame(body, text="Папки назначения", padding=10)
        dest_lf.pack(fill="x", pady=(0, 10))
        dest_lf.columnconfigure(1, weight=1)

        self._photo_dir_var = tk.StringVar(value=self._config.photo_dest_dir)
        ttk.Label(dest_lf, text="Фото и RAW:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        ttk.Entry(dest_lf, textvariable=self._photo_dir_var, state="readonly").grid(
            row=0, column=1, sticky="ew", pady=3
        )
        ttk.Button(dest_lf, text="Выбрать…", command=self._on_pick_photo_dir).grid(
            row=0, column=2, padx=(8, 0), pady=3
        )

        self._sep_video_var = tk.BooleanVar(value=self._config.separate_video_dir)
        ttk.Checkbutton(
            dest_lf,
            text="Отдельная папка для видео",
            variable=self._sep_video_var,
            command=self._on_sep_video_toggled,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 3))

        self._video_dir_var = tk.StringVar(value=self._config.video_dest_dir)
        ttk.Label(dest_lf, text="Видео:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_dir_entry = ttk.Entry(dest_lf, textvariable=self._video_dir_var, state="readonly")
        self._video_dir_entry.grid(row=2, column=1, sticky="ew", pady=3)
        self._video_pick_btn = ttk.Button(dest_lf, text="Выбрать…", command=self._on_pick_video_dir)
        self._video_pick_btn.grid(row=2, column=2, padx=(8, 0), pady=3)
        self._sync_video_dir_state()

        # Photo/RAW templates
        photo_lf = ttk.LabelFrame(
            body,
            text="Шаблоны для фото и RAW (нажмите «{…}» для подсказки и вставки EXIF-тегов)",
            padding=10,
        )
        photo_lf.pack(fill="x", pady=(0, 10))
        photo_lf.columnconfigure(1, weight=1)

        sub_labels = [label for label, _ in SUBFOLDER_PRESETS] + ["Свой шаблон"]
        self._photo_sub_preset_var = tk.StringVar()
        ttk.Label(photo_lf, text="Пресет подпапки:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_sub_combo = ttk.Combobox(
            photo_lf, textvariable=self._photo_sub_preset_var, values=sub_labels, state="readonly"
        )
        self._photo_sub_combo.grid(row=0, column=1, columnspan=2, sticky="ew", pady=3)
        self._photo_sub_combo.bind("<<ComboboxSelected>>", self._on_photo_sub_preset)

        self._photo_sub_var = tk.StringVar(value=self._config.photo_subfolder_template)
        ttk.Label(photo_lf, text="Шаблон подпапки:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_sub_entry = ttk.Entry(photo_lf, textvariable=self._photo_sub_var)
        self._photo_sub_entry.grid(row=1, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(photo_lf, self._photo_sub_entry, row=1, col=2)

        name_labels = [label for label, _ in FILENAME_PRESETS] + ["Свой шаблон"]
        self._photo_name_preset_var = tk.StringVar()
        ttk.Label(photo_lf, text="Пресет имени:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_name_combo = ttk.Combobox(
            photo_lf, textvariable=self._photo_name_preset_var, values=name_labels, state="readonly"
        )
        self._photo_name_combo.grid(row=2, column=1, columnspan=2, sticky="ew", pady=3)
        self._photo_name_combo.bind("<<ComboboxSelected>>", self._on_photo_name_preset)

        self._photo_name_var = tk.StringVar(value=self._config.photo_filename_template)
        ttk.Label(photo_lf, text="Шаблон имени файла:").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=3)
        self._photo_name_entry = ttk.Entry(photo_lf, textvariable=self._photo_name_var)
        self._photo_name_entry.grid(row=3, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(photo_lf, self._photo_name_entry, row=3, col=2)
        self._active_entry = self._photo_name_entry

        ttk.Label(photo_lf, text="Пример пути:").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=(6, 2))
        self._photo_preview_lbl = ttk.Label(photo_lf, text="", style="Muted.TLabel")
        self._photo_preview_lbl.grid(row=4, column=1, columnspan=2, sticky="w", pady=(6, 2))

        self._sync_combo_to_value(SUBFOLDER_PRESETS, self._photo_sub_combo, self._photo_sub_var.get())
        self._sync_combo_to_value(FILENAME_PRESETS, self._photo_name_combo, self._photo_name_var.get())
        self._photo_sub_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._photo_name_var.trace_add("write", lambda *_: self._on_photo_tpl_changed())
        self._update_photo_preview()

        # Video templates
        video_lf = ttk.LabelFrame(body, text="Шаблоны для видео", padding=10)
        video_lf.pack(fill="x", pady=(0, 10))
        video_lf.columnconfigure(1, weight=1)

        self._video_sub_var = tk.StringVar(value=self._config.video_subfolder_template)
        ttk.Label(video_lf, text="Шаблон подпапки:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_sub_entry = ttk.Entry(video_lf, textvariable=self._video_sub_var)
        self._video_sub_entry.grid(row=0, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(video_lf, self._video_sub_entry, row=0, col=2)

        self._video_name_var = tk.StringVar(value=self._config.video_filename_template)
        ttk.Label(video_lf, text="Шаблон имени видео:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self._video_name_entry = ttk.Entry(video_lf, textvariable=self._video_name_var)
        self._video_name_entry.grid(row=1, column=1, sticky="ew", pady=3)
        self._attach_tag_picker(video_lf, self._video_name_entry, row=1, col=2)

        ttk.Label(video_lf, text="Пример пути:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 2))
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
            text="Справочник EXIF-тегов (клик вставляет тег в активное поле шаблона)",
            padding=10,
        )
        lf.pack(fill="x", pady=(0, 6))

        self._cheatsheet_open = False
        self._cheatsheet_btn = ttk.Button(
            lf,
            text="Показать список всех EXIF-тегов ▾",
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
                ToolTip(btn, f"{spec.label}\nПример: {spec.example}\nНажмите для вставки")

    def _toggle_cheatsheet(self) -> None:
        self._cheatsheet_open = not self._cheatsheet_open
        if self._cheatsheet_open:
            self._cheatsheet_btn.configure(text="Скрыть список EXIF-тегов ▴")
            self._cheatsheet_body.pack(fill="x", pady=(6, 0))
        else:
            self._cheatsheet_btn.configure(text="Показать список всех EXIF-тегов ▾")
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
        ToolTip(btn, "Подсказка и вставка EXIF-тегов")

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
        popup.title("Выбор EXIF-тега")
        popup.transient(self)
        popup.configure(background=PALETTE["surface"])
        self._tag_popup = popup

        x = anchor_widget.winfo_rootx() - 320
        y = anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + 4
        popup.geometry(f"410x380+{max(10, x)}+{max(10, y)}")

        header = ttk.Label(
            popup,
            text="Нажмите на тег, чтобы вставить его в шаблон:",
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
        rules_lf = ttk.LabelFrame(parent, text="Правила импорта", padding=12)
        rules_lf.pack(fill="x", pady=(0, 12))

        self._pair_var = tk.BooleanVar(value=self._config.pair_raw_jpeg)
        ttk.Checkbutton(
            rules_lf,
            text="Группировать пары RAW + JPEG с общим именем в одну карточку",
            variable=self._pair_var,
            command=self._on_pair_toggled,
        ).pack(anchor="w", pady=4)

        self._dedup_var = tk.BooleanVar(value=self._config.skip_duplicates)
        ttk.Checkbutton(
            rules_lf,
            text="Защита от дубликатов (пропускать уже импортированные по хешу и истории)",
            variable=self._dedup_var,
            command=self._on_dedup_toggled,
        ).pack(anchor="w", pady=4)

        self._camera_only_var = tk.BooleanVar(value=self._config.scan_camera_folders_only)
        ttk.Checkbutton(
            rules_lf,
            text="На картах памяти и устройствах искать только в папках камеры (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT)",
            variable=self._camera_only_var,
            command=self._on_camera_only_toggled,
        ).pack(anchor="w", pady=4)

        self._ignore_sys_var = tk.BooleanVar(value=self._config.ignore_system_and_hidden_dirs)
        ttk.Checkbutton(
            rules_lf,
            text="Игнорировать системные и скрытые папки (.Trash, System Volume Information, $RECYCLE.BIN, Android и др.)",
            variable=self._ignore_sys_var,
            command=self._on_ignore_sys_toggled,
        ).pack(anchor="w", pady=4)

        col_row = ttk.Frame(rules_lf)
        col_row.pack(fill="x", pady=(8, 2))
        ttk.Label(col_row, text="При совпадении имени файла в папке назначения:").pack(side="left", padx=(0, 8))

        self._collision_policies = ["rename", "skip", "overwrite"]
        self._collision_labels = ["Переименовать (_1, _2)", "Пропустить", "Перезаписать"]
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

        hist_lf = ttk.LabelFrame(parent, text="База истории импорта (SQLite)", padding=12)
        hist_lf.pack(fill="x", pady=(0, 12))

        self._history_count_var = tk.StringVar(value=f"Записей в истории: {self._history.count()} файлов")
        ttk.Label(hist_lf, textvariable=self._history_count_var).pack(side="left")
        ttk.Button(
            hist_lf,
            text="Очистить историю",
            style="Danger.TButton",
            command=self._on_clear_history_clicked,
        ).pack(side="right")

        labels_lf = ttk.LabelFrame(parent, text="История пользовательских меток", padding=12)
        labels_lf.pack(fill="x", pady=(0, 12))

        self._labels_count_var = tk.StringVar(
            value=f"Сохранённых меток: {len(self._config.custom_label_history)}"
        )
        ttk.Label(labels_lf, textvariable=self._labels_count_var).pack(side="left")
        ttk.Button(
            labels_lf,
            text="Сбросить историю меток",
            style="Danger.TButton",
            command=self._on_clear_labels_clicked,
        ).pack(side="right")

        theme_lf = ttk.LabelFrame(parent, text="Оформление окна", padding=12)
        theme_lf.pack(fill="x")

        self._theme_var = tk.StringVar(value=self._config.theme)
        ttk.Radiobutton(
            theme_lf,
            text="Светлая тема",
            value="light",
            variable=self._theme_var,
            command=self._on_theme_changed,
        ).pack(side="left", padx=(0, 16))
        ttk.Radiobutton(
            theme_lf,
            text="Тёмная тема",
            value="dark",
            variable=self._theme_var,
            command=self._on_theme_changed,
        ).pack(side="left")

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

    def _update_preview_label(self, label: ttk.Label, sub: str, name: str, media_type: MediaType) -> None:
        example = format_example(sub, name, media_type)
        unknown = find_unknown_tokens(sub, name)
        if unknown:
            label.configure(
                text=f"{example}   (неизвестные теги: {', '.join(unknown)})",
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

    def _sync_video_dir_state(self) -> None:
        state = "readonly" if self._sep_video_var.get() else "disabled"
        btn_state = "normal" if self._sep_video_var.get() else "disabled"
        self._video_dir_entry.configure(state=state)
        self._video_pick_btn.configure(state=btn_state)

    def _on_pick_photo_dir(self) -> None:
        picked = filedialog.askdirectory(
            parent=self,
            title="Папка назначения для фото",
            initialdir=self._config.photo_dest_dir,
        )
        if picked:
            self._config.photo_dest_dir = picked
            self._photo_dir_var.set(picked)
            self._notify_change()

    def _on_pick_video_dir(self) -> None:
        picked = filedialog.askdirectory(
            parent=self,
            title="Папка назначения для видео",
            initialdir=self._config.video_dest_dir,
        )
        if picked:
            self._config.video_dest_dir = picked
            self._video_dir_var.set(picked)
            self._notify_change()

    def _on_sep_video_toggled(self) -> None:
        self._config.separate_video_dir = self._sep_video_var.get()
        self._sync_video_dir_state()
        self._notify_change()

    def _on_photo_sub_preset(self, _event: tk.Event) -> None:
        if self._syncing_presets:
            return
        idx = self._photo_sub_combo.current()
        if 0 <= idx < len(SUBFOLDER_PRESETS):
            self._syncing_presets = True
            self._photo_sub_var.set(SUBFOLDER_PRESETS[idx][1])
            self._syncing_presets = False
            self._config.photo_subfolder_template = SUBFOLDER_PRESETS[idx][1]
            self._update_photo_preview()
            self._notify_change()

    def _on_photo_name_preset(self, _event: tk.Event) -> None:
        if self._syncing_presets:
            return
        idx = self._photo_name_combo.current()
        if 0 <= idx < len(FILENAME_PRESETS):
            self._syncing_presets = True
            self._photo_name_var.set(FILENAME_PRESETS[idx][1])
            self._syncing_presets = False
            self._config.photo_filename_template = FILENAME_PRESETS[idx][1]
            self._update_photo_preview()
            self._notify_change()

    def _on_photo_tpl_changed(self) -> None:
        if self._syncing_presets:
            return
        sub = self._photo_sub_var.get()
        name = self._photo_name_var.get()
        self._config.photo_subfolder_template = sub
        self._config.photo_filename_template = name
        self._sync_combo_to_value(SUBFOLDER_PRESETS, self._photo_sub_combo, sub)
        self._sync_combo_to_value(FILENAME_PRESETS, self._photo_name_combo, name)
        self._update_photo_preview()
        self._notify_change()

    def _on_video_tpl_changed(self) -> None:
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

    def _on_clear_history_clicked(self) -> None:
        confirmed = messagebox.askyesno(
            "Очистить историю импорта?",
            "Ранее скачанные файлы перестанут автоматически отмечаться как дубликаты.",
            parent=self,
        )
        if confirmed:
            self._history.clear()
            self._history_count_var.set("Записей в истории: 0 файлов")
            self._on_changed()

    def _on_clear_labels_clicked(self) -> None:
        confirmed = messagebox.askyesno(
            "Сбросить историю меток?",
            "Все сохранённые пользовательские метки будут удалены из подсказок.",
            parent=self,
        )
        if confirmed:
            self._config.clear_custom_labels()
            self._labels_count_var.set("Сохранённых меток: 0")
            self._notify_change()

    def _on_theme_changed(self) -> None:
        theme = self._theme_var.get()
        if theme not in ("light", "dark"):
            return
        self._config.theme = theme
        apply_theme(self, theme)
        self._paths_canvas.configure(background=PALETTE["bg"])
        self._notify_change()
