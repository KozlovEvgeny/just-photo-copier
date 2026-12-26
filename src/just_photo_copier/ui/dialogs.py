"""Theme-aware confirmation and alert dialogs matching PALETTE (light & dark)."""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Callable, Literal

from .. import APP_REPO_URL, __version__
from ..devices import format_bytes
from ..i18n import get_locale, tr_for
from ..updates import (
    AppliedUpdateResult,
    UpdateCancelledError,
    UpdateCheckResult,
    UpdatePreconditionError,
    install_release_update,
    relaunch_application,
)
from .theme import (
    PALETTE,
    apply_saved_window_geometry,
    apply_windows_titlebar_theme,
    mono_font,
    scale_px,
    ui_font,
)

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
        icon_sz = scale_px(36)
        icon_pad = scale_px(2)
        self._icon_canvas = tk.Canvas(
            body_row,
            width=icon_sz,
            height=icon_sz,
            background=PALETTE["bg"],
            highlightthickness=0,
            bd=0,
        )
        self._icon_canvas.create_oval(
            icon_pad,
            icon_pad,
            icon_sz - icon_pad,
            icon_sz - icon_pad,
            fill=badge_color,
            outline=badge_color,
        )
        self._icon_canvas.create_text(
            icon_sz // 2,
            icon_sz // 2,
            text=glyph,
            fill="#ffffff",
            font=ui_font(15, "bold"),
        )
        self._icon_canvas.pack(side="left", anchor="n", padx=(0, scale_px(14)))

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
                font=ui_font(10),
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
                wraplength=scale_px(400),
                justify="left",
                font=ui_font(10),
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

    def askyesnocancel(
        self,
        title: str,
        message: str,
        *,
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> bool | None:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedMessageDialog(
            parent=parent,
            title=title,
            message=message,
            kind="question",
            buttons=(
                (tr_for(loc, "common.yes"), True, "Accent.TButton"),
                (tr_for(loc, "common.no"), False, "TButton"),
                (tr_for(loc, "common.cancel"), None, "TButton"),
            ),
            default_result=None,
        )
        dlg.wait_window(dlg)
        return dlg.result  # type: ignore[return-value]

    def askstring(
        self,
        title: str,
        prompt: str,
        *,
        initialvalue: str = "",
        parent: tk.Misc | None = None,
        lang: str | None = None,
    ) -> str | None:
        loc = _resolve_lang(parent, lang)
        dlg = ThemedInputDialog(
            parent=parent,
            title=title,
            prompt=prompt,
            initialvalue=initialvalue,
            lang=loc,
        )
        dlg.wait_window(dlg)
        return dlg.result


class ThemedInputDialog(tk.Toplevel):
    """Modal themed single-line text input dialog matching the active app palette."""

    def __init__(
        self,
        *,
        parent: tk.Misc | None,
        title: str,
        prompt: str,
        initialvalue: str = "",
        lang: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.result: str | None = None
        self._lang = _resolve_lang(parent, lang)
        self.title(title)
        self.configure(background=PALETTE["bg"])
        self.resizable(False, False)
        apply_windows_titlebar_theme(self)
        if parent is not None:
            try:
                self.transient(parent.winfo_toplevel())
            except tk.TclError:
                pass
        self.withdraw()

        outer = ttk.Frame(self, padding=(scale_px(18), scale_px(16), scale_px(18), scale_px(14)))
        outer.pack(fill="both", expand=True)

        lbl = ttk.Label(outer, text=prompt, wraplength=scale_px(400), justify="left", anchor="w")
        lbl.pack(fill="x", pady=(0, scale_px(10)))

        self._var = tk.StringVar(value=initialvalue)
        self._entry = ttk.Entry(outer, textvariable=self._var, width=40)
        self._entry.pack(fill="x", pady=(0, scale_px(14)))
        self._entry.bind("<Return>", lambda _e: self._on_ok())
        self._entry.bind("<KP_Enter>", lambda _e: self._on_ok())

        btn_row = ttk.Frame(outer)
        btn_row.pack(fill="x")
        ttk.Button(
            btn_row,
            text=tr_for(self._lang, "common.cancel"),
            style="TButton",
            command=self._on_cancel,
        ).pack(side="right", padx=(scale_px(6), 0))
        ttk.Button(
            btn_row,
            text=tr_for(self._lang, "common.ok"),
            style="Accent.TButton",
            command=self._on_ok,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self._on_cancel())
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        self.update_idletasks()
        w = max(self.winfo_reqwidth(), scale_px(360))
        h = max(self.winfo_reqheight(), scale_px(130))
        if parent is not None:
            try:
                top = parent.winfo_toplevel()
                top.update_idletasks()
                px = top.winfo_rootx() + max(0, (top.winfo_width() - w) // 2)
                py = top.winfo_rooty() + max(0, (top.winfo_height() - h) // 2)
                self.geometry(f"{w}x{h}+{px}+{py}")
            except tk.TclError:
                self.geometry(f"{w}x{h}")
        else:
            self.geometry(f"{w}x{h}")

        self.deiconify()
        apply_windows_titlebar_theme(self)
        try:
            self.lift()
            self.grab_set()
        except tk.TclError:
            pass
        self._entry.focus_set()
        self._entry.selection_range(0, "end")

    def _on_ok(self) -> None:
        self.result = self._var.get()
        self._finish()

    def _on_cancel(self) -> None:
        self.result = None
        self._finish()

    def _finish(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        if self.winfo_exists():
            self.destroy()


class UpdateAvailableDialog(tk.Toplevel):
    """Theme-aware window listing newer GitHub releases and opening the releases page."""

    _INLINE_MD_RE = re.compile(
        r"`([^`]+)`"
        r"|\*\*([^*]+)\*\*"
        r"|__([^_]+)__"
        r"|\[([^\]]+)\]\((https?://[^)]+)\)"
    )

    def __init__(
        self,
        parent: tk.Misc | None,
        result: UpdateCheckResult,
        *,
        lang: str | None = None,
        on_restart_requested: Callable[[Callable[[], None]], None] | None = None,
        history_only: bool = False,
    ) -> None:
        super().__init__(parent)
        self._result = result
        loc = _resolve_lang(parent, lang)
        self._loc = loc
        self._history_only = history_only
        self._on_restart_requested = on_restart_requested
        self._installing = False
        self._install_stage = ""
        self._install_poll_after_id: str | None = None
        self._install_cancel: threading.Event | None = None
        self._install_queue: queue.SimpleQueue[tuple[str, object]] = queue.SimpleQueue()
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

        title_key = (
            "settings.updates.history_title"
            if history_only
            else "settings.updates.available_title"
        )
        self.title(tr_for(loc, title_key))
        self.configure(background=PALETTE["bg"])
        upd_min_w = scale_px(560)
        upd_min_h = scale_px(380)
        self.minsize(upd_min_w, upd_min_h)
        apply_saved_window_geometry(
            self,
            width=680,
            height=500,
            x=None,
            y=None,
            min_width=upd_min_w,
            min_height=upd_min_h,
            default_width=680,
            default_height=500,
        )
        apply_windows_titlebar_theme(self)

        outer = ttk.Frame(self, padding=(16, 14))
        outer.pack(fill="both", expand=True)

        if history_only:
            header_text = tr_for(
                loc,
                "settings.updates.history_header",
                version=result.current_version,
            )
        else:
            latest_label = result.latest.version if result.latest else result.current_version
            header_text = tr_for(
                loc,
                "settings.updates.available_header",
                latest=latest_label,
                current=result.current_version,
            )
        ttk.Label(
            outer,
            text=header_text,
            font=ui_font(11, "bold"),
            wraplength=scale_px(630),
            justify="left",
        ).pack(anchor="w")

        ttk.Label(
            outer,
            text=tr_for(loc, "settings.updates.changelog_hdr"),
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(8, 4))

        text_wrap = ttk.Frame(outer)
        self._text_wrap = text_wrap
        btn_row = ttk.Frame(outer)
        btn_row.pack(side="bottom", fill="x", pady=(12, 0))
        self._progress_wrap = ttk.Frame(outer)
        self._update_status_var = tk.StringVar(value="")
        ttk.Label(
            self._progress_wrap,
            textvariable=self._update_status_var,
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 4))
        self._update_progress = ttk.Progressbar(
            self._progress_wrap,
            mode="determinate",
            maximum=100,
        )
        self._update_progress.pack(fill="x")
        text_wrap.pack(fill="both", expand=True)
        self._changelog_text = tk.Text(
            text_wrap,
            height=14,
            wrap="word",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            insertbackground=PALETTE["text"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            relief="flat",
            font=("Sans", 10),
            padx=12,
            pady=10,
        )
        self._configure_changelog_tags()
        self._populate_releases(result, loc)
        self._changelog_text.configure(state="disabled")

        sb = ttk.Scrollbar(text_wrap, orient="vertical", command=self._changelog_text.yview)
        self._changelog_text.configure(yscrollcommand=sb.set)
        self._changelog_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self._update_now_btn = ttk.Button(
            btn_row,
            text=tr_for(loc, "settings.updates.update_now_btn"),
            style="Accent.TButton",
            command=self._on_update_now_clicked,
        )
        if result.latest is None:
            self._update_now_btn.configure(state="disabled")
        if not history_only:
            self._update_now_btn.pack(side="left")

        self._open_releases_btn = ttk.Button(
            btn_row,
            text=tr_for(loc, "settings.updates.open_releases_btn"),
            style="Accent.TButton" if history_only else "TButton",
            command=self._open_releases,
        )
        self._open_releases_btn.pack(side="left", padx=(0, 0) if history_only else (8, 0))

        self._close_btn = ttk.Button(
            btn_row,
            text=tr_for(loc, "common.close"),
            command=self._on_close_or_cancel,
        )
        self._close_btn.pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._on_close_or_cancel)
        self.bind("<Escape>", lambda _e: self._on_close_or_cancel())

        _center_toplevel(self, parent, min_w=680, min_h=500)
        self._grab_after_id: str | None = self.after(20, self._safe_grab)

    def _configure_changelog_tags(self) -> None:
        t = self._changelog_text
        t.tag_configure("rel_hdr", font=ui_font(13, "bold"), foreground=PALETTE["accent_text"])
        t.tag_configure("rel_meta", font=ui_font(9), foreground=PALETTE["muted"])
        t.tag_configure("rel_sep", font=ui_font(8), foreground=PALETTE["border"])
        t.tag_configure("md_li0", lmargin1=10, lmargin2=22, spacing1=2, spacing3=2)
        t.tag_configure("md_li1", lmargin1=26, lmargin2=38, spacing1=1, spacing3=2)
        t.tag_configure(
            "md_heading",
            font=ui_font(10, "bold"),
            foreground=PALETTE["text"],
            spacing1=6,
            spacing3=3,
        )
        t.tag_configure("md_bold", font=ui_font(10, "bold"), foreground=PALETTE["text"])
        t.tag_configure(
            "md_code",
            font=mono_font(9),
            foreground=PALETTE["accent_text"],
        )
        t.tag_configure("md_link", foreground=PALETTE["accent_text"], underline=True)

    def _populate_releases(self, result: UpdateCheckResult, loc: str) -> None:
        releases = result.history_releases if self._history_only else result.newer_releases
        if not releases:
            if self._history_only:
                self._changelog_text.insert(
                    "end",
                    tr_for(loc, "settings.updates.history_empty", version=result.current_version),
                    "rel_meta",
                )
            return
        no_notes = tr_for(loc, "settings.updates.no_notes")
        for idx, rel in enumerate(releases):
            if idx > 0:
                self._changelog_text.insert("end", "\n" + ("─" * 58) + "\n\n", "rel_sep")
            ver_label = rel.version or rel.tag.lstrip("vV")
            self._changelog_text.insert("end", ver_label, "rel_hdr")
            if rel.published_at:
                date_str = rel.published_at[:10]
                self._changelog_text.insert("end", f"  •  {date_str}", "rel_meta")
            self._changelog_text.insert("end", "\n")
            body = rel.body.strip() if rel.body else no_notes
            self._insert_markdown_body(body)

    def _insert_markdown_body(self, body: str) -> None:
        heading_re = re.compile(r"^#{1,6}\s+(.*)$")
        bullet_re = re.compile(r"^(\s*)[-*+]\s+(.*)$")
        ordered_re = re.compile(r"^(\s*)(\d+\.)\s+(.*)$")
        rule_re = re.compile(r"^[-*_]{3,}$")

        prev_blank = False
        for raw_line in body.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                if not prev_blank:
                    self._changelog_text.insert("end", "\n")
                prev_blank = True
                continue
            prev_blank = False

            if rule_re.match(stripped):
                self._changelog_text.insert("end", ("─" * 44) + "\n", "rel_sep")
                continue

            m_head = heading_re.match(stripped)
            if m_head:
                self._insert_inline_markdown(m_head.group(1), ("md_heading",))
                self._changelog_text.insert("end", "\n")
                continue

            m_bul = bullet_re.match(raw_line)
            if m_bul:
                indent_len = len(m_bul.group(1).replace("\t", "  "))
                level = 1 if indent_len >= 2 else 0
                li_tag = "md_li1" if level else "md_li0"
                glyph = "◦ " if level else "• "
                self._changelog_text.insert("end", glyph, (li_tag,))
                self._insert_inline_markdown(m_bul.group(2), (li_tag,))
                self._changelog_text.insert("end", "\n")
                continue

            m_ord = ordered_re.match(raw_line)
            if m_ord:
                indent_len = len(m_ord.group(1).replace("\t", "  "))
                li_tag = "md_li1" if indent_len >= 2 else "md_li0"
                self._changelog_text.insert("end", f"{m_ord.group(2)} ", (li_tag,))
                self._insert_inline_markdown(m_ord.group(3), (li_tag,))
                self._changelog_text.insert("end", "\n")
                continue

            self._insert_inline_markdown(stripped, ())
            self._changelog_text.insert("end", "\n")

    def _insert_inline_markdown(self, line: str, base_tags: tuple[str, ...]) -> None:
        pos = 0
        for m in self._INLINE_MD_RE.finditer(line):
            if m.start() > pos:
                self._changelog_text.insert("end", line[pos:m.start()], base_tags)
            code_txt, bold1, bold2, link_txt, _link_url = m.groups()
            if code_txt is not None:
                self._changelog_text.insert("end", code_txt, (*base_tags, "md_code"))
            elif bold1 is not None or bold2 is not None:
                self._changelog_text.insert(
                    "end", bold1 if bold1 is not None else bold2, (*base_tags, "md_bold")
                )
            elif link_txt is not None:
                self._changelog_text.insert("end", link_txt, (*base_tags, "md_link"))
            pos = m.end()
        if pos < len(line):
            self._changelog_text.insert("end", line[pos:], base_tags)

    def _open_releases(self) -> None:
        webbrowser.open(self._result.releases_url)

    def _on_update_now_clicked(self) -> None:
        """Download and install the latest GitHub release archive in a background thread."""
        if self._installing or self._result.latest is None:
            return
        release = self._result.latest
        rel_ver = release.version or release.tag.lstrip("vV")
        self._installing = True
        self._install_stage = "download"
        cancel_ev = threading.Event()
        self._install_cancel = cancel_ev
        self._install_queue = queue.SimpleQueue()

        self._update_now_btn.configure(state="disabled")
        self._open_releases_btn.configure(state="disabled")
        self._close_btn.configure(text=tr_for(self._loc, "common.cancel"), state="normal")
        self._update_status_var.set(
            tr_for(self._loc, "settings.updates.downloading", version=rel_ver, done=format_bytes(0))
        )
        self._update_progress.configure(mode="indeterminate", value=0)
        self._update_progress.start(12)
        if not self._progress_wrap.winfo_ismapped():
            self._progress_wrap.pack(side="bottom", fill="x", pady=(10, 0), before=self._text_wrap)

        q = self._install_queue

        def worker() -> None:
            try:
                applied = install_release_update(
                    release,
                    repo_url=APP_REPO_URL,
                    current_version=__version__,
                    progress_cb=lambda st, d, t: q.put(("progress", (st, d, t))),
                    cancel_event=cancel_ev,
                )
                q.put(("done", applied))
            except UpdateCancelledError:
                q.put(("cancelled", None))
            except UpdatePreconditionError as exc:
                q.put(("precondition", (exc.code, exc.detail)))
            except Exception as exc:
                q.put(("error", str(exc) or type(exc).__name__))

        threading.Thread(target=worker, daemon=True, name="self-update").start()
        self._install_poll_after_id = self.after(30, self._poll_install_queue)

    def _poll_install_queue(self) -> None:
        self._install_poll_after_id = None
        if not self.winfo_exists():
            return
        latest_progress: tuple[str, int, int] | None = None
        terminal_event: tuple[str, object] | None = None
        while True:
            try:
                kind, payload = self._install_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                latest_progress = payload  # type: ignore[assignment]
            else:
                terminal_event = (kind, payload)
                break

        if latest_progress is not None:
            self._apply_install_progress(*latest_progress)

        if terminal_event is not None:
            self._finish_install_event(*terminal_event)
            return

        if self._installing:
            self._install_poll_after_id = self.after(30, self._poll_install_queue)

    def _apply_install_progress(self, stage: str, done: int, total: int) -> None:
        self._install_stage = stage
        rel_ver = (
            self._result.latest.version or self._result.latest.tag.lstrip("vV")
            if self._result.latest
            else self._result.current_version
        )
        if stage == "install":
            self._close_btn.configure(state="disabled")
            self._update_status_var.set(tr_for(self._loc, "settings.updates.installing"))
            self._update_progress.configure(mode="indeterminate")
            self._update_progress.start(12)
            return

        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self._update_progress.stop()
            self._update_progress.configure(mode="determinate", value=pct)
            self._update_status_var.set(
                tr_for(
                    self._loc,
                    "settings.updates.downloading_pct",
                    version=rel_ver,
                    pct=pct,
                    done=format_bytes(done),
                    total=format_bytes(total),
                )
            )
        else:
            self._update_status_var.set(
                tr_for(
                    self._loc,
                    "settings.updates.downloading",
                    version=rel_ver,
                    done=format_bytes(done),
                )
            )

    def _reset_install_ui(self) -> None:
        self._installing = False
        self._install_stage = ""
        self._install_cancel = None
        self._update_progress.stop()
        if self._progress_wrap.winfo_ismapped():
            self._progress_wrap.pack_forget()
        self._update_now_btn.configure(
            state="normal" if self._result.latest is not None else "disabled"
        )
        self._open_releases_btn.configure(state="normal")
        self._close_btn.configure(text=tr_for(self._loc, "common.close"), state="normal")

    def _finish_install_event(self, kind: str, payload: object) -> None:
        self._reset_install_ui()
        if kind == "cancelled":
            return
        if kind == "precondition":
            code, detail = payload  # type: ignore[misc]
            err_text = self._format_precondition_error(str(code), str(detail))
            messagebox.showerror(
                tr_for(self._loc, "settings.updates.failed_title"),
                err_text,
                parent=self,
                lang=self._loc,
            )
            return
        if kind == "error":
            messagebox.showerror(
                tr_for(self._loc, "settings.updates.failed_title"),
                str(payload),
                parent=self,
                lang=self._loc,
            )
            return
        if kind == "done":
            applied = payload
            assert isinstance(applied, AppliedUpdateResult)
            restart_now = messagebox.askyesno(
                tr_for(self._loc, "settings.updates.success_title"),
                tr_for(self._loc, "settings.updates.success_body", version=applied.version),
                parent=self,
                lang=self._loc,
            )
            if restart_now:
                self._trigger_restart(applied)
            else:
                self._close()

    def _format_precondition_error(self, code: str, detail: str) -> str:
        if code == "dirty_git":
            return tr_for(self._loc, "settings.updates.err_dirty_git")
        if code == "not_writable":
            return tr_for(self._loc, "settings.updates.err_not_writable", path=detail)
        if code == "not_standalone":
            return tr_for(self._loc, "settings.updates.err_not_standalone")
        return detail or code

    def _trigger_restart(self, applied: AppliedUpdateResult) -> None:
        def _do_relaunch() -> None:
            relaunch_application(applied)

        if self._on_restart_requested is not None:
            self._close()
            self._on_restart_requested(_do_relaunch)
            return

        cur: tk.Misc | None = self.master
        while cur is not None:
            restart_cb = getattr(cur, "restart_after_update", None)
            if callable(restart_cb):
                self._close()
                restart_cb(_do_relaunch)
                return
            cur = getattr(cur, "master", None)

        _do_relaunch()
        self._close()

    def _on_close_or_cancel(self) -> None:
        if self._installing:
            if self._install_stage == "install":
                return
            if self._install_cancel is not None:
                self._install_cancel.set()
            return
        self._close()

    def _safe_grab(self) -> None:
        self._grab_after_id = None
        if not self.winfo_exists():
            return
        try:
            self.grab_set()
            focus_btn = (
                self._update_now_btn
                if (not self._history_only and self._result.latest is not None)
                else self._open_releases_btn
            )
            focus_btn.focus_set()
        except tk.TclError:
            pass

    def _close(self) -> None:
        if self._install_poll_after_id is not None:
            try:
                self.after_cancel(self._install_poll_after_id)
            except tk.TclError:
                pass
            self._install_poll_after_id = None
        if self._install_cancel is not None:
            self._install_cancel.set()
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


class VersionHistoryDialog(UpdateAvailableDialog):
    """Theme-aware window listing release changelogs up to the installed version."""

    def __init__(
        self,
        parent: tk.Misc | None,
        result: UpdateCheckResult,
        *,
        lang: str | None = None,
    ) -> None:
        super().__init__(parent, result, lang=lang, history_only=True)


messagebox = _ThemedMessageBoxNamespace()
