"""Built-in localized User Guide window matching the active UI language and theme."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import APP_NAME, __version__
from ..config import AppConfig
from ..help_content import HelpSection, get_help_sections
from ..i18n import get_locale, tr_for
from .theme import (
    PALETTE,
    ToolTip,
    WindowGeometryTracker,
    apply_saved_window_geometry,
    apply_windows_titlebar_theme,
    scale_px,
    ui_font,
)


class HelpDialog(tk.Toplevel):
    """Scrollable, topic-indexed in-app user guide in the active session locale."""

    def __init__(
        self,
        *,
        parent: tk.Misc,
        config: AppConfig | None = None,
        lang: str | None = None,
    ) -> None:
        super().__init__(parent)
        resolved_lang = lang or getattr(parent, "_session_lang", None)
        self._config = config
        self._lang = resolved_lang if isinstance(resolved_lang, str) and resolved_lang else get_locale()
        self._sections: list[HelpSection] = get_help_sections(self._lang)
        self._active_section_id: str = self._sections[0].section_id if self._sections else ""
        self._toc_buttons: dict[str, tk.Button] = {}
        self._restore_grab_target: tk.Misc | None = None

        self.title(tr_for(self._lang, "help.title", app_name=APP_NAME))
        min_w = scale_px(680)
        min_h = scale_px(460)
        if config is not None:
            apply_saved_window_geometry(
                self,
                width=config.help_width,
                height=config.help_height,
                x=config.help_x,
                y=config.help_y,
                min_width=min_w,
                min_height=min_h,
                default_width=880,
                default_height=640,
            )
        else:
            self.geometry(f"{scale_px(880)}x{scale_px(640)}")
        self.minsize(min_w, min_h)
        self.configure(background=PALETTE["bg"])
        try:
            self.transient(parent)
        except tk.TclError:
            pass
        apply_windows_titlebar_theme(self)

        self._grab_after_id: str | None = None
        try:
            cur_grab = parent.grab_current()
            if cur_grab is not None:
                self._restore_grab_target = cur_grab
                self._grab_after_id = self.after(20, self._safe_grab)
        except tk.TclError:
            pass

        self._build_ui()
        self._geom_tracker: WindowGeometryTracker | None = None
        if config is not None:
            self._geom_tracker = WindowGeometryTracker(
                self,
                read_saved=lambda: (
                    config.help_width,
                    config.help_height,
                    config.help_x,
                    config.help_y,
                ),
                write_saved=self._save_geometry_values,
            )
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())

    def _save_geometry_values(self, w: int, h: int, x: int, y: int) -> None:
        if self._config is None:
            return
        self._config.help_width = w
        self._config.help_height = h
        self._config.help_x = x
        self._config.help_y = y
        self._config.save()

    def save_geometry(self) -> None:
        """Persist current Help window size and position to AppConfig."""
        if self._geom_tracker is not None:
            self._geom_tracker.save_now()

    def _safe_grab(self) -> None:
        self._grab_after_id = None
        try:
            if self.winfo_exists() and self.winfo_viewable():
                self.grab_set()
                self.focus_set()
        except tk.TclError:
            pass

    def _build_ui(self) -> None:
        self._outer = ttk.Frame(self, padding=12)
        self._outer.pack(fill="both", expand=True)

        # Bottom action bar packed first so it never clips on window resize
        bottom_bar = ttk.Frame(self._outer)
        bottom_bar.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Label(
            bottom_bar,
            text=f"{APP_NAME} v{__version__}",
            style="Muted.TLabel",
        ).pack(side="left")
        self._close_btn = ttk.Button(
            bottom_bar,
            text=tr_for(self._lang, "common.close"),
            command=self._close,
        )
        self._close_btn.pack(side="right")
        ToolTip(self._close_btn, tr_for(self._lang, "common.close_tip"))

        paned = ttk.Panedwindow(self._outer, orient="horizontal")
        paned.pack(fill="both", expand=True)

        # Left TOC sidebar
        self._sidebar = ttk.Frame(paned, style="Sidebar.TFrame", width=scale_px(245), padding=(10, 10))
        self._sidebar.pack_propagate(False)
        ttk.Label(
            self._sidebar,
            text=tr_for(self._lang, "help.toc"),
            style="Section.TLabel",
        ).pack(anchor="w", pady=(0, 8))

        for sec in self._sections:
            btn = tk.Button(
                self._sidebar,
                text=sec.title,
                anchor="w",
                justify="left",
                wraplength=scale_px(215),
                relief="flat",
                borderwidth=0,
                highlightthickness=0,
                padx=8,
                pady=6,
                font=ui_font(9),
                cursor="hand2",
                command=lambda sid=sec.section_id: self._jump_to(sid),
            )
            btn.pack(fill="x", pady=2)
            self._toc_buttons[sec.section_id] = btn

        # Right scrollable content area
        text_wrap = ttk.Frame(paned)
        self._text = tk.Text(
            text_wrap,
            wrap="word",
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            padx=18,
            pady=14,
            spacing1=2,
            spacing3=4,
            cursor="arrow",
        )
        vscroll = ttk.Scrollbar(text_wrap, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side="right", fill="y")
        self._text.pack(side="left", fill="both", expand=True)

        paned.add(self._sidebar, weight=0)
        paned.add(text_wrap, weight=1)

        self._populate_sections()
        self.apply_current_theme()

    def _populate_sections(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")

        self._text.insert("end", f"{tr_for(self._lang, 'help.title', app_name=APP_NAME)}\n", ("doc_title",))
        for idx, sec in enumerate(self._sections):
            if idx > 0:
                self._text.insert("end", "\n")
            start_idx = self._text.index("end-1c")
            self._text.mark_set(f"sec_{sec.section_id}", start_idx)
            self._text.mark_gravity(f"sec_{sec.section_id}", "left")
            self._text.insert("end", f"{sec.title}\n", ("heading",))
            self._text.insert("end", f"{sec.body}\n", ("body",))

        self._text.configure(state="disabled")

    def _jump_to(self, section_id: str) -> None:
        self._active_section_id = section_id
        self._sync_toc_styles()
        try:
            self._text.yview(f"sec_{section_id}")
        except tk.TclError:
            pass

    def _sync_toc_styles(self) -> None:
        for sid, btn in self._toc_buttons.items():
            is_active = sid == self._active_section_id
            btn.configure(
                background=PALETTE["accent_soft"] if is_active else PALETTE["sidebar"],
                foreground=PALETTE["accent_text"] if is_active else PALETTE["text"],
                activebackground=PALETTE["accent_soft"],
                activeforeground=PALETTE["text"],
                font=ui_font(9, "bold") if is_active else ui_font(9),
            )

    def apply_current_theme(self) -> None:
        """Refresh widget and text-tag colors from the active PALETTE."""
        self.configure(background=PALETTE["bg"])
        apply_windows_titlebar_theme(self)
        self._text.configure(
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            insertbackground=PALETTE["text"],
            selectbackground=PALETTE["accent"],
            selectforeground="#ffffff",
            highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["accent"],
        )
        self._text.tag_configure(
            "doc_title",
            foreground=PALETTE["text"],
            font=ui_font(15, "bold"),
            spacing3=12,
        )
        self._text.tag_configure(
            "heading",
            foreground=PALETTE["accent_text"],
            font=ui_font(12, "bold"),
            spacing1=8,
            spacing3=6,
        )
        self._text.tag_configure(
            "body",
            foreground=PALETTE["text"],
            font=ui_font(10),
            spacing2=2,
            spacing3=6,
        )
        self._sync_toc_styles()

    def _close(self) -> None:
        if self._grab_after_id is not None:
            try:
                self.after_cancel(self._grab_after_id)
            except tk.TclError:
                pass
            self._grab_after_id = None
        self.save_geometry()
        if self._geom_tracker is not None:
            self._geom_tracker.dispose()
        restore = self._restore_grab_target
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        if restore is not None:
            try:
                if restore.winfo_exists():
                    restore.grab_set()
            except tk.TclError:
                pass
