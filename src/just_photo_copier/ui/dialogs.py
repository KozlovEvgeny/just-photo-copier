"""Theme-aware confirmation and alert dialogs matching PALETTE (light & dark)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Literal

from ..i18n import get_locale, tr_for
from .theme import PALETTE, apply_windows_titlebar_theme

_DialogKind = Literal["info", "warning", "error", "question"]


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
        self.update_idletasks()
        req_w = max(320, self.winfo_reqwidth())
        req_h = max(120, self.winfo_reqheight())
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()
        if parent is not None:
            try:
                if parent.winfo_viewable():
                    px = parent.winfo_rootx() + (parent.winfo_width() - req_w) // 2
                    py = parent.winfo_rooty() + (parent.winfo_height() - req_h) // 2
                    x = max(16, min(px, max(16, scr_w - req_w - 16)))
                    y = max(16, min(py, max(16, scr_h - req_h - 16)))
                    self.geometry(f"+{x}+{y}")
                    return
            except tk.TclError:
                pass
        x = max(16, (scr_w - req_w) // 2)
        y = max(16, (scr_h - req_h) // 2)
        self.geometry(f"+{x}+{y}")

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


messagebox = _ThemedMessageBoxNamespace()
