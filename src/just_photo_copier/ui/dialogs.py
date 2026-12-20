"""Theme-aware confirmation and alert dialogs matching PALETTE (light & dark)."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Literal

from ..i18n import get_locale, tr_for
from ..updates import UpdateCheckResult
from .theme import PALETTE, apply_windows_titlebar_theme

_DialogKind = Literal["info", "warning", "error", "question"]


def _center_toplevel(
    win: tk.Toplevel,
    parent: tk.Misc | None,
    *,
    min_w: int = 320,
    min_h: int = 120,
) -> None:
    """Center a Toplevel window over its parent (or screen) clamped to screen bounds."""
    win.update_idletasks()
    req_w = max(min_w, win.winfo_reqwidth())
    req_h = max(min_h, win.winfo_reqheight())
    scr_w = win.winfo_screenwidth()
    scr_h = win.winfo_screenheight()
    if parent is not None:
        try:
            if parent.winfo_viewable():
                px = parent.winfo_rootx() + (parent.winfo_width() - req_w) // 2
                py = parent.winfo_rooty() + (parent.winfo_height() - req_h) // 2
                x = max(16, min(px, max(16, scr_w - req_w - 16)))
                y = max(16, min(py, max(16, scr_h - req_h - 16)))
                win.geometry(f"+{x}+{y}")
                return
        except tk.TclError:
            pass
    x = max(16, (scr_w - req_w) // 2)
    y = max(16, (scr_h - req_h) // 2)
    win.geometry(f"+{x}+{y}")


class ThemedMessageDialog(tk.Toplevel):
    """Modal theme-aware replacement for native tkinter.messagebox windows."""

    def __init__(
        self,
        *,
        parent: tk.Misc | None,
        title: str,
        message: str,
        kind: _DialogKind = "info",
        buttons: tuple[tuple[str, object, str], ...],
        default_result: object = None,
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(background=PALETTE["bg"])
        self.resizable(False, False)
        if parent is not None:
            try:
                self.transient(parent)
            except tk.TclError:
                pass
        apply_windows_titlebar_theme(self)

        self.result = default_result
        self._cancel_result = default_result
        self._confirm_result = buttons[0][1] if buttons else default_result

        outer = ttk.Frame(self, padding=(18, 16))
        outer.pack(fill="both", expand=True)

        body_row = ttk.Frame(outer)
        body_row.pack(fill="both", expand=True)

        badge_color, glyph = self._badge_style(kind)
        self._icon_canvas = tk.Canvas(
            body_row,
            width=36,
            height=36,
            background=PALETTE["bg"],
            highlightthickness=0,
            bd=0,
        )
        self._icon_canvas.create_oval(2, 2, 34, 34, fill=badge_color, outline=badge_color)
        self._icon_canvas.create_text(18, 18, text=glyph, fill="#ffffff", font=("Sans", 15, "bold"))
        self._icon_canvas.pack(side="left", anchor="n", padx=(0, 14))

        lines = message.splitlines()
        self._msg_widget: tk.Widget
        if len(lines) > 8 or len(message) > 480:
            msg_wrap = ttk.Frame(body_row)
            msg_wrap.pack(side="left", fill="both", expand=True)
            txt = tk.Text(
                msg_wrap,
                width=52,
                height=min(14, max(6, len(lines))),
                wrap="word",
                background=PALETTE["surface"],
                foreground=PALETTE["text"],
                insertbackground=PALETTE["text"],
                highlightbackground=PALETTE["border"],
                highlightthickness=1,
                relief="flat",
                font=("Sans", 10),
                padx=8,
                pady=6,
            )
            txt.insert("1.0", message)
            txt.configure(state="disabled")
            sb = ttk.Scrollbar(msg_wrap, orient="vertical", command=txt.yview)
            txt.configure(yscrollcommand=sb.set)
            txt.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            self._msg_widget = txt
        else:
            lbl = ttk.Label(
                body_row,
                text=message,
                wraplength=400,
                justify="left",
                font=("Sans", 10),
            )
            lbl.pack(side="left", anchor="w", pady=(4, 0))
            self._msg_widget = lbl

        btn_row = ttk.Frame(outer)
        btn_row.pack(fill="x", pady=(16, 0))

        self._buttons: list[ttk.Button] = []
        last_idx = len(buttons) - 1
        for idx, (label, val, style_name) in enumerate(buttons):
            btn = ttk.Button(
                btn_row,
                text=label,
                style=style_name,
                command=lambda v=val: self._finish(v),
            )
            btn.pack(side="right", padx=(8, 0) if idx < last_idx else 0)
            self._buttons.append(btn)

        self.protocol("WM_DELETE_WINDOW", lambda: self._finish(self._cancel_result))
        self.bind("<Escape>", lambda _e: self._finish(self._cancel_result))
        self.bind("<Return>", lambda _e: self._finish(self._confirm_result))

        self._center_over_parent(parent)
        default_btn = self._buttons[0] if self._buttons else None
        self.after(20, lambda: self._safe_grab(default_btn))

    @staticmethod
    def _badge_style(kind: _DialogKind) -> tuple[str, str]:
        if kind == "warning":
            return PALETTE["warning"], "!"
        if kind == "error":
            return PALETTE["danger"], "×"
        if kind == "question":
            return PALETTE["accent"], "?"
        return PALETTE["accent"], "i"

    def _center_over_parent(self, parent: tk.Misc | None) -> None:
        _center_toplevel(self, parent, min_w=320, min_h=120)

    def _safe_grab(self, focus_widget: tk.Misc | None = None) -> None:
        try:
            self.grab_set()
            if focus_widget is not None:
                focus_widget.focus_set()
            else:
                self.focus_set()
        except tk.TclError:
            pass

    def _finish(self, value: object) -> None:
        self.result = value
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


def _resolve_lang(parent: tk.Misc | None, lang: str | None) -> str:
    if lang:
        return lang
    parent_lang = getattr(parent, "_session_lang", None)
    if isinstance(parent_lang, str) and parent_lang:
        return parent_lang
    return get_locale()


class _ThemedMessageBoxNamespace:
    """Drop-in replacement for tkinter.messagebox using theme-aware dialogs."""

    def showinfo(
        self,
        title: str,
        message: str,
        *,
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> str:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedMessageDialog(
            parent=parent,
            title=title,
            message=message,
            kind="info",
            buttons=((tr_for(loc, "common.ok"), "ok", "Accent.TButton"),),
            default_result="ok",
        )
        dlg.wait_window(dlg)
        return "ok"

    def showwarning(
        self,
        title: str,
        message: str,
        *,
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> str:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedMessageDialog(
            parent=parent,
            title=title,
            message=message,
            kind="warning",
            buttons=((tr_for(loc, "common.ok"), "ok", "Accent.TButton"),),
            default_result="ok",
        )
        dlg.wait_window(dlg)
        return "ok"

    def showerror(
        self,
        title: str,
        message: str,
        *,
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> str:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedMessageDialog(
            parent=parent,
            title=title,
            message=message,
            kind="error",
            buttons=((tr_for(loc, "common.ok"), "ok", "Accent.TButton"),),
            default_result="ok",
        )
        dlg.wait_window(dlg)
        return "ok"

    def askyesno(
        self,
        title: str,
        message: str,
        *,
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> bool:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedMessageDialog(
            parent=parent,
            title=title,
            message=message,
            kind="question",
            buttons=(
                (tr_for(loc, "common.yes"), True, "Accent.TButton"),
                (tr_for(loc, "common.no"), False, "TButton"),
            ),
            default_result=False,
        )
        dlg.wait_window(dlg)
        return bool(dlg.result)


class UpdateAvailableDialog(tk.Toplevel):
    """Theme-aware window listing newer GitHub releases and opening the releases page."""

    def __init__(
        self,
        parent: tk.Misc | None,
        result: UpdateCheckResult,
        *,
        lang: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._result = result
        loc = _resolve_lang(parent, lang)
        self._restore_grab_target: tk.Misc | None = None
        if parent is not None:
            try:
                cur_grab = parent.grab_current()
                if cur_grab is not None and cur_grab is not self:
                    self._restore_grab_target = cur_grab
            except tk.TclError:
                pass
            try:
                self.transient(parent)
            except tk.TclError:
                pass

        self.title(tr_for(loc, "settings.updates.available_title"))
        self.configure(background=PALETTE["bg"])
        self.minsize(520, 340)
        self.geometry("640x460")
        apply_windows_titlebar_theme(self)

        outer = ttk.Frame(self, padding=(16, 14))
        outer.pack(fill="both", expand=True)

        latest_label = result.latest.tag if result.latest else result.current_version
        ttk.Label(
            outer,
            text=tr_for(
                loc,
                "settings.updates.available_header",
                latest=latest_label,
                current=result.current_version,
            ),
            font=("Sans", 11, "bold"),
            wraplength=590,
            justify="left",
        ).pack(anchor="w")

        ttk.Label(
            outer,
            text=tr_for(loc, "settings.updates.changelog_hdr"),
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(8, 4))

        text_wrap = ttk.Frame(outer)
        text_wrap.pack(fill="both", expand=True)
        self._changelog_text = tk.Text(
            text_wrap,
            wrap="word",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            insertbackground=PALETTE["text"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            relief="flat",
            font=("Sans", 10),
            padx=10,
            pady=8,
        )
        self._changelog_text.tag_configure(
            "rel_hdr",
            font=("Sans", 11, "bold"),
            foreground=PALETTE["accent"],
        )
        self._changelog_text.tag_configure(
            "rel_meta",
            font=("Sans", 9),
            foreground=PALETTE["muted"],
        )
        self._populate_releases(result, loc)
        self._changelog_text.configure(state="disabled")

        sb = ttk.Scrollbar(text_wrap, orient="vertical", command=self._changelog_text.yview)
        self._changelog_text.configure(yscrollcommand=sb.set)
        self._changelog_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        btn_row = ttk.Frame(outer)
        btn_row.pack(fill="x", pady=(12, 0))
        self._open_releases_btn = ttk.Button(
            btn_row,
            text=tr_for(loc, "settings.updates.open_releases_btn"),
            style="Accent.TButton",
            command=self._open_releases,
        )
        self._open_releases_btn.pack(side="left")

        self._close_btn = ttk.Button(
            btn_row,
            text=tr_for(loc, "common.close"),
            command=self._close,
        )
        self._close_btn.pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())

        _center_toplevel(self, parent, min_w=640, min_h=460)
        self._grab_after_id: str | None = self.after(20, self._safe_grab)

    def _populate_releases(self, result: UpdateCheckResult, loc: str) -> None:
        no_notes = tr_for(loc, "settings.updates.no_notes")
        for idx, rel in enumerate(result.newer_releases):
            if idx > 0:
                self._changelog_text.insert("end", "\n\n")
            title = rel.name if rel.name and rel.name != rel.tag else rel.tag
            if rel.name and rel.tag and rel.tag not in rel.name:
                title = f"{rel.name} ({rel.tag})"
            self._changelog_text.insert("end", title, "rel_hdr")
            if rel.published_at:
                date_str = rel.published_at[:10]
                self._changelog_text.insert("end", f"  •  {date_str}", "rel_meta")
            body = rel.body.strip() if rel.body else no_notes
            self._changelog_text.insert("end", f"\n{body}")

    def _open_releases(self) -> None:
        webbrowser.open(self._result.releases_url)

    def _safe_grab(self) -> None:
        self._grab_after_id = None
        if not self.winfo_exists():
            return
        try:
            self.grab_set()
            self._open_releases_btn.focus_set()
        except tk.TclError:
            pass

    def _close(self) -> None:
        if self._grab_after_id is not None:
            try:
                self.after_cancel(self._grab_after_id)
            except tk.TclError:
                pass
            self._grab_after_id = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        restore = self._restore_grab_target
        if restore is not None:
            try:
                if restore.winfo_exists():
                    restore.grab_set()
            except tk.TclError:
                pass


messagebox = _ThemedMessageBoxNamespace()
