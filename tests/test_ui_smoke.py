"""GUI smoke test for Tkinter MainWindow and SettingsDialog."""

import os
from pathlib import Path

import pytest
from PIL import Image

from just_photo_copier.config import AppConfig
from just_photo_copier.history import HistoryDB
from just_photo_copier.i18n import set_locale, tr_for
from just_photo_copier.importer import ImportProgress
from just_photo_copier.metadata import ExifToolSession
from just_photo_copier.thumbnails import ThumbnailService
from just_photo_copier.ui import settings_dialog as settings_mod
from just_photo_copier.ui import window as window_mod
from just_photo_copier.ui.settings_dialog import SettingsDialog
from just_photo_copier.ui.window import LabelPromptDialog, MainWindow, _resolve_initial_folder_arg


@pytest.fixture(autouse=True)
def _stub_startup_update_check(monkeypatch: pytest.MonkeyPatch):
    """Keep MainWindow smoke tests offline and hardware-isolated unless explicitly tested."""
    import gc
    from just_photo_copier.updates import UpdateCheckResult

    monkeypatch.setattr(
        window_mod,
        "check_for_updates",
        lambda **_kw: UpdateCheckResult(
            current_version="0.7.1",
            latest=None,
            newer_releases=[],
            releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
        ),
    )
    monkeypatch.setattr(window_mod, "discover_all_sources", lambda: [])
    yield
    gc.collect()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_tkinter_window_and_settings_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "EOS DIGITAL"
    src_dir.mkdir()
    assert _resolve_initial_folder_arg(src_dir.as_uri()) == src_dir.resolve()
    assert _resolve_initial_folder_arg(str(src_dir)) == src_dir.resolve()
    Image.new("RGB", (200, 150), color=(90, 140, 210)).save(src_dir / "IMG_1001.JPG")
    # Standalone TIFF/DNG-like RAW file with embedded thumbnail to exercise RAW preview path
    import subprocess
    raw_sim = src_dir / "IMG_1002.DNG"
    Image.new("RGB", (200, 150), color=(20, 80, 160)).save(raw_sim, format="TIFF")
    thumb_src = tmp_path / "t.jpg"
    Image.new("RGB", (64, 48), color=(200, 50, 50)).save(thumb_src)
    subprocess.run(
        ["exiftool", "-q", "-overwrite_original", f"-ThumbnailImage<={thumb_src}", str(raw_sim)],
        check=True,
    )

    cfg = AppConfig.load()
    assert cfg.language == "en"
    set_locale(cfg.language)
    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)

    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(src_dir),
    )

    errors: list[str] = []

    def _check_and_quit() -> None:
        try:
            assert len(win._app_icons) >= 1
            dlg = SettingsDialog(
                parent=win,
                config=cfg,
                history=history,
                on_changed=lambda: None,
            )
            dlg._photo_name_entry.delete(0, "end")
            dlg._photo_name_entry.insert(0, "{YYYY}_")
            dlg._photo_name_entry.icursor(len("{YYYY}_"))
            dlg._insert_tag_into_entry(dlg._photo_name_entry, "{num}")
            assert dlg._photo_name_var.get() == "{YYYY}_{num}"

            dlg._photo_name_var.set("{bad_tag}")
            assert "unknown tags: {bad_tag}" in dlg._photo_preview_lbl.cget("text")

            # Language selector updates config and shows restart notice in current session locale
            info_calls: list[tuple[str, str]] = []
            monkeypatch.setattr(
                settings_mod.messagebox,
                "showinfo",
                lambda title, msg, **_kw: info_calls.append((title, msg)),
            )
            fr_idx = dlg._language_codes.index("fr")
            dlg._language_combo.current(fr_idx)
            dlg._on_language_changed(None)  # type: ignore[arg-type]
            assert cfg.language == "fr"
            assert info_calls
            assert info_calls[-1][0] == tr_for("en", "settings.language.restart_title")
            assert "Français" in info_calls[-1][1]
            # Restore default English cleanly in persisted test config
            en_idx = dlg._language_codes.index("en")
            dlg._language_combo.current(en_idx)
            dlg._on_language_changed(None)  # type: ignore[arg-type]
            assert cfg.language == "en"

            assert dlg._camera_only_var.get() is True
            assert dlg._ignore_sys_var.get() is True
            assert dlg._local_subfolders_var.get() is False
            assert dlg._verify_integrity_var.get() is True
            dlg._verify_integrity_var.set(False)
            dlg._on_verify_integrity_toggled()
            assert cfg.verify_integrity is False
            dlg._verify_integrity_var.set(True)
            dlg._on_verify_integrity_toggled()
            assert cfg.verify_integrity is True
            dlg._camera_only_var.set(False)
            dlg._on_camera_only_toggled()
            dlg._ignore_sys_var.set(False)
            dlg._on_ignore_sys_toggled()
            dlg._local_subfolders_var.set(True)
            dlg._on_local_subfolders_toggled()
            assert cfg.scan_camera_folders_only is False
            assert cfg.ignore_system_and_hidden_dirs is False
            assert cfg.include_local_subfolders is True

            # About tab content
            assert dlg._about_author_lbl.cget("text") == "Evgeny Kozlov"
            assert dlg._about_coauthors_lbl.cget("text") == "Anton Kozlov (Steklish)"
            assert dlg._about_email_lbl.cget("text") == "evgeny.kozlov.mailbox@gmail.com"
            assert dlg._about_repo_lbl.cget("text") == "https://github.com/KozlovEvgeny/just-photo-copier"
            assert dlg._about_license_lbl.cget("text") == "GNU GPLv3"
            dlg.update_idletasks()
            assert dlg._close_btn.winfo_height() >= dlg._close_btn.winfo_reqheight()

            # Settings Export / Import / Reset on About tab (preserving HistoryDB)
            history.record_import(
                quick_hash="ui_hist_keep",
                full_hash="ui_full_keep",
                file_size=555,
                orig_name="IMG_UI_HIST.JPG",
                taken_at="2026-07-15T18:00:00",
                dest_path="/tmp/ui_hist.jpg",
            )
            exported_path = tmp_path / "exported_settings.json"
            dlg._photo_name_var.set("{YYYY}_{orig}")
            assert cfg.photo_filename_template == "{YYYY}_{orig}"
            monkeypatch.setattr(
                settings_mod.filedialog,
                "asksaveasfilename",
                lambda **_kw: str(exported_path),
            )
            dlg._on_export_settings_clicked()
            assert exported_path.is_file()

            # Reset settings restores defaults & widgets without wiping HistoryDB
            monkeypatch.setattr(settings_mod.messagebox, "askyesno", lambda *_a, **_kw: True)
            dlg._on_reset_settings_clicked()
            assert cfg.photo_filename_template == "{orig}"
            assert dlg._photo_name_var.get() == "{orig}"
            assert cfg.scan_camera_folders_only is True
            assert dlg._camera_only_var.get() is True
            assert cfg.include_local_subfolders is False
            assert dlg._local_subfolders_var.get() is False
            assert history.count() == 1

            # Import settings restores exported values & syncs dialog widgets
            monkeypatch.setattr(
                settings_mod.filedialog,
                "askopenfilename",
                lambda **_kw: str(exported_path),
            )
            dlg._on_import_settings_clicked()
            assert cfg.photo_filename_template == "{YYYY}_{orig}"
            assert dlg._photo_name_var.get() == "{YYYY}_{orig}"
            assert history.count() == 1
            history.clear()
            # Restore defaults for the rest of the smoke assertions
            dlg._on_reset_settings_clicked()
            dlg._close()

            # Verify sidebar import/destination folder labels and direct page opening
            assert win._choose_import_btn.cget("text").strip() == "Choose folder to import"
            assert cfg.photo_dest_dir in win._dest_tip._text
            dlg_tab = SettingsDialog(
                parent=win,
                config=cfg,
                history=history,
                on_changed=lambda: None,
                initial_tab=1,
            )
            assert dlg_tab._active_page == "rules"
            assert not hasattr(dlg_tab, "_dedup_var")
            dlg_tab._select_page("templates")
            assert dlg_tab._active_page == "templates"
            dlg_tab._close()

            # Re-import toggle has been removed from both Settings -> Import Rules and bottom status bar
            assert not hasattr(win, "_reimport_switch")
            assert not hasattr(win, "_reimport_var")

            # Verify preview card lines show subfolder before renamed filename dynamically
            assert len(win._cards) == 2
            card = win._cards[str(src_dir / "IMG_1001.JPG")]
            assert card.subfolder_lbl.cget("text").endswith("/")
            assert card.new_name_lbl.cget("text") == "→ IMG_1001.JPG"
            cfg.photo_subfolder_template = "{YYYY}/TestSub"
            cfg.photo_filename_template = "{YYYY}_{num}"
            win._refresh_card_new_names()
            assert card.subfolder_lbl.cget("text").endswith("/TestSub/")
            assert card.new_name_lbl.cget("text").endswith("_1001.JPG")

            # Main window has no theme switcher buttons; all 6 themes switch via Settings visual cards
            assert not hasattr(win, "_theme_switcher")
            from just_photo_copier.ui.theme import (
                DARK_ORANGE_PALETTE,
                DARK_PALETTE,
                GRAY_PALETTE,
                LIGHT_GRAY_PALETTE,
                LIGHT_ORANGE_PALETTE,
                LIGHT_PALETTE,
                PALETTE,
            )

            assert cfg.theme == "light"
            dlg_theme = SettingsDialog(
                parent=win,
                config=cfg,
                history=history,
                on_changed=win.apply_current_theme,
                initial_page="appearance",
            )
            assert list(dlg_theme._theme_cards.keys()) == [
                "light",
                "dark",
                "light_gray",
                "gray",
                "light_orange",
                "dark_orange",
            ]
            assert tr_for("ru", "settings.appearance.light") == "Светлая Синяя"
            assert tr_for("ru", "settings.appearance.dark") == "Тёмная Синяя"
            assert tr_for("ru", "settings.appearance.light_gray") == "Светлая Серая"
            assert tr_for("ru", "settings.appearance.gray") == "Тёмная Серая"
            assert tr_for("ru", "settings.appearance.light_orange") == "Светлая Оранжевая"
            assert tr_for("ru", "settings.appearance.dark_orange") == "Тёмная Оранжевая"

            dlg_theme._apply_theme_code("light_gray")
            assert cfg.theme == "light_gray"
            assert PALETTE["bg"] == LIGHT_GRAY_PALETTE["bg"] == "#f3f3f3"
            assert PALETTE["accent"] == "#525252"
            assert PALETTE["accent_soft"] == "#e2e2e2"
            # Verify all neutral tokens in Light Gray palette have strictly equal R == G == B channels
            for tok in ("bg", "surface", "surface_alt", "sidebar", "border", "border_strong", "text", "muted", "accent", "accent_hover", "accent_soft", "accent_text", "thumb_bg", "entry_bg", "control_bg", "control_active", "disabled_bg", "disabled_fg", "switch_off", "tooltip_bg", "tooltip_fg"):
                h = LIGHT_GRAY_PALETTE[tok].lstrip("#")
                assert h[0:2] == h[2:4] == h[4:6], f"Non-neutral {tok}: {LIGHT_GRAY_PALETTE[tok]}"

            dlg_theme._apply_theme_code("light_orange")
            assert cfg.theme == "light_orange"
            assert PALETTE["bg"] == LIGHT_ORANGE_PALETTE["bg"] == "#faf6f2"
            assert PALETTE["accent"] == "#ea580c"
            assert PALETTE["accent_soft"] == "#ffedd5"

            dlg_theme._apply_theme_code("dark_orange")
            assert cfg.theme == "dark_orange"
            assert PALETTE["bg"] == DARK_ORANGE_PALETTE["bg"] == "#181411"
            assert PALETTE["accent"] == "#ea580c"
            assert PALETTE["accent_soft"] == "#432412"

            dlg_theme._apply_theme_code("dark")
            assert cfg.theme == "dark"
            assert PALETTE["bg"] == DARK_PALETTE["bg"]
            assert PALETTE["accent_soft"] == "#1b3152"

            dlg_theme._apply_theme_code("gray")
            assert cfg.theme == "gray"
            assert PALETTE["bg"] == GRAY_PALETTE["bg"] == "#191919"
            assert PALETTE["accent_soft"] == "#343434"

            dlg_theme._apply_theme_code("light")
            assert cfg.theme == "light"
            assert PALETTE["bg"] == LIGHT_PALETTE["bg"]
            dlg_theme._close()

            # Verify search bar, Enter/clear filtering, filters drawer toggle, and stacked progress bar
            win.update()
            assert win._search_bar.winfo_rooty() > win._top_bar.winfo_rooty()
            assert tr_for("ru", "main.source.select_prompt") == "Выберите источник медиафайлов на панели слева"
            assert tr_for("en", "main.source.select_prompt") == "Select a media source on the left panel"
            win._search_var.set("IMG_1002")
            win._search_bar.entry.focus_set()
            win.update()
            win._search_bar.entry.event_generate("<Return>")
            win.update()
            assert len(win._visible_items) == 1
            win._search_bar.clear()
            win.update()
            assert len(win._visible_items) == 2

            assert not win._filters_drawer.winfo_ismapped()
            win._filters_toggle_btn.invoke()
            win.update()
            assert win._filters_drawer.winfo_ismapped()
            win._filters_toggle_btn.invoke()
            win.update()
            assert not win._filters_drawer.winfo_ismapped()

            assert win._open_dest_btn.winfo_rooty() > win._recent_container.winfo_rooty()
            win._show_progress("Copying 1/10...", 45.0, indeterminate=False)
            win.update()
            assert win._progress_bar.winfo_rooty() < win._progress_lbl.winfo_rooty()
            assert win._progress_bar.winfo_width() > 300
            win._hide_progress()
            win.update()

            # Mark a selected card as already downloaded
            win._apply_mark_downloaded([card.item])
            assert card.item.is_duplicate is True
            assert card.item.selected is False

            # LabelPromptDialog live preview, autocomplete suggestions, & empty-label separator stripping
            cfg.photo_subfolder_template = "{YYYY}/{YYYY}-{MM}-{DD}_{label}"
            cfg.add_custom_label("Байкал 2026")
            cfg.add_custom_label("Отпуск в Сочи")
            cfg.add_custom_label("Спорт")
            lbl_dlg = LabelPromptDialog(
                parent=win,
                config=cfg,
                sample_item=card.item,
                initial_label="Поездка",
            )
            assert "_Поездка/" in lbl_dlg._preview_var.get()
            lbl_dlg._label_var.set("бай")
            assert list(lbl_dlg._suggest_box.get(0, "end")) == ["Байкал 2026"]
            lbl_dlg._apply_suggestion("Байкал 2026")
            assert lbl_dlg._label_var.get() == "Байкал 2026"
            lbl_dlg._label_var.set("")
            assert "_{label}" not in lbl_dlg._preview_var.get()
            assert f"/{card.item.taken_at.strftime('%Y-%m-%d')}/" in lbl_dlg._preview_var.get()
            lbl_dlg._confirm()
            assert lbl_dlg.result == ""

            # Status bar progress formatting and visibility toggle
            status_msg, pct = win._format_import_status(
                ImportProgress(
                    current_index=3,
                    copied_files=2,
                    total_files=5,
                    bytes_copied=40_000_000,
                    total_bytes=100_000_000,
                    current_filename="IMG_1001.JPG",
                    speed_bps=10_000_000.0,
                    eta_seconds=6.0,
                )
            )
            assert pct == pytest.approx(40.0)
            assert "Copied: 2 / 5" in status_msg
            assert "Remaining: 6 sec" in status_msg
            assert "IMG_1001.JPG" in status_msg
            win._show_progress(status_msg, pct, indeterminate=False)
            assert win._progress_text_var.get() == status_msg
            win._hide_progress()
        except Exception as exc:
            errors.append(str(exc))
        finally:
            win._on_close()

    win.after(600, _check_and_quit)
    try:
        win.mainloop()
    finally:
        exiftool.close()
        history.close()

    assert not errors


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_classic_ctrl_and_shift_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "MULTI_SEL"
    src_dir.mkdir()
    for idx in range(5):
        Image.new("RGB", (80, 60), color=(20 * idx, 100, 180)).save(src_dir / f"IMG_200{idx}.JPG")

    cfg = AppConfig.load()
    set_locale(cfg.language)
    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)

    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(src_dir),
    )

    errors: list[str] = []

    def _selected_names() -> list[str]:
        return [it.filename for it in win._visible_items if it.selected]

    def _assert_visual_sync() -> None:
        for it in win._visible_items:
            card = win._cards[it.uid]
            assert card.var.get() is it.selected

    def _verify() -> None:
        try:
            # Default sort is newest-first; switch to oldest-first ("date_asc") for ordered slice tests
            assert [it.filename for it in win._visible_items] == [f"IMG_200{i}.JPG" for i in reversed(range(5))]
            win._sort_combo.current(1)
            win._apply_filters()
            items = win._visible_items
            assert [it.filename for it in items] == [f"IMG_200{i}.JPG" for i in range(5)]

            # Plain click selects only the clicked item and clears others
            win._on_card_click(items[1], SimpleNamespace(state=0))
            assert _selected_names() == ["IMG_2001.JPG"]
            _assert_visual_sync()

            # Ctrl+click toggles additional items without clearing prior selection
            win._on_card_click(items[3], SimpleNamespace(state=0x0004))
            assert _selected_names() == ["IMG_2001.JPG", "IMG_2003.JPG"]
            win._on_card_click(items[1], SimpleNamespace(state=0x0004))
            assert _selected_names() == ["IMG_2003.JPG"]
            _assert_visual_sync()

            # Plain click sets range anchor, Shift+click selects contiguous range [1..4]
            win._on_card_click(items[1], SimpleNamespace(state=0))
            win._on_card_click(items[4], SimpleNamespace(state=0x0001))
            assert _selected_names() == ["IMG_2001.JPG", "IMG_2002.JPG", "IMG_2003.JPG", "IMG_2004.JPG"]
            _assert_visual_sync()

            # Subsequent Shift+click keeps anchor=1 and adjusts range forward or backward
            win._on_card_click(items[2], SimpleNamespace(state=0x0001))
            assert _selected_names() == ["IMG_2001.JPG", "IMG_2002.JPG"]
            win._on_card_click(items[0], SimpleNamespace(state=0x0001))
            assert _selected_names() == ["IMG_2000.JPG", "IMG_2001.JPG"]
            _assert_visual_sync()

            # Ctrl+Shift+click adds new range while preserving existing selection (plus NumLock Mod2 bit)
            win._on_card_click(items[4], SimpleNamespace(state=0))
            win._on_card_click(items[0], SimpleNamespace(state=0x0004 | 0x0010))
            win._on_card_click(items[2], SimpleNamespace(state=0x0004 | 0x0001 | 0x0010))
            assert _selected_names() == ["IMG_2000.JPG", "IMG_2001.JPG", "IMG_2002.JPG", "IMG_2004.JPG"]
            _assert_visual_sync()

            # Ctrl+A selects all visible items (direct + Cyrillic + CapsLock + live event)
            win._on_select_all_pressed(SimpleNamespace(widget=win))
            assert len(_selected_names()) == 5
            _assert_visual_sync()

            # Ctrl+Shift+A deselects all visible items (Latin + Cyrillic + Shift)
            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._canvas, state=0x0004 | 0x0001, keysym="A", char="", keycode=0)) == "break"
            assert _selected_names() == []
            _assert_visual_sync()

            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._canvas, state=0x0004, keysym="Cyrillic_ef", char="", keycode=0)) == "break"
            assert len(_selected_names()) == 5
            _assert_visual_sync()

            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._canvas, state=0x0004 | 0x0001, keysym="Cyrillic_EF", char="", keycode=0)) == "break"
            assert _selected_names() == []
            _assert_visual_sync()

            # CapsLock + Ctrl+A still selects all (not treated as Shift+Ctrl+A)
            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._canvas, state=0x0004 | 0x0002, keysym="A", char="", keycode=0)) == "break"
            assert len(_selected_names()) == 5
            _assert_visual_sync()

            # Live Tk event loop dispatch on canvas: Ctrl+Shift+A clears, Ctrl+A restores
            win.focus_force()
            win._canvas.focus_set()
            win.update()
            win._canvas.event_generate("<Control-Shift-A>")
            win.update()
            assert _selected_names() == []
            win._canvas.event_generate("<Control-a>")
            win.update()
            assert len(_selected_names()) == 5
            _assert_visual_sync()

            # Readonly combobox does not hijack Ctrl+A / Ctrl+Shift+A from file list, whereas search Entry preserves input editing
            from just_photo_copier.ui import theme as theme_mod
            assert theme_mod._on_text_clipboard_keypress(
                SimpleNamespace(widget=win._select_combo, state=0x0004, keysym="a", char="\x01", keycode=0)  # type: ignore[arg-type]
            ) is None
            assert not win._is_text_input_widget(win._select_combo)
            assert win._is_text_input_widget(win._search_bar.entry)
            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._select_combo, state=0x0004 | 0x0001, keysym="A", char="", keycode=0)) == "break"
            assert _selected_names() == []
            assert win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._search_bar.entry, state=0x0004, keysym="a", char="\x01", keycode=0)) is None
            assert _selected_names() == []
            win._on_ctrl_cmd_keypress(SimpleNamespace(widget=win._select_combo, state=0x0004, keysym="a", char="\x01", keycode=0))
            assert len(_selected_names()) == 5
            _assert_visual_sync()

            # Selection dropdown ("Select" -> All / New / Missing / Failed / Clear selection) works and resets label
            assert not hasattr(win, "_sel_new_btn")
            assert not hasattr(win, "_select_missing_btn")
            assert list(win._select_combo["values"]) == ["All", "New", "Missing", "Failed files", "Clear selection"]
            assert win._select_var.get() == "Select"
            win._select_combo.current(4)
            win._on_select_combo_chosen()
            assert _selected_names() == []
            assert win._select_var.get() == "Select"
            win._select_combo.current(0)
            win._on_select_combo_chosen()
            assert len(_selected_names()) == 5
            assert win._select_var.get() == "Select"
            _assert_visual_sync()
        except Exception as exc:
            errors.append(str(exc))
        finally:
            win._on_close()

    win.after(600, _verify)
    try:
        win.mainloop()
    finally:
        exiftool.close()
        history.close()

    assert not errors


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_themed_message_dialogs_follow_dark_and_light_palette(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    import tkinter as tk
    from just_photo_copier.ui.dialogs import ThemedMessageDialog, messagebox
    from just_photo_copier.ui.theme import DARK_PALETTE, LIGHT_PALETTE, PALETTE, apply_theme, get_active_theme

    set_locale("ru")
    root = tk.Tk()
    try:
        apply_theme(root, "dark")
        assert get_active_theme() == "dark"

        dlg_yes = ThemedMessageDialog(
            parent=root,
            title="Подтверждение",
            message="Сбросить настройки?",
            kind="question",
            buttons=(("Да", True, "Accent.TButton"), ("Нет", False, "TButton")),
            default_result=False,
        )
        assert dlg_yes.cget("background") == DARK_PALETTE["bg"]
        assert dlg_yes._icon_canvas.cget("background") == DARK_PALETTE["bg"]
        assert [b.cget("text") for b in dlg_yes._buttons] == ["Да", "Нет"]
        dlg_yes._buttons[0].invoke()
        assert dlg_yes.result is True

        apply_theme(root, "light")
        assert get_active_theme() == "light"
        assert PALETTE["bg"] == LIGHT_PALETTE["bg"]

        res_box: list[bool] = []
        def _trigger_ask() -> None:
            # Schedule invocation of the "No" button once askyesno opens
            def _click_no() -> None:
                for child in root.winfo_children():
                    if isinstance(child, ThemedMessageDialog):
                        child._buttons[1].invoke()
                        return
            root.after(40, _click_no)
            res_box.append(messagebox.askyesno("Confirm", "Proceed?", parent=root))
            root.quit()

        root.after(40, _trigger_ask)
        root.mainloop()
        assert res_box == [False]
    finally:
        set_locale("en")
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_ui_copy_error_badge_filter_and_retry_clear(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "ERR_SRC"
    src_dir.mkdir()
    Image.new("RGB", (80, 60), color=(200, 30, 30)).save(src_dir / "IMG_E1.JPG")
    Image.new("RGB", (80, 60), color=(30, 200, 30)).save(src_dir / "IMG_E2.JPG")

    cfg = AppConfig.load()
    set_locale(cfg.language)
    history = HistoryDB()
    exiftool = ExifToolSession(exiftool_bin="")
    thumbs = ThumbnailService(exiftool)

    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(src_dir),
    )
    errors: list[str] = []

    def _verify() -> None:
        try:
            assert len(win._all_items) == 2
            assert not win._select_errors_btn.winfo_ismapped()
            assert win._filter_chips["errors"]._count == 0

            bad_item = next(i for i in win._all_items if i.filename == "IMG_E1.JPG")
            ok_item = next(i for i in win._all_items if i.filename == "IMG_E2.JPG")
            bad_item.copy_failed = True
            bad_item.copy_error = "Integrity mismatch"
            bad_item.selected = False
            ok_item.selected = True

            win._sync_card_visual(win._cards[bad_item.uid])
            win._update_counters()
            win.update()
            err_badge = win._cards[bad_item.uid].err_badge
            assert err_badge.winfo_manager() == "pack"
            assert err_badge.cget("text") == ""
            assert bool(err_badge.cget("image"))
            assert win._select_errors_btn.winfo_ismapped()
            assert "1" in win._select_errors_btn._text

            # Selecting "Failed" from the Select dropdown selects only failed items
            win._select_combo.current(3)
            win._on_select_combo_chosen()
            assert bad_item.selected is True
            assert ok_item.selected is False

            # Even if filtered to videos where nothing matches, choosing Failed switches & selects failed item
            bad_item.selected = False
            ok_item.selected = True
            win._on_chip_selected("video")
            assert win._visible_items == []
            win._select_combo.current(3)
            win._on_select_combo_chosen()
            assert win._filter_var.get() == "errors"
            assert [i.filename for i in win._visible_items] == ["IMG_E1.JPG"]
            assert bad_item.selected is True
            assert ok_item.selected is False

            # Clearing copy_failed after successful retry removes badge and clears error view
            bad_item.copy_failed = False
            bad_item.copy_error = ""
            win._sync_card_visual(win._cards[bad_item.uid])
            win._update_counters()
            assert win._cards[bad_item.uid].err_badge.winfo_manager() == ""
            assert not win._select_errors_btn.winfo_ismapped()
        except Exception as exc:
            errors.append(str(exc))
        finally:
            win._on_close()

    win.after(600, _verify)
    try:
        win.mainloop()
    finally:
        exiftool.close()
        history.close()

    assert not errors


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_entry_clipboard_shortcuts_work_across_layouts_and_context_menu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time
    import tkinter as tk
    from tkinter import ttk
    from types import SimpleNamespace
    from just_photo_copier.ui import theme as theme_mod

    # Pure event resolution tests (Cyrillic, uppercase, Win32 VK, AltGr ignore)
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="Cyrillic_es", char="", keycode=0)) == "<<Copy>>"
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="Cyrillic_em", char="", keycode=0)) == "<<Paste>>"
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="Cyrillic_che", char="", keycode=0)) == "<<Cut>>"
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="Cyrillic_ef", char="", keycode=0)) == "<<SelectAll>>"
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="V", char="", keycode=0)) == "<<Paste>>"
    assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x20000, keysym="v", char="", keycode=86)) is None

    with monkeypatch.context() as mp:
        mp.setattr(theme_mod.sys, "platform", "linux")
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x0008, keysym="v", char="", keycode=0)) is None
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x0080, keysym="c", char="", keycode=0)) is None
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0004 | 0x0001, keysym="Cyrillic_EF", char="", keycode=0)) == "a"
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0004 | 0x0010, keysym="Cyrillic_a", char="", keycode=0)) == "f"

        mp.setattr(theme_mod.sys, "platform", "win32")
        # Windows NumLock sets 0x0008 in Tk; must still resolve clipboard & selection shortcuts!
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x0008, keysym="??", char="", keycode=67)) == "<<Copy>>"
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x0008, keysym="??", char="", keycode=86)) == "<<Paste>>"
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="??", char="", keycode=88)) == "<<Cut>>"
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004, keysym="??", char="", keycode=65)) == "<<SelectAll>>"
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0004 | 0x0001 | 0x0008, keysym="??", char="", keycode=65)) == "a"
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0004, keysym="??", char="", keycode=70)) == "f"
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0004 | 0x20000, keysym="v", char="", keycode=86)) is None

        mp.setattr(theme_mod.sys, "platform", "darwin")
        # macOS Aqua Command key sets 0x0008; Ctrl uses 0x0004
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0008, keysym="Cyrillic_em", char="", keycode=0)) == "<<Paste>>"
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0008 | 0x0001, keysym="A", char="", keycode=0)) == "a"
        assert theme_mod.resolve_ctrl_shortcut_key(SimpleNamespace(state=0x0004 | 0x0001, keysym="", char="Ф", keycode=0)) == "a"
        assert theme_mod._resolve_clipboard_virtual_event(SimpleNamespace(state=0x0008 | 0x0010, keysym="v", char="", keycode=0)) is None

    set_locale("ru")
    root = tk.Tk()
    try:
        theme_mod.apply_theme(root, "dark")
        entry = ttk.Entry(root)
        entry.pack()
        entry.insert(0, "{YYYY}_{orig}")
        entry.focus_set()
        entry.update()

        # Select All + Copy + clear + Paste using Russian Cyrillic keysyms
        assert theme_mod._on_text_clipboard_keypress(
            SimpleNamespace(widget=entry, state=0x0004, keysym="Cyrillic_ef", char="", keycode=0)  # type: ignore[arg-type]
        ) == "break"
        assert entry.selection_get() == "{YYYY}_{orig}"

        assert theme_mod._on_text_clipboard_keypress(
            SimpleNamespace(widget=entry, state=0x0004, keysym="Cyrillic_es", char="", keycode=0)  # type: ignore[arg-type]
        ) == "break"
        assert root.clipboard_get() == "{YYYY}_{orig}"

        entry.delete(0, "end")
        assert theme_mod._on_text_clipboard_keypress(
            SimpleNamespace(widget=entry, state=0x0004, keysym="Cyrillic_em", char="", keycode=0)  # type: ignore[arg-type]
        ) == "break"
        assert entry.get() == "{YYYY}_{orig}"

        # Readonly Entry blocks Paste/Cut while keeping Copy
        ro_entry = ttk.Entry(root, state="readonly")
        ro_entry.pack()
        assert theme_mod._on_text_clipboard_keypress(
            SimpleNamespace(widget=ro_entry, state=0x0004, keysym="Cyrillic_em", char="", keycode=0)  # type: ignore[arg-type]
        ) == "break"
        assert ro_entry.get() == ""

        # Context menu populates localized entries and respects dark palette
        popped: list[tuple[int, int]] = []
        monkeypatch.setattr(tk.Menu, "tk_popup", lambda _self, x, y: popped.append((x, y)))
        res = theme_mod._show_text_context_menu(
            SimpleNamespace(widget=entry, x_root=100, y_root=120)  # type: ignore[arg-type]
        )
        assert res == "break"
        assert popped == [(100, 120)]
        menu: tk.Menu = getattr(root, "_jpc_text_menu")
        assert menu.entrycget(0, "label") == "Вырезать"
        assert menu.entrycget(1, "label") == "Копировать"
        assert menu.entrycget(2, "label") == "Вставить"
        assert menu.entrycget(4, "label") == "Выделить всё"

        # SettingsDialog photo & video destination folder fields support Copy & Paste via shortcuts and context menu
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            cfg = AppConfig(
                photo_dest_dir=str(p / "PhotosA"),
                video_dest_dir=str(p / "VideosB"),
                separate_video_dir=True,
                check_updates_on_startup=False,
            )
            hist = HistoryDB(p / "history.db")
            changed_calls: list[int] = []
            dlg = SettingsDialog(
                parent=root,
                config=cfg,
                history=hist,
                on_changed=lambda: changed_calls.append(1),
            )
            try:
                dlg.update()
                # Photo entry: Ctrl+A -> Ctrl+C -> Ctrl+V (shortcuts) and context-menu Copy/Paste
                dlg._photo_dir_entry.focus_set()
                dlg.update()
                assert theme_mod._on_text_clipboard_keypress(
                    SimpleNamespace(widget=dlg._photo_dir_entry, state=0x0004, keysym="a", char="", keycode=65)  # type: ignore[arg-type]
                ) == "break"
                assert theme_mod._on_text_clipboard_keypress(
                    SimpleNamespace(widget=dlg._photo_dir_entry, state=0x0004, keysym="c", char="", keycode=67)  # type: ignore[arg-type]
                ) == "break"
                assert root.clipboard_get() == str(p / "PhotosA")

                new_photo = str(p / "PhotosPasted")
                root.clipboard_clear()
                root.clipboard_append(new_photo)
                assert theme_mod._on_text_clipboard_keypress(
                    SimpleNamespace(widget=dlg._photo_dir_entry, state=0x0004, keysym="v", char="", keycode=86)  # type: ignore[arg-type]
                ) == "break"
                assert dlg._photo_dir_entry.get() == new_photo
                assert cfg.photo_dest_dir == new_photo

                # Video entry (when separate_video_dir=True): right-click Copy & Paste
                dlg._video_dir_entry.focus_set()
                dlg._video_dir_entry.selection_range(0, "end")
                dlg.update()
                theme_mod._show_text_context_menu(
                    SimpleNamespace(widget=dlg._video_dir_entry, x_root=50, y_root=60)  # type: ignore[arg-type]
                )
                assert str(menu.entrycget(0, "state")) == "normal"
                assert str(menu.entrycget(1, "state")) == "normal"
                assert str(menu.entrycget(2, "state")) == "normal"
                menu.invoke(1)  # Copy
                assert root.clipboard_get() == str(p / "VideosB")

                new_video = str(p / "VideosPasted")
                root.clipboard_clear()
                root.clipboard_append(new_video)
                dlg._video_dir_entry.selection_range(0, "end")
                theme_mod._show_text_context_menu(
                    SimpleNamespace(widget=dlg._video_dir_entry, x_root=50, y_root=60)  # type: ignore[arg-type]
                )
                menu.invoke(2)  # Paste
                assert dlg._video_dir_entry.get() == new_video
                assert cfg.video_dest_dir == new_video
                assert len(changed_calls) >= 2

                # Empty field restores last valid path on close/focus-out
                dlg._photo_dir_entry.delete(0, "end")
                dlg._restore_empty_dest_dirs()
                assert dlg._photo_dir_entry.get() == new_photo

                # Video entry disabled when separate_video_dir=False
                dlg._sep_video_var.set(False)
                dlg._on_sep_video_toggled()
                assert dlg._video_dir_entry.instate(["disabled"])
            finally:
                dlg._close()
                hist.close()
    finally:
        set_locale("en")
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_help_dialog_opens_in_active_locale_and_follows_theme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time
    import tkinter as tk
    from just_photo_copier.help_content import get_help_sections
    from just_photo_copier.ui.help_dialog import HelpDialog
    from just_photo_copier.ui.theme import DARK_PALETTE, LIGHT_PALETTE, apply_theme

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    root = tk.Tk()
    try:
        # 1) Russian locale + dark theme
        set_locale("ru")
        apply_theme(root, "dark")
        dlg_ru = HelpDialog(parent=root)
        assert dlg_ru.title() == "Руководство пользователя — Just Photo Copier"
        assert dlg_ru.cget("background") == DARK_PALETTE["bg"]
        assert dlg_ru._text.cget("background") == DARK_PALETTE["surface"]
        ru_sections = get_help_sections("ru")
        assert ru_sections[0].title in dlg_ru._text.get("1.0", "end")
        dlg_ru._jump_to("integrity_errors")
        assert dlg_ru._active_section_id == "integrity_errors"
        assert dlg_ru._toc_buttons["integrity_errors"].cget("background") == DARK_PALETTE["accent_soft"]

        apply_theme(root, "light")
        dlg_ru.apply_current_theme()
        assert dlg_ru.cget("background") == LIGHT_PALETTE["bg"]
        assert dlg_ru._text.cget("background") == LIGHT_PALETTE["surface"]
        dlg_ru._close()

        # 2) French locale resolved automatically from active session
        set_locale("fr")
        dlg_fr = HelpDialog(parent=root)
        assert dlg_fr.title() == "Guide d’utilisation — Just Photo Copier"
        assert get_help_sections("fr")[0].title in dlg_fr._text.get("1.0", "end")
        dlg_fr._close()
    finally:
        set_locale("en")
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_settings_thumbnail_cache_display_and_history_clear_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    import tkinter as tk

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    cfg = AppConfig.load()
    set_locale(cfg.language)
    history = HistoryDB()
    exif = ExifToolSession(exiftool_bin="")
    thumbs = ThumbnailService(exif)
    root = tk.Tk()
    root.withdraw()

    try:
        # Seed 2 cached thumbnails + 1 history entry
        (thumbs.cache_dir / "aaa.jpg").write_bytes(b"\xff\xd8" + b"x" * 1022)
        (thumbs.cache_dir / "bbb.jpg").write_bytes(b"\xff\xd8" + b"y" * 2046)
        history.record_import(
            quick_hash="qh1",
            full_hash="fh1",
            file_size=100,
            orig_name="IMG_1.JPG",
            taken_at="2026-12-20T12:00:00",
            dest_path="/tmp/IMG_1.JPG",
        )

        changed_calls = 0

        def _on_ch() -> None:
            nonlocal changed_calls
            changed_calls += 1

        dlg = SettingsDialog(
            parent=root,
            config=cfg,
            history=history,
            on_changed=_on_ch,
            thumbs=thumbs,
        )
        assert "2" in dlg._thumb_cache_var.get()
        assert "KB" in dlg._thumb_cache_var.get()

        # 1) Clearing history prompts whether to also clear thumbnail cache; declining keeps cache
        prompts: list[tuple[str, str]] = []
        answers = iter([True, False])
        monkeypatch.setattr(
            settings_mod.messagebox,
            "askyesno",
            lambda title, body, **_kw: prompts.append((title, body)) or next(answers),
        )
        dlg._on_clear_history_clicked()
        assert len(prompts) == 2
        assert history.count() == 0
        assert thumbs.cache_stats()[0] == 2

        # 2) Clearing history and confirming second prompt empties cache too
        history.record_import(
            quick_hash="qh2",
            full_hash="fh2",
            file_size=200,
            orig_name="IMG_2.JPG",
            taken_at="2026-12-20T12:01:00",
            dest_path="/tmp/IMG_2.JPG",
        )
        prompts.clear()
        answers2 = iter([True, True])
        monkeypatch.setattr(
            settings_mod.messagebox,
            "askyesno",
            lambda title, body, **_kw: prompts.append((title, body)) or next(answers2),
        )
        dlg._on_clear_history_clicked()
        assert len(prompts) == 2
        assert history.count() == 0
        assert thumbs.cache_stats() == (0, 0)
        assert "0 (0 B)" in dlg._thumb_cache_var.get()

        # 3) Direct Clear cache button clears new cached thumbnails cleanly
        (thumbs.cache_dir / "ccc.jpg").write_bytes(b"\xff\xd8" + b"z" * 510)
        dlg._refresh_thumb_cache_label()
        assert "1" in dlg._thumb_cache_var.get()
        monkeypatch.setattr(settings_mod.messagebox, "askyesno", lambda *_a, **_kw: True)
        dlg._on_clear_thumb_cache_clicked()
        assert thumbs.cache_stats() == (0, 0)
        assert "0 (0 B)" in dlg._thumb_cache_var.get()
        assert changed_calls >= 3
        dlg._close()
    finally:
        thumbs.close()
        exif.close()
        history.close()
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_settings_and_help_geometry_persisted_and_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    import tkinter as tk
    from just_photo_copier.ui.help_dialog import HelpDialog
    from just_photo_copier.ui.theme import parse_geometry_string

    assert parse_geometry_string("820x710+45+60") == (820, 710, 45, 60)
    assert parse_geometry_string("820x710+-45+60") == (820, 710, -45, 60)
    assert parse_geometry_string("900x600+-32000+-32000") is None

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    cfg = AppConfig.load()
    set_locale(cfg.language)
    history = HistoryDB()
    root = tk.Tk()
    root.geometry("400x300+10+10")
    root.update()

    try:
        # 1) SettingsDialog saves user resize/move and restores it on reopen without drift
        sd1 = SettingsDialog(parent=root, config=cfg, history=history, on_changed=lambda: None)
        sd1.update()
        sd1.geometry("910x660+120+80")
        sd1.update()
        sd1._close()

        assert (cfg.settings_width, cfg.settings_height, cfg.settings_x, cfg.settings_y) == (910, 660, 120, 80)

        reloaded_cfg = AppConfig.load()
        assert (reloaded_cfg.settings_width, reloaded_cfg.settings_height, reloaded_cfg.settings_x, reloaded_cfg.settings_y) == (910, 660, 120, 80)

        sd2 = SettingsDialog(parent=root, config=reloaded_cfg, history=history, on_changed=lambda: None)
        sd2.update()
        assert parse_geometry_string(sd2.geometry()) == (910, 660, 120, 80)
        sd2._close()

        # 2) HelpDialog saves user resize/move and restores it on reopen without drift
        hd1 = HelpDialog(parent=root, config=reloaded_cfg)
        hd1.update()
        hd1.geometry("940x590+140+100")
        hd1.update()
        hd1._close()

        assert (reloaded_cfg.help_width, reloaded_cfg.help_height, reloaded_cfg.help_x, reloaded_cfg.help_y) == (940, 590, 140, 100)

        reloaded2 = AppConfig.load()
        assert (reloaded2.help_width, reloaded2.help_height, reloaded2.help_x, reloaded2.help_y) == (940, 590, 140, 100)
        hd2 = HelpDialog(parent=root, config=reloaded2)
        hd2.update()
        assert parse_geometry_string(hd2.geometry()) == (940, 590, 140, 100)
        hd2._close()
    finally:
        history.close()
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_settings_about_check_updates_flows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    import tkinter as tk
    from just_photo_copier.ui import dialogs as dialogs_mod
    from just_photo_copier.ui import settings_dialog as settings_mod
    from just_photo_copier.updates import ReleaseInfo, UpdateCheckResult

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    cfg = AppConfig.load()
    cfg.language = "ru"
    set_locale("ru")
    history = HistoryDB()
    root = tk.Tk()
    root.geometry("400x300+10+10")
    root.update()

    try:
        dlg = SettingsDialog(parent=root, config=cfg, history=history, on_changed=lambda: None)
        dlg._select_page("about")
        dlg.update()

        assert dlg._check_updates_btn.winfo_exists()
        assert dlg._check_updates_btn._text == "Проверить обновления"
        assert dlg._version_history_btn.winfo_exists()
        assert dlg._version_history_btn._text == "История версий"
        assert dlg._check_updates_btn.winfo_rootx() < dlg._version_history_btn.winfo_rootx()

        assert cfg.check_updates_on_startup is True
        assert dlg._upd_switch._text_lbl is not None
        assert dlg._upd_switch._text_lbl.cget("text") == "Проверять обновления при запуске"
        assert dlg._upd_switch._switch_lbl.winfo_rooty() > dlg._check_updates_btn.winfo_rooty()
        assert dlg._check_updates_startup_var.get() is True
        dlg._upd_switch.invoke()
        assert cfg.check_updates_on_startup is False
        assert AppConfig.load().check_updates_on_startup is False
        dlg._upd_switch.invoke()
        assert cfg.check_updates_on_startup is True
        assert AppConfig.load().check_updates_on_startup is True

        # 1) Up-to-date path -> shows localized info notification
        infos: list[tuple[str, str]] = []
        monkeypatch.setattr(
            settings_mod.messagebox,
            "showinfo",
            lambda title, body, **_kw: infos.append((title, body)) or "ok",
        )
        up_to_date_res = UpdateCheckResult(
            current_version="0.7.1",
            latest=ReleaseInfo(
                tag="v0.7.1",
                version="0.7.1",
                name="v0.7.1",
                body="",
                html_url="",
                published_at="",
            ),
            newer_releases=[],
            releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
        )
        monkeypatch.setattr(settings_mod, "check_for_updates", lambda **_kw: up_to_date_res)
        dlg._on_check_updates_clicked()
        deadline = time.monotonic() + 2.0
        while not infos and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert len(infos) == 1
        assert "0.7.1" in infos[0][1]

        # 2) Network error path -> shows error messagebox
        errors: list[tuple[str, str]] = []
        monkeypatch.setattr(
            settings_mod.messagebox,
            "showerror",
            lambda title, body, **_kw: errors.append((title, body)) or "ok",
        )
        monkeypatch.setattr(
            settings_mod,
            "check_for_updates",
            lambda **_kw: (_ for _ in ()).throw(RuntimeError("timeout")),
        )
        dlg._on_check_updates_clicked()
        deadline = time.monotonic() + 2.0
        while not errors and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert len(errors) == 1
        assert "timeout" in errors[0][1]

        # 3) Newer releases available -> opens changelog window + opens releases URL on click
        newer_res = UpdateCheckResult(
            current_version="0.7.1",
            latest=ReleaseInfo(
                tag="v0.8.0",
                version="0.8.0",
                name="Release 0.8.0",
                body="- Added update checker",
                html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
                published_at="2026-12-25T10:00:00Z",
            ),
            newer_releases=[
                ReleaseInfo(
                    tag="v0.8.0",
                    version="0.8.0",
                    name="v0.8.0 — Update Checker",
                    body="### What's New\n\n- **Updates**: Added `updates.py`\n  - Sub-item detail",
                    html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
                    published_at="2026-12-25T10:00:00Z",
                ),
                ReleaseInfo(
                    tag="v0.7.2",
                    version="0.7.2",
                    name="v0.7.2",
                    body="- Minor fix",
                    html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.7.2",
                    published_at="2026-12-21T10:00:00Z",
                ),
            ],
            releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
        )
        monkeypatch.setattr(settings_mod, "check_for_updates", lambda **_kw: newer_res)
        opened_urls: list[str] = []
        monkeypatch.setattr(
            dialogs_mod.webbrowser,
            "open",
            lambda url: opened_urls.append(url) or True,
        )

        dlg._on_check_updates_clicked()
        deadline = time.monotonic() + 2.0
        while dlg._update_dialog is None and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        upd_dlg = dlg._update_dialog
        assert upd_dlg is not None and upd_dlg.winfo_exists()
        upd_dlg.update()

        changelog_dump = upd_dlg._changelog_text.get("1.0", "end")
        assert "0.8.0" in changelog_dump
        assert "What's New" in changelog_dump
        assert "###" not in changelog_dump
        assert "**" not in changelog_dump
        assert "`updates.py`" not in changelog_dump
        assert "updates.py" in changelog_dump
        assert "• Updates: Added updates.py" in changelog_dump
        assert "◦ Sub-item detail" in changelog_dump
        assert "0.7.2" in changelog_dump
        assert "v0.7.2" not in changelog_dump
        assert "Minor fix" in changelog_dump

        upd_dlg._open_releases_btn.invoke()
        assert opened_urls == ["https://github.com/KozlovEvgeny/just-photo-copier/releases"]
        upd_dlg._close()

        # 4) Version history button opens VersionHistoryDialog showing releases <= current_version
        hist_res = UpdateCheckResult(
            current_version="0.7.1",
            latest=newer_res.newer_releases[0],
            newer_releases=newer_res.newer_releases,
            releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
            all_releases=[
                newer_res.newer_releases[0],
                ReleaseInfo(
                    tag="v0.7.1",
                    version="0.7.1",
                    name="v0.7.1",
                    body="### Fixes\n\n- Folder **fix** with `path`",
                    html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.7.1",
                    published_at="2026-12-20T17:04:28Z",
                ),
                ReleaseInfo(
                    tag="v0.7.0",
                    version="0.7.0",
                    name="v0.7.0",
                    body="- Initial help window",
                    html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.7.0",
                    published_at="2026-12-20T14:00:00Z",
                ),
            ],
        )
        monkeypatch.setattr(settings_mod, "check_for_updates", lambda **_kw: hist_res)
        dlg._on_version_history_clicked()
        deadline = time.monotonic() + 2.0
        while dlg._history_dialog is None and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        hist_dlg = dlg._history_dialog
        assert hist_dlg is not None and hist_dlg.winfo_exists()
        hist_dlg.update()

        assert hist_dlg.title() == "История версий"
        assert not hist_dlg._update_now_btn.winfo_ismapped()
        hist_dump = hist_dlg._changelog_text.get("1.0", "end")
        assert "0.7.1" in hist_dump
        assert "Folder fix with path" in hist_dump
        assert "0.7.0" in hist_dump
        assert "Initial help window" in hist_dump
        assert "0.8.0" not in hist_dump
        hist_dlg._close()
        dlg._close()
    finally:
        history.close()
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_main_window_startup_update_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from just_photo_copier.updates import ReleaseInfo, UpdateCheckResult

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    # 1) Enabled (default): automatically checks on startup and shows release history dialog
    cfg = AppConfig.load()
    assert cfg.check_updates_on_startup is True
    cfg.language = "ru"
    set_locale("ru")
    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)

    calls: list[str] = []
    newer_res = UpdateCheckResult(
        current_version="0.7.1",
        latest=ReleaseInfo(
            tag="v0.9.0",
            version="0.9.0",
            name="Release 0.9.0",
            body="- Startup update check",
            html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.9.0",
            published_at="2026-12-26T10:00:00Z",
        ),
        newer_releases=[
            ReleaseInfo(
                tag="v0.9.0",
                version="0.9.0",
                name="Release 0.9.0",
                body="- Startup update check",
                html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.9.0",
                published_at="2026-12-26T10:00:00Z",
            )
        ],
        releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
    )

    def _fake_startup_check(**_kw: object) -> UpdateCheckResult:
        calls.append("checked")
        return newer_res

    monkeypatch.setattr(window_mod, "check_for_updates", _fake_startup_check)

    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        deadline = time.monotonic() + 3.0
        while (win._update_dlg is None) and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        assert calls == ["checked"]
        assert win._update_dlg is not None and win._update_dlg.winfo_exists()
        text_dump = win._update_dlg._changelog_text.get("1.0", "end")
        assert "0.9.0" in text_dump
        assert "Release 0.9.0" not in text_dump
        assert "Startup update check" in text_dump
        win._update_dlg._close()
    finally:
        win._on_close()
        exiftool.close()
        history.close()

    # 2) Disabled: does not query GitHub at startup
    cfg_disabled = AppConfig.load()
    cfg_disabled.check_updates_on_startup = False
    history2 = HistoryDB()
    exif2 = ExifToolSession()
    thumbs2 = ThumbnailService(exif2)
    calls.clear()

    win2 = MainWindow(config=cfg_disabled, history=history2, exiftool=exif2, thumbs=thumbs2)
    try:
        deadline = time.monotonic() + 0.8
        while time.monotonic() < deadline:
            win2.update()
            time.sleep(0.02)
        assert calls == []
        assert win2._update_dlg is None
    finally:
        win2._on_close()
        exif2.close()
        history2.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_update_available_dialog_install_and_restart_flows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    import tkinter as tk
    from just_photo_copier.ui import dialogs as dialogs_mod
    from just_photo_copier.ui.dialogs import UpdateAvailableDialog
    from just_photo_copier.updates import (
        AppliedUpdateResult,
        ReleaseInfo,
        UpdateCheckResult,
        UpdatePreconditionError,
    )

    set_locale("ru")
    root = tk.Tk()
    root.geometry("400x300+10+10")
    root.update()

    try:
        res = UpdateCheckResult(
            current_version="0.7.3",
            latest=ReleaseInfo(
                tag="v0.8.0",
                version="0.8.0",
                name="v0.8.0",
                body="### Changes\n\n- Self update",
                html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
                published_at="2026-12-26T10:00:00Z",
            ),
            newer_releases=[
                ReleaseInfo(
                    tag="v0.8.0",
                    version="0.8.0",
                    name="v0.8.0",
                    body="### Changes\n\n- Self update",
                    html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
                    published_at="2026-12-26T10:00:00Z",
                )
            ],
            releases_url="https://github.com/KozlovEvgeny/just-photo-copier/releases",
        )

        # 1) Dirty Git precondition error displays localized error message and restores buttons
        restarted: list[str] = []
        dlg = UpdateAvailableDialog(
            root,
            res,
            lang="ru",
            on_restart_requested=lambda fn: (fn(), restarted.append("done")),
        )
        dlg.update()
        assert dlg._update_now_btn.cget("text") == "Обновить сейчас"

        errors: list[tuple[str, str]] = []
        monkeypatch.setattr(
            dialogs_mod.messagebox,
            "showerror",
            lambda title, body, **_kw: errors.append((title, body)) or "ok",
        )

        def _fail_dirty(*_a: object, **_kw: object) -> AppliedUpdateResult:
            raise UpdatePreconditionError("dirty_git", str(tmp_path))

        monkeypatch.setattr(dialogs_mod, "install_release_update", _fail_dirty)
        dlg._update_now_btn.invoke()
        deadline = time.monotonic() + 2.0
        while not errors and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert len(errors) == 1
        assert "Git" in errors[0][1]
        assert str(dlg._update_now_btn.cget("state")) == "normal"
        assert str(dlg._open_releases_btn.cget("state")) == "normal"

        # 2) Successful install prompts restart and relaunches cleanly
        prompts: list[tuple[str, str]] = []
        relaunched: list[AppliedUpdateResult] = []
        monkeypatch.setattr(
            dialogs_mod.messagebox,
            "askyesno",
            lambda title, body, **_kw: prompts.append((title, body)) or True,
        )
        monkeypatch.setattr(
            dialogs_mod,
            "relaunch_application",
            lambda applied: relaunched.append(applied),
        )

        def _ok_install(*_a: object, progress_cb=None, **_kw: object) -> AppliedUpdateResult:
            if progress_cb is not None:
                progress_cb("download", 512, 1024)
                progress_cb("install", 0, 0)
            return AppliedUpdateResult(
                version="0.8.0",
                app_root=tmp_path,
                pending_moves=[],
                staging_dir=None,
            )

        monkeypatch.setattr(dialogs_mod, "install_release_update", _ok_install)
        dlg._update_now_btn.invoke()
        deadline = time.monotonic() + 2.0
        while not restarted and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert len(prompts) == 1
        assert "0.8.0" in prompts[0][1]
        assert len(relaunched) == 1
        assert relaunched[0].version == "0.8.0"
        assert restarted == ["done"]
        assert not dlg.winfo_exists()
    finally:
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_duplicate_cards_display_recorded_db_dest_instead_of_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from types import SimpleNamespace
    from just_photo_copier.history import compute_quick_hash

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "CARD" / "DCIM"
    src_dir.mkdir(parents=True)
    p1 = src_dir / "IMG_3001.JPG"
    p2 = src_dir / "IMG_3002.JPG"
    Image.new("RGB", (80, 60), color=(30, 80, 140)).save(p1)
    Image.new("RGB", (80, 60), color=(140, 80, 30)).save(p2)

    dest_root = tmp_path / "PICTURES"
    other_root = tmp_path / "OLD_ARCHIVE"
    recorded_p1 = dest_root / "2026" / "OldSubfolder" / "Renamed_From_DB.JPG"

    cfg = AppConfig.load()
    cfg.photo_dest_dir = str(dest_root)
    cfg.photo_subfolder_template = "CurrentTemplate/{YYYY}"
    cfg.photo_filename_template = "Current_{orig}"
    cfg.include_local_subfolders = True
    cfg.save()
    set_locale(cfg.language)

    history = HistoryDB()
    qhash1 = compute_quick_hash(p1)
    history.record_import(
        quick_hash=qhash1,
        full_hash="fh3001",
        file_size=p1.stat().st_size,
        orig_name=p1.name,
        taken_at="2026-12-21T10:00:00",
        dest_path=str(recorded_p1),
    )

    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)
    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(tmp_path / "CARD"),
    )

    try:
        deadline = time.monotonic() + 5.0
        while len(win._cards) < 2 and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)

        by_name = {it.filename: it for it in win._all_items}
        c1 = win._cards[by_name["IMG_3001.JPG"].uid]
        c2 = win._cards[by_name["IMG_3002.JPG"].uid]

        # Duplicate card displays actual recorded DB subfolder & filename (not CurrentTemplate / Current_)
        assert c1.subfolder_lbl.cget("text") == "2026/OldSubfolder/"
        assert c1.new_name_lbl.cget("text") == "→ Renamed_From_DB.JPG"

        # Focusing duplicate shows recorded full path & composite item details in unified status bar
        win._on_card_click(by_name["IMG_3001.JPG"], SimpleNamespace(state=0))
        assert win._item_info_lbl.master is win._info_col
        assert win._global_status_bar.master is win
        assert "IMG_3001.JPG" in win._item_info_full
        assert win._dest_preview_lbl.master is win._info_col
        assert win._dest_preview_full == f"→ {recorded_p1}"
        assert win._dest_preview_tip._text == str(recorded_p1)

        # Non-duplicate card still shows current template preview
        assert c2.subfolder_lbl.cget("text").startswith("CurrentTemplate/")
        assert c2.new_name_lbl.cget("text") == "→ Current_IMG_3002.JPG"

        # When photo_dest_dir points elsewhere, duplicate outside base_dir shows full parent directory (ellipsized in card)
        cfg.photo_dest_dir = str(other_root)
        win._refresh_card_new_names()
        assert win._format_card_subfolder(by_name["IMG_3001.JPG"], 1) == f"{recorded_p1.parent}/"
        assert c1.subfolder_lbl.cget("text").endswith("OldSubfolder/")

        # Marking second card downloaded updates its card immediately to computed template DB dest
        cfg.photo_dest_dir = str(dest_root)
        win._refresh_card_new_names()
        win._on_card_click(by_name["IMG_3002.JPG"], SimpleNamespace(state=0))
        win._apply_mark_downloaded([by_name["IMG_3002.JPG"]])
        assert c2.item.is_duplicate is True
        assert c2.subfolder_lbl.cget("text").startswith("CurrentTemplate/")
        assert c2.new_name_lbl.cget("text") == "→ Current_IMG_3002.JPG"
    finally:
        win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_toolbar_split_unmark_and_card_context_menu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from types import SimpleNamespace

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "CARD" / "DCIM"
    src_dir.mkdir(parents=True)
    for name, color in (("IMG_4001.JPG", (20, 60, 120)), ("IMG_4002.JPG", (120, 60, 20))):
        Image.new("RGB", (80, 60), color=color).save(src_dir / name)

    cfg = AppConfig.load()
    cfg.photo_dest_dir = str(tmp_path / "PICTURES")
    cfg.language = "ru"
    cfg.include_local_subfolders = True
    cfg.save()
    set_locale("ru")

    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)
    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(tmp_path / "CARD"),
    )

    try:
        deadline = time.monotonic() + 5.0
        while len(win._cards) < 2 and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        win.update()

        # 1) Verify toolbar geometry:
        #    - top selection bar holds quick filter chips + selection actions above grid
        #    - bottom action dock holds Re-import switch + Mark + Unmark + Import in order
        assert win._mark_dup_btn._text == ""
        assert win._mark_dup_btn._variant == "accent"
        assert win._mark_dup_btn._icon == ("import", "checkbox_checked")
        assert win._unmark_dup_btn._text == ""
        assert win._unmark_dup_btn._variant == "accent"
        assert int(win._mark_dup_btn.cget("padx")) == int(win._import_btn.cget("padx"))
        assert int(win._unmark_dup_btn.cget("padx")) == int(win._import_btn.cget("padx"))
        expected_pad = 2 * int(win._import_btn.cget("padx")) + 2  # left+right padx + 1px border each side
        assert win._mark_dup_btn.winfo_width() == win._mark_dup_btn._img_ref.width() + expected_pad
        assert win._unmark_dup_btn.winfo_width() == win._unmark_dup_btn._img_ref.width() + expected_pad
        assert win._unmark_dup_btn._icon == ("import", "checkbox_empty")
        assert win._mark_dup_btn._img_ref.width() > win._mark_dup_btn._img_ref.height()
        assert win._unmark_dup_btn._img_ref.width() > win._unmark_dup_btn._img_ref.height()
        for theme_name in ("dark", "gray", "dark_orange", "light", "light_gray", "light_orange"):
            cfg.theme = theme_name
            win.apply_current_theme()
            assert win._mark_dup_btn._img_ref.width() > win._mark_dup_btn._img_ref.height()
            assert win._unmark_dup_btn._img_ref.width() > win._unmark_dup_btn._img_ref.height()
            assert getattr(win, "_sort_icon_img", None) is not None
            assert getattr(win, "_select_icon_img", None) is not None
            assert getattr(win, "_empty_icon_img", None) is not None
        win.update()
        empty_rgba = window_mod.widgets_mod._render_icon_rgba if hasattr(window_mod, "widgets_mod") else None
        assert empty_rgba is None  # render helper lives in widgets module
        from just_photo_copier.ui.widgets import _render_icon_rgba
        empty_img = _render_icon_rgba("checkbox_empty", "#ffffff", 56, (0, 0, 0, 0))
        checked_img = _render_icon_rgba("checkbox_checked", "#ffffff", 56, (0, 0, 0, 0))
        assert checked_img.crop((16, 16, 40, 40)).getbbox() is not None
        assert empty_img.crop((16, 16, 40, 40)).getbbox() is None
        assert win._import_btn._text.startswith("Импорт")
        assert not win._import_btn._text.startswith("Импортировать")
        assert win._select_var.get() == "Выделить файлы"
        assert list(win._select_combo["values"]) == ["Все файлы", "Новые файлы", "Отсутствующие файлы", "Файлы с ошибкой", "Снять выделение"]
        assert win._sort_lbl.cget("text") == ""
        assert getattr(win, "_sort_icon_img", None) is not None
        assert getattr(win, "_select_icon_img", None) is not None
        assert win._sort_lbl.winfo_rootx() < win._sort_combo.winfo_rootx()
        assert win._select_icon_lbl.winfo_rootx() < win._select_combo.winfo_rootx()
        assert abs(win._sort_lbl.winfo_rootx() - win._select_icon_lbl.winfo_rootx()) <= 2
        assert win._sort_combo.winfo_width() == win._select_combo.winfo_width()
        assert abs(win._sort_combo.winfo_rootx() - win._select_combo.winfo_rootx()) <= 2
        assert win._settings_btn.master is win._search_row
        assert win._settings_btn._text == ""
        assert win._settings_btn._icon == "settings"
        assert win._sort_combo.winfo_rootx() < win._settings_btn.winfo_rootx()
        assert win._help_btn.master is win._top_action_col
        assert abs(win._settings_btn.winfo_rootx() - win._help_btn.winfo_rootx()) <= 2
        assert win._help_btn.winfo_rooty() < win._settings_btn.winfo_rooty()
        win._settings_btn.invoke()
        win.update()
        assert win._settings_dlg is not None and win._settings_dlg.winfo_exists()
        win._settings_dlg._close()
        assert win._top_action_col.master is win._top_bar
        assert (
            win._source_pill.winfo_rootx()
            < win._mark_dup_btn.winfo_rootx()
            < win._unmark_dup_btn.winfo_rootx()
            < win._import_btn.winfo_rootx()
            < win._help_btn.winfo_rootx()
        )
        assert win._import_btn.winfo_rooty() < win._chips_row.winfo_rooty()
        assert not hasattr(win, "_bot_sep")
        assert win._status_idle_frame.master is win._global_status_right
        assert win._global_status_bar.winfo_width() > win._main_area.winfo_width()
        assert win._version_lbl.master is win._global_status_left
        assert win._version_lbl.cget("text") == f"{window_mod.APP_NAME} {window_mod.__version__}"
        assert str(win._item_info_lbl.cget("anchor")) == "e"
        assert "Ctrl+A" in tr_for("ru", "main.card.hint_default")
        assert "Ctrl+Shift+A" in tr_for("ru", "main.card.hint_default")
        assert "Ctrl+A" in tr_for("en", "main.card.hint_default")
        assert "Ctrl+Shift+A" in tr_for("en", "main.card.hint_default")
        assert (
            win._version_lbl.winfo_rootx()
            < win._main_area.winfo_rootx()
            <= win._sum_pill.winfo_rootx()
            < win._item_info_lbl.winfo_rootx()
        )
        # Action controls align cleanly with the left side of the main area at the paned divider
        assert abs(win._sum_pill.winfo_rootx() - win._filter_chips["all"].winfo_rootx()) <= 4
        win._paned.sashpos(0, 320)
        win.update()
        assert abs(win._global_status_right.winfo_rootx() - win._main_area.winfo_rootx()) <= 2

        by_name = {it.filename: it for it in win._all_items}
        item1 = by_name["IMG_4001.JPG"]
        item2 = by_name["IMG_4002.JPG"]

        # 2) Right-click context menu on unselected card 2 -> Mark as downloaded
        win._set_selection_mode("none")
        assert win._unmark_dup_btn._disabled is True
        win.update()

        monkeypatch.setattr(window_mod.messagebox, "askyesno", lambda *_a, **_kw: True)
        monkeypatch.setattr(
            window_mod.tk.Menu,
            "tk_popup",
            lambda self_menu, *_a: None,
        )
        ev = SimpleNamespace(
            x_root=win.winfo_rootx() + 100,
            y_root=win.winfo_rooty() + 100,
        )
        win._on_card_context_menu(item2, ev)  # type: ignore[arg-type]
        menu = win._card_context_menu
        assert menu.entrycget(0, "label") == "Отметить скачанным"
        assert menu.entrycget(1, "label") == "Снять отметку"
        assert str(menu.entrycget(0, "state")) == "normal"
        assert str(menu.entrycget(1, "state")) == "disabled"

        menu.invoke(0)
        assert item2.is_duplicate is True
        assert history.count() == 1

        # 3) Right-click context menu on duplicate card 2 -> Unmark removes DB record
        win._on_card_context_menu(item2, ev)  # type: ignore[arg-type]
        assert str(menu.entrycget(1, "state")) == "normal"
        menu.invoke(1)
        assert item2.is_duplicate is False
        assert item2.duplicate_dest == ""
        assert history.count() == 0

        # 4) Toolbar button Unmark works on selected duplicate items
        win._apply_mark_downloaded([item1])
        assert item1.is_duplicate is True
        assert history.count() == 1
        item1.selected = True
        win._update_counters()
        assert win._unmark_dup_btn._disabled is False
        win._on_unmark_downloaded_clicked()
        assert item1.is_duplicate is False
        assert item1.duplicate_dest == ""
        assert history.count() == 0
        assert win._unmark_dup_btn._disabled is True
    finally:
        win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_missing_destination_badge_and_selection_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from just_photo_copier.history import compute_quick_hash
    from just_photo_copier.ui.theme import PALETTE

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "CARD" / "DCIM"
    src_dir.mkdir(parents=True)
    p_present = src_dir / "IMG_5001.JPG"
    p_missing = src_dir / "IMG_5002.JPG"
    Image.new("RGB", (80, 60), color=(40, 120, 40)).save(p_present)
    Image.new("RGB", (80, 60), color=(120, 40, 40)).save(p_missing)

    dest_present = tmp_path / "PICTURES" / "2026" / "IMG_5001.JPG"
    dest_present.parent.mkdir(parents=True)
    dest_present.write_bytes(p_present.read_bytes())
    dest_missing = tmp_path / "PICTURES" / "2026" / "IMG_5002_deleted.JPG"  # intentionally absent

    cfg = AppConfig.load()
    cfg.photo_dest_dir = str(tmp_path / "PICTURES")
    cfg.language = "ru"
    cfg.include_local_subfolders = True
    cfg.save()
    set_locale("ru")

    history = HistoryDB()
    history.record_import(
        quick_hash=compute_quick_hash(p_present),
        full_hash="fh5001",
        file_size=p_present.stat().st_size,
        orig_name=p_present.name,
        taken_at="2026-12-21T10:00:00",
        dest_path=str(dest_present),
    )
    history.record_import(
        quick_hash=compute_quick_hash(p_missing),
        full_hash="fh5002",
        file_size=p_missing.stat().st_size,
        orig_name=p_missing.name,
        taken_at="2026-12-21T10:01:00",
        dest_path=str(dest_missing),
    )

    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)
    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(tmp_path / "CARD"),
    )

    try:
        deadline = time.monotonic() + 5.0
        while len(win._cards) < 2 and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        win.update()

        by_name = {it.filename: it for it in win._all_items}
        c_present = win._cards[by_name["IMG_5001.JPG"].uid]
        c_missing = win._cards[by_name["IMG_5002.JPG"].uid]

        # Card has zero inner padding around thumbnail, no overlay checkbox, and icons sit below thumb_box
        assert not hasattr(c_present, "chk")
        assert int(c_present.frame.cget("padx")) == 0
        assert int(c_present.frame.cget("pady")) == 0
        assert c_present.badges_row.winfo_rooty() >= c_present.thumb_box.winfo_rooty() + c_present.thumb_box.winfo_height() - 1
        assert c_present.type_badge.winfo_ismapped() == 1
        assert c_present.type_badge.cget("text") == ""
        assert bool(c_present.type_badge.cget("image"))

        # Present file has Downloaded checkbox icon only (no Missing crossed-checkbox icon)
        assert c_present.dup_badge.winfo_ismapped() == 1
        assert c_present.dup_badge.cget("text") == ""
        assert bool(c_present.dup_badge.cget("image"))
        assert c_present.missing_badge.winfo_ismapped() == 0

        # Missing file has BOTH Downloaded (checked checkbox) and Missing (crossed checkbox) icons below thumb_box
        assert c_missing.dup_badge.winfo_ismapped() == 1
        assert c_missing.missing_badge.winfo_ismapped() == 1
        assert c_missing.missing_badge.cget("text") == ""
        assert bool(c_missing.missing_badge.cget("image"))
        assert c_missing.missing_badge.master is c_missing.badges_row
        assert c_missing.dup_badge.master is c_missing.badges_row
        assert c_missing.missing_badge.winfo_rooty() >= c_missing.thumb_box.winfo_rooty() + c_missing.thumb_box.winfo_height() - 1
        assert c_missing.missing_badge.winfo_rootx() < c_missing.dup_badge.winfo_rootx()

        # Verify all new card vector icons render distinct non-empty shapes
        from just_photo_copier.ui.widgets import _render_icon_rgba
        rendered_bytes = set()
        for icon_name in ("checkbox_checked", "checkbox_crossed", "media_photo", "media_raw", "media_pair", "media_video"):
            im = _render_icon_rgba(icon_name, "#ffffff", 56, (0, 0, 0, 0))
            assert im.getbbox() is not None, f"Empty icon {icon_name}"
            rendered_bytes.add(im.tobytes())
        assert len(rendered_bytes) == 6

        # FilterChip shows missing count and no standalone Missing button exists on toolbar
        assert win._filter_chips["missing"]._count == 1
        assert not hasattr(win, "_select_missing_btn")

        # Choosing Missing from Selection dropdown selects only missing items (even if filter was "new")
        win._on_chip_selected("new")
        win._select_combo.current(2)
        win._on_select_combo_chosen()
        assert win._filter_var.get() == "missing"
        assert win._select_var.get() == "Выделить файлы"
        assert by_name["IMG_5001.JPG"].selected is False
        assert by_name["IMG_5002.JPG"].selected is True

        # Unmarking clears yellow badge and resets Missing chip count
        win._apply_unmark_downloaded([by_name["IMG_5002.JPG"]])
        win.update()
        c_missing = win._cards[by_name["IMG_5002.JPG"].uid]
        assert c_missing.missing_badge.winfo_ismapped() == 0
        assert win._filter_chips["missing"]._count == 0

        # Opening a new source resets filters and auto-selects all new files (leaving duplicates unchecked)
        src2 = tmp_path / "CARD2"
        src2.mkdir()
        n1 = src2 / "NEW_6001.JPG"
        n2 = src2 / "NEW_6002.JPG"
        dup2 = src2 / "DUP_6003.JPG"
        for p_img, col in ((n1, (10, 80, 120)), (n2, (20, 90, 130)), (dup2, (30, 100, 140))):
            Image.new("RGB", (80, 60), color=col).save(p_img)
        history.record_import(
            quick_hash=compute_quick_hash(dup2),
            full_hash="fh6003",
            file_size=dup2.stat().st_size,
            orig_name=dup2.name,
            taken_at="2026-12-22T10:00:00",
            dest_path=str(tmp_path / "PICTURES" / "2026" / dup2.name),
        )
        win._on_chip_selected("missing")
        win._search_var.set("no_match")
        win._open_local_folder(str(src2))
        deadline2 = time.monotonic() + 5.0
        while (win._is_busy or len(win._cards) < 3) and time.monotonic() < deadline2:
            win.update()
            time.sleep(0.02)
        win.update()

        assert win._filter_var.get() == "all"
        assert win._search_var.get() == ""
        by2 = {it.filename: it for it in win._all_items}
        assert by2["NEW_6001.JPG"].selected is True
        assert by2["NEW_6002.JPG"].selected is True
        assert by2["DUP_6003.JPG"].selected is False
        assert win._cards[by2["NEW_6001.JPG"].uid].var.get() is True
        assert win._cards[by2["NEW_6002.JPG"].uid].var.get() is True
        assert win._cards[by2["DUP_6003.JPG"].uid].var.get() is False
    finally:
        win._on_close()
        exiftool.close()
        history.close()


def test_sidebar_photo_prefix_wraplength_and_sash_persistence(tmp_path: Path, monkeypatch) -> None:
    """Photo destination label gets 'Photos:/Фото:' prefix, wraps dynamically, and sash width persists."""
    import time

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    photo_dir = tmp_path / "Data" / "Photos" / "Fresh"
    video_dir = tmp_path / "Data" / "Photos" / "Fresh" / "fresh video"
    photo_dir.mkdir(parents=True)
    video_dir.mkdir(parents=True)

    cfg = AppConfig(
        photo_dest_dir=str(photo_dir),
        video_dest_dir=str(video_dir),
        separate_video_dir=True,
        language="ru",
        check_updates_on_startup=False,
    )
    cfg.save()
    set_locale("ru")

    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool=exiftool, cache_dir=tmp_path / "thumbs")
    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        # Wait until initial layout & sash arm complete
        deadline = time.monotonic() + 2.0
        while not win._sash_ready and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        win.update()

        assert win._dest_photo_tag.cget("text") == "Фото"
        assert win._dest_video_tag.cget("text") == "Видео"
        assert win._dest_video_row.winfo_ismapped()
        assert win._dest_photo_tag.winfo_width() == win._dest_video_tag.winfo_width()
        assert win._dest_photo_tag.winfo_height() == win._dest_video_tag.winfo_height()
        assert win._dest_photo_path_lbl.winfo_x() == win._dest_video_path_lbl.winfo_x()
        assert win._dest_tip._text == f"Фото: {photo_dir}\nВидео: {video_dir}"

        # Verify without separate video folder the Фото tag stays present and video row hides
        cfg.separate_video_dir = False
        win._update_dest_summary()
        assert win._dest_photo_tag.cget("text") == "Фото"
        assert not win._dest_video_row.winfo_ismapped()
        assert win._dest_tip._text == f"Фото: {photo_dir}"
        cfg.separate_video_dir = True
        win._update_dest_summary()

        assert win._no_devices_lbl is not None
        initial_wrap = int(win._no_devices_lbl.cget("wraplength"))
        initial_photo_txt = win._dest_photo_path_lbl.cget("text")
        initial_video_txt = win._dest_video_path_lbl.cget("text")
        # Drag/move sash wider to 440px and verify wraplength & destination paths expand dynamically
        win._paned.sashpos(0, 440)
        win.update()
        win.update_idletasks()
        wider_wrap = int(win._no_devices_lbl.cget("wraplength"))
        assert wider_wrap > initial_wrap + 100
        assert wider_wrap >= 380
        wider_photo_txt = win._dest_photo_path_lbl.cget("text")
        wider_video_txt = win._dest_video_path_lbl.cget("text")
        assert len(wider_photo_txt) > len(initial_photo_txt)
        assert len(wider_video_txt) > len(initial_video_txt)

        win._on_close()
        assert cfg.sidebar_width == 440

        reloaded = AppConfig.load()
        assert reloaded.sidebar_width == 440
    finally:
        if not win._closing:
            win._on_close()
        exiftool.close()
        history.close()

    # Reopening MainWindow restores saved sidebar_width
    history2 = HistoryDB(tmp_path / "history.db")
    exiftool2 = ExifToolSession()
    thumbs2 = ThumbnailService(exiftool=exiftool2, cache_dir=tmp_path / "thumbs")
    win2 = MainWindow(config=reloaded, history=history2, exiftool=exiftool2, thumbs=thumbs2)
    try:
        deadline = time.monotonic() + 2.0
        while not win2._sash_ready and time.monotonic() < deadline:
            win2.update()
            time.sleep(0.02)
        win2.update()
        assert abs(win2._paned.sashpos(0) - 440) <= 2
        assert win2._no_devices_lbl is not None
        assert int(win2._no_devices_lbl.cget("wraplength")) >= 380
    finally:
        if not win2._closing:
            win2._on_close()
        exiftool2.close()
        history2.close()
        set_locale("en")


def test_main_window_geometry_position_and_maximized_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MainWindow remembers size & position cleanly and preserves normal bounds when closed maximized."""
    import time
    from just_photo_copier.ui import theme as theme_mod
    from just_photo_copier.ui import window as window_mod
    from just_photo_copier.ui.theme import parse_geometry_string

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    cfg = AppConfig(photo_dest_dir=str(tmp_path), check_updates_on_startup=False)
    cfg.save()

    # 1) Normal window move + resize is persisted (size + x/y) and restored on next launch
    history1 = HistoryDB(tmp_path / "history.db")
    exiftool1 = ExifToolSession()
    thumbs1 = ThumbnailService(exiftool=exiftool1, cache_dir=tmp_path / "thumbs")
    win1 = MainWindow(config=cfg, history=history1, exiftool=exiftool1, thumbs=thumbs1)
    try:
        win1.update()
        win1.geometry("1040x680+110+75")
        win1.update()
        win1._on_close()

        assert (cfg.window_width, cfg.window_height, cfg.window_x, cfg.window_y) == (1040, 680, 110, 75)
        assert cfg.window_maximized is False
    finally:
        if not win1._closing:
            win1._on_close()
        exiftool1.close()
        history1.close()

    reloaded = AppConfig.load()
    assert (reloaded.window_width, reloaded.window_height, reloaded.window_x, reloaded.window_y) == (
        1040,
        680,
        110,
        75,
    )

    # 2) Maximizing preserves normal geometry, sets window_maximized=True, and restores maximized on reopen
    history2 = HistoryDB(tmp_path / "history.db")
    exiftool2 = ExifToolSession()
    thumbs2 = ThumbnailService(exiftool=exiftool2, cache_dir=tmp_path / "thumbs")
    win2 = MainWindow(config=reloaded, history=history2, exiftool=exiftool2, thumbs=thumbs2)
    try:
        win2.update()
        assert parse_geometry_string(win2.geometry()) == (1040, 680, 110, 75)

        # Simulate maximized window (e.g. Windows state()=="zoomed" with maximized size on screen)
        monkeypatch.setattr(theme_mod, "is_window_maximized", lambda w: w is win2)
        win2.geometry("1920x1017+0+0")
        win2.update()
        win2._on_close()

        # Normal window dimensions & position MUST NOT be overwritten by maximized bounds
        assert (reloaded.window_width, reloaded.window_height, reloaded.window_x, reloaded.window_y) == (
            1040,
            680,
            110,
            75,
        )
        assert reloaded.window_maximized is True
    finally:
        if not win2._closing:
            win2._on_close()
        exiftool2.close()
        history2.close()

    reloaded2 = AppConfig.load()
    assert reloaded2.window_maximized is True
    assert (reloaded2.window_width, reloaded2.window_height, reloaded2.window_x, reloaded2.window_y) == (
        1040,
        680,
        110,
        75,
    )

    # 3) Next startup restores normal bounds first and then invokes apply_window_maximized
    maximized_calls: list[MainWindow] = []
    monkeypatch.setattr(window_mod, "apply_window_maximized", lambda w: maximized_calls.append(w))
    history3 = HistoryDB(tmp_path / "history.db")
    exiftool3 = ExifToolSession()
    thumbs3 = ThumbnailService(exiftool=exiftool3, cache_dir=tmp_path / "thumbs")
    win3 = MainWindow(config=reloaded2, history=history3, exiftool=exiftool3, thumbs=thumbs3)
    try:
        deadline = time.monotonic() + 2.0
        while not maximized_calls and time.monotonic() < deadline:
            win3.update()
            time.sleep(0.02)
        assert maximized_calls == [win3]
        assert parse_geometry_string(win3.geometry()) == (1040, 680, 110, 75)
    finally:
        if not win3._closing:
            win3._on_close()
        exiftool3.close()
        history3.close()


def test_hidpi_scaling_scales_main_window_cards_and_dialogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HiDPI detection (e.g. 144 DPI -> 1.5x) scales cards, thumbs, sidebar, and dialogs cleanly."""
    from PIL import Image
    from just_photo_copier.ui import theme as theme_mod
    from just_photo_copier.ui.help_dialog import HelpDialog

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(theme_mod, "detect_linux_xft_dpi", lambda: 144.0)

    src_dir = tmp_path / "SRC"
    src_dir.mkdir()
    Image.new("RGB", (640, 480), color=(30, 120, 210)).save(src_dir / "IMG_9001.JPG")

    cfg = AppConfig(photo_dest_dir=str(tmp_path / "DST"), check_updates_on_startup=False)
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool=exiftool, cache_dir=tmp_path / "thumbs")
    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(src_dir),
    )
    try:
        assert theme_mod.get_ui_scale() == 1.5
        assert win._card_width == 258
        assert win._card_height == 336
        assert win._thumb_w == 252
        assert win._thumb_h == 171
        assert win._desired_sidebar_width() == 372

        import time

        deadline = time.monotonic() + 5.0
        while len(win._cards) < 1 and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        win.update()

        card = next(iter(win._cards.values()))
        assert int(card.frame.cget("width")) == win._card_width
        assert int(card.frame.cget("height")) == win._card_height

        # HelpDialog TOC sidebar scales proportionally as well
        hd = HelpDialog(parent=win, config=cfg)
        try:
            hd.update()
            assert hd._sidebar.cget("width") == theme_mod.scale_px(245)
        finally:
            hd._close()

        # Verify macOS always uses 1.0 logical scaling
        monkeypatch.setattr(theme_mod.sys, "platform", "darwin")
        assert theme_mod.configure_hidpi(win) == 1.0
    finally:
        if not win._closing:
            win._on_close()
        exiftool.close()
        history.close()
        theme_mod._UI_SCALE = 1.0


def test_virtualized_viewport_loads_only_visible_cards_for_large_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Large lists (2,100+ items) create only viewport+buffer cards and load/evict on scroll."""
    import time
    from datetime import datetime
    from just_photo_copier.models import MediaItem, MediaSource, MediaType, SourceType

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    cfg = AppConfig(photo_dest_dir=str(tmp_path), check_updates_on_startup=False)
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession(exiftool_bin="")
    thumbs = ThumbnailService(exiftool=exiftool, cache_dir=tmp_path / "thumbs")
    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        win.update()
        total_items = 2100
        dt = datetime(2026, 7, 15, 12, 0, 0)
        items = [
            MediaItem(
                uid=str(tmp_path / f"IMG_{idx:04d}.JPG"),
                filename=f"IMG_{idx:04d}.JPG",
                stem=f"IMG_{idx:04d}",
                ext=".JPG",
                media_type=MediaType.PHOTO,
                size=1024,
                mtime=1700000000.0,
                taken_at=dt,
                path=tmp_path / f"IMG_{idx:04d}.JPG",
            )
            for idx in range(total_items)
        ]
        win._active_source = MediaSource(
            id="folder:test",
            name="Test",
            subtitle=str(tmp_path),
            source_type=SourceType.FOLDER,
            path=tmp_path,
        )
        win._all_items = items
        win._apply_filters()

        deadline = time.monotonic() + 2.0
        while (win._viewport_after_id is not None or len(win._cards) < 16) and time.monotonic() < deadline:
            win.update()
            time.sleep(0.01)
        win.update()

        # Viewport virtualization keeps live widgets bounded instead of creating 2,100*11 HWNDs
        assert 16 <= len(win._cards) <= 120
        assert items[0].uid in win._cards
        assert items[-1].uid not in win._cards

        # Select All applies across all 2,100 items even before distant cards are materialized
        win._set_selection_mode("all")
        assert all(it.selected for it in items)

        # Scroll far down (~80%): distant top cards are evicted and deep cards materialize selected
        win._canvas.yview_moveto(0.8)
        win._schedule_viewport_cards(delay_ms=1)
        deadline = time.monotonic() + 2.0
        while (win._viewport_after_id is not None or win._scroll_sync_after_id is not None) and time.monotonic() < deadline:
            win.update()
            time.sleep(0.01)
        win.update()

        assert len(win._cards) <= 120
        assert items[0].uid not in win._cards
        assert any(card.seq > 1400 and card.var.get() is True for card in win._cards.values())
    finally:
        if not win._closing:
            win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_directory_picker_remembers_size_and_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Folder chooser applies saved geometry and persists user resizes across opens."""
    import tkinter as tk
    from just_photo_copier.ui import theme as theme_mod

    cfg = AppConfig(photo_dest_dir=str(tmp_path), check_updates_on_startup=False)
    cfg.save()
    assert (cfg.dir_picker_width, cfg.dir_picker_height, cfg.dir_picker_x, cfg.dir_picker_y) == (
        720,
        480,
        None,
        None,
    )

    root = tk.Tk()
    root.geometry("600x400+80+80")
    root.update()
    try:
        # 1) First open uses default 720x480, then user resizes to 860x580+140+110
        seen_initial: list[tuple[int, int]] = []

        def _resize_and_close() -> None:
            if not root.tk.call("winfo", "exists", ".__tk_choosedir"):
                root.after(20, _resize_and_close)
                return
            w_cur = int(root.tk.call("winfo", "width", ".__tk_choosedir"))
            h_cur = int(root.tk.call("winfo", "height", ".__tk_choosedir"))
            if (w_cur, h_cur) != (720, 480) and len(seen_initial) < 25:
                seen_initial.append((w_cur, h_cur))
                root.after(20, _resize_and_close)
                return
            seen_initial.append((w_cur, h_cur))

            def _do_resize() -> None:
                root.tk.call("wm", "geometry", ".__tk_choosedir", "860x580+140+110")
                root.after(80, lambda: root.tk.eval("set ::tk::Priv(selectFilePath) {}"))

            root.after(100, _do_resize)

        root.after(40, _resize_and_close)
        picked1 = theme_mod.pick_directory(
            root, config=cfg, title="Pick 1", initialdir=str(tmp_path)
        )
        assert picked1 == ""
        assert seen_initial[-1] == (720, 480)
        assert (cfg.dir_picker_width, cfg.dir_picker_height, cfg.dir_picker_x, cfg.dir_picker_y) == (
            860,
            580,
            140,
            110,
        )

        # 2) Reloaded config restores 860x580+140+110 on next folder chooser open
        reloaded = AppConfig.load()
        assert (
            reloaded.dir_picker_width,
            reloaded.dir_picker_height,
            reloaded.dir_picker_x,
            reloaded.dir_picker_y,
        ) == (860, 580, 140, 110)

        seen_restored: list[tuple[int, int, int, int] | None] = []

        def _inspect_and_close(tries: int = 0) -> None:
            geom = theme_mod.parse_geometry_string(
                str(root.tk.call("wm", "geometry", ".__tk_choosedir"))
            )
            if geom != (860, 580, 140, 110) and tries < 25:
                root.after(20, lambda: _inspect_and_close(tries + 1))
                return
            seen_restored.append(geom)
            root.tk.eval("set ::tk::Priv(selectFilePath) {}")

        root.after(40, _inspect_and_close)
        theme_mod.pick_directory(
            root, config=reloaded, title="Pick 2", initialdir=str(tmp_path)
        )
        assert seen_restored == [(860, 580, 140, 110)]

        # 3) On Windows/macOS delegates cleanly to native filedialog.askdirectory
        with monkeypatch.context() as mp:
            mp.setattr(theme_mod.sys, "platform", "win32")
            mp.setattr(
                theme_mod.filedialog,
                "askdirectory",
                lambda **_kw: str(tmp_path / "PickedWin"),
            )
            assert (
                theme_mod.pick_directory(
                    root, config=reloaded, title="Win Pick", initialdir=str(tmp_path)
                )
                == str(tmp_path / "PickedWin")
            )

        # 4) Verify pil_image_to_tk falls back cleanly to PNG PhotoImage without PIL.ImageTk
        import sys
        with monkeypatch.context() as mp:
            mp.setitem(sys.modules, "PIL.ImageTk", None)
            from PIL import Image as PILImage
            im = PILImage.new("RGBA", (12, 12), (30, 120, 220, 200))
            ph = theme_mod.pil_image_to_tk(im, master=root)
            assert (ph.width(), ph.height()) == (12, 12)
    finally:
        root.destroy()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_all_controls_have_hover_tooltips_and_composite_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    src_dir = tmp_path / "CARD" / "DCIM"
    src_dir.mkdir(parents=True)
    Image.new("RGB", (64, 48), color=(40, 100, 160)).save(src_dir / "IMG_5001.JPG")

    cfg = AppConfig.load()
    cfg.photo_dest_dir = str(tmp_path / "PICTURES")
    cfg.language = "ru"
    cfg.include_local_subfolders = True
    cfg.save()
    set_locale("ru")

    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)
    win = MainWindow(
        config=cfg,
        history=history,
        exiftool=exiftool,
        thumbs=thumbs,
        initial_folder=str(tmp_path / "CARD"),
    )

    try:
        deadline = time.monotonic() + 5.0
        while len(win._cards) < 1 and time.monotonic() < deadline:
            win.update()
            time.sleep(0.02)
        win.update()

        controls = [
            win._refresh_btn,
            win._choose_import_btn,
            win._open_dest_btn,
            win._choose_dest_btn,
            win._dest_card,
            win._source_pill,
            win._source_copy_btn,
            win._source_open_btn,
            win._settings_btn,
            win._help_btn,
            win._search_bar,
            win._search_bar._clear_lbl,
            win._filters_toggle_btn,
            win._sort_lbl,
            win._sort_combo,
            win._adv_type_combo,
            win._adv_status_combo,
            win._adv_ext_combo,
            win._adv_cam_combo,
            win._date_from_entry,
            win._date_to_entry,
            win._adv_size_combo,
            win._reset_filters_btn,
            *win._drawer_btns,
            *win._filter_chips.values(),
            win._select_icon_lbl,
            win._select_combo,
            win._empty_open_btn,
            win._sum_pill,
            win._mark_dup_btn,
            win._unmark_dup_btn,
            win._import_btn,
            win._cancel_op_btn,
        ]
        for widget in controls:
            tip = getattr(widget, "_jpc_tooltip", None)
            assert tip is not None and bool(tip._text.strip()), f"Missing tooltip on {widget!r}"

        # Composite child labels are bound while nested buttons keep their own distinct tooltips
        assert str(win._dest_photo_path_lbl) in win._dest_card._jpc_tooltip._bound_ids
        assert str(win._source_path_lbl) in win._source_pill._jpc_tooltip._bound_ids
        assert str(win._source_copy_btn) not in win._source_pill._jpc_tooltip._bound_ids
        assert win._source_copy_btn._jpc_tooltip is not win._source_pill._jpc_tooltip

        card = next(iter(win._cards.values()))
        assert not hasattr(card, "chk")
        assert getattr(card.type_badge, "_jpc_tooltip", None) is not None
        assert bool(card.type_badge._jpc_tooltip._text.strip())

        # Delay is doubled to 840 ms and bottom-right corner tooltips clamp inside screen
        tip_obj = win._import_btn._jpc_tooltip
        assert tip_obj._DELAY_MS == 840
        scr_w = max(win.winfo_screenwidth(), win.winfo_vrootwidth())
        scr_h = max(win.winfo_screenheight(), win.winfo_vrootheight())
        with monkeypatch.context() as mp:
            mp.setattr(win._import_btn, "winfo_rootx", lambda: scr_w - 20)
            mp.setattr(win._import_btn, "winfo_rooty", lambda: scr_h - 32)
            mp.setattr(win._import_btn, "winfo_height", lambda: 28)
            tip_obj._show()
            assert tip_obj._tip_win is not None
            tip_obj._tip_win.update_idletasks()
            tx = tip_obj._tip_win.winfo_x()
            ty = tip_obj._tip_win.winfo_y()
            tw = tip_obj._tip_win.winfo_reqwidth()
            th = tip_obj._tip_win.winfo_reqheight()
            assert tx + tw <= scr_w
            assert ty + th <= scr_h
            assert ty < scr_h - 32  # flipped above widget instead of overflowing bottom edge

            # Moving pointer onto the tooltip Toplevel itself must NOT count as inside owner
            with monkeypatch.context() as mp2:
                mp2.setattr(win._import_btn, "winfo_containing", lambda _x, _y: tip_obj._tip_win)
                assert tip_obj._pointer_inside_owner() is False

            # Showing a second tooltip automatically closes the previous active tooltip
            other_tip = win._help_btn._jpc_tooltip
            other_tip._show()
            assert other_tip._tip_win is not None
            assert tip_obj._tip_win is None
            other_tip._hide()

        # Verify direct re-import confirmation dialogs for all-duplicate & mixed import batches
        import just_photo_copier.ui.dialogs as dialogs_mod

        with monkeypatch.context() as mp:
            captured: list[tuple[bool, bool | None]] = []

            def _fake_run_import(*_args, **kwargs):
                captured.append((bool(kwargs.get("force_reimport")), kwargs.get("skip_duplicates")))
                from just_photo_copier.importer import ImportSummary

                return ImportSummary()

            mp.setattr(window_mod, "run_import", _fake_run_import)
            mp.setattr(window_mod.messagebox, "showinfo", lambda *_a, **_kw: "ok")
            it_only = win._all_items[0]
            it_only.is_duplicate = True
            it_only.selected = True

            # Case 1: All selected already downloaded -> No aborts, Yes sets force_reimport=True
            mp.setattr(window_mod.messagebox, "askyesno", lambda *_a, **_kw: False)
            win._on_import_clicked()
            assert captured == []

            mp.setattr(window_mod.messagebox, "askyesno", lambda *_a, **_kw: True)
            win._on_import_clicked()
            deadline = time.monotonic() + 2.0
            while (not captured or win._is_busy) and time.monotonic() < deadline:
                win.update()
                time.sleep(0.01)
            assert captured == [(True, True)]
            captured.clear()

            # Case 2: Mixed batch (duplicate + new) -> Cancel aborts, No skips duplicates, Yes re-imports
            from copy import copy

            new_clone = copy(it_only)
            new_clone.uid = it_only.uid + "_new"
            new_clone.is_duplicate = False
            new_clone.selected = True
            win._all_items.append(new_clone)
            it_only.is_duplicate = True
            it_only.selected = True

            mp.setattr(window_mod.messagebox, "askyesnocancel", lambda *_a, **_kw: None)
            win._on_import_clicked()
            assert captured == []

            mp.setattr(window_mod.messagebox, "askyesnocancel", lambda *_a, **_kw: False)
            win._on_import_clicked()
            deadline = time.monotonic() + 2.0
            while (not captured or win._is_busy) and time.monotonic() < deadline:
                win.update()
                time.sleep(0.01)
            assert captured == [(False, True)]
            captured.clear()

            mp.setattr(window_mod.messagebox, "askyesnocancel", lambda *_a, **_kw: True)
            win._on_import_clicked()
            deadline = time.monotonic() + 2.0
            while (not captured or win._is_busy) and time.monotonic() < deadline:
                win.update()
                time.sleep(0.01)
            assert captured == [(True, True)]

        # Also smoke-test 3-button askyesnocancel dialog
        def _close_cancel_dlg() -> None:
            for child in win.winfo_children():
                if isinstance(child, dialogs_mod.ThemedMessageDialog):
                    assert len(child._buttons) == 3
                    child._buttons[2].invoke()  # Cancel -> None
                    return

        win.after(40, _close_cancel_dlg)
        assert dialogs_mod.messagebox.askyesnocancel("T", "M", parent=win) is None

        # Settings & Help dialog controls also have tooltips
        win._on_settings_clicked()
        win.update()
        assert win._settings_dlg is not None
        assert bool(win._settings_dlg._close_btn._jpc_tooltip._text.strip())
        assert bool(win._settings_dlg._check_updates_btn._jpc_tooltip._text.strip())
        assert bool(win._settings_dlg._version_history_btn._jpc_tooltip._text.strip())
        win._settings_dlg._close()

        win._on_help_clicked()
        win.update()
        assert win._help_dlg is not None
        assert bool(win._help_dlg._close_btn._jpc_tooltip._text.strip())
        assert bool(win._help_dlg._check_updates_btn._jpc_tooltip._text.strip()) if hasattr(win._help_dlg, "_check_updates_btn") else True
        win._help_dlg._close()
    finally:
        win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_settings_custom_template_presets_create_rename_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Users can rename 'Свой шаблон', create multiple custom presets, switch, rename, and delete them."""
    from types import SimpleNamespace
    from just_photo_copier.ui import dialogs as dialogs_mod, settings_dialog as sd_mod

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    cfg = AppConfig(
        photo_dest_dir=str(tmp_path / "Photos"),
        photo_subfolder_template="{YYYY}/{YYYY}-{MM} {label}",
        photo_filename_template="{YYYY}-{MM}-{DD} {cam} {num}",
        language="ru",
        theme="gray",
        check_updates_on_startup=False,
    )
    cfg.save()
    set_locale("ru")

    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)
    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        dlg = SettingsDialog(
            parent=win,
            config=cfg,
            history=history,
            on_changed=win.apply_current_theme,
            initial_page="templates",
        )
        dlg.update()

        # Custom templates start on "Свой шаблон" with Rename enabled and Delete disabled
        assert dlg._photo_sub_preset_var.get() == "Свой шаблон"
        assert dlg._photo_name_preset_var.get() == "Свой шаблон"
        assert dlg._photo_sub_add_btn._disabled is False
        assert dlg._photo_sub_rename_btn._disabled is False
        assert dlg._photo_sub_del_btn._disabled is True
        for btn in (
            dlg._photo_sub_add_btn,
            dlg._photo_sub_rename_btn,
            dlg._photo_sub_del_btn,
            dlg._photo_name_add_btn,
            dlg._photo_name_rename_btn,
            dlg._photo_name_del_btn,
        ):
            assert getattr(btn, "_jpc_tooltip", None) is not None
            assert bool(btn._jpc_tooltip._text.strip())

        # Smoke-test ThemedInputDialog confirm flow directly
        def _confirm_input() -> None:
            for child in dlg.winfo_children():
                if isinstance(child, dialogs_mod.ThemedInputDialog):
                    child._var.set("Свадьбы")
                    child._on_ok()
                    return

        dlg.after(40, _confirm_input)
        dlg._on_rename_custom_preset("sub")
        dlg.update()
        assert cfg.custom_subfolder_presets == [{"name": "Свадьбы", "template": "{YYYY}/{YYYY}-{MM} {label}"}]
        assert dlg._photo_sub_preset_var.get() == "Свадьбы"
        assert dlg._photo_sub_rename_btn._disabled is False
        assert dlg._photo_sub_del_btn._disabled is False

        # Create a second custom subfolder preset and two custom filename presets
        dlg._photo_sub_var.set("{YYYY}/{cam}/{YYYY}-{MM}-{DD}")
        assert dlg._photo_sub_preset_var.get() == "Свой шаблон"
        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askstring", lambda *_a, **_kw: "Студия")
            dlg._on_add_custom_preset("sub")
        assert [p["name"] for p in cfg.custom_subfolder_presets] == ["Свадьбы", "Студия"]
        assert dlg._photo_sub_preset_var.get() == "Студия"

        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askstring", lambda *_a, **_kw: "Камера и номер")
            dlg._on_rename_custom_preset("name")
        dlg._photo_name_var.set("{YYYY}{MM}{DD}_{cam}_{seq}")
        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askstring", lambda *_a, **_kw: "Серия")
            dlg._on_add_custom_preset("name")
        assert [p["name"] for p in cfg.custom_filename_presets] == ["Камера и номер", "Серия"]
        assert dlg._photo_name_preset_var.get() == "Серия"

        # Switching between custom subfolder presets restores their templates
        wed_idx = list(dlg._photo_sub_combo["values"]).index("Свадьбы")
        dlg._photo_sub_combo.current(wed_idx)
        dlg._on_photo_sub_preset()
        assert dlg._photo_sub_var.get() == "{YYYY}/{YYYY}-{MM} {label}"
        assert cfg.photo_subfolder_template == "{YYYY}/{YYYY}-{MM} {label}"

        # Rename existing custom preset "Свадьбы" -> "Свадебная съёмка"
        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askstring", lambda *_a, **_kw: "Свадебная съёмка")
            dlg._on_rename_custom_preset("sub")
        assert [p["name"] for p in cfg.custom_subfolder_presets] == ["Свадебная съёмка", "Студия"]
        assert dlg._photo_sub_preset_var.get() == "Свадебная съёмка"

        # Reserved names ("Свой шаблон" or built-in preset name) are rejected with warning
        warnings: list[str] = []
        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askstring", lambda *_a, **_kw: "Свой шаблон")
            mp.setattr(sd_mod.messagebox, "showwarning", lambda _t, m, **_kw: warnings.append(m))
            dlg._on_rename_custom_preset("sub")
        assert len(warnings) == 1
        assert [p["name"] for p in cfg.custom_subfolder_presets] == ["Свадебная съёмка", "Студия"]

        # Deleting a custom preset removes it while keeping the current template string in the entry
        with monkeypatch.context() as mp:
            mp.setattr(sd_mod.messagebox, "askyesno", lambda *_a, **_kw: True)
            dlg._on_delete_custom_preset("sub")
        assert [p["name"] for p in cfg.custom_subfolder_presets] == ["Студия"]
        assert dlg._photo_sub_var.get() == "{YYYY}/{YYYY}-{MM} {label}"
        assert dlg._photo_sub_preset_var.get() == "Свой шаблон"
        assert dlg._photo_sub_del_btn._disabled is True

        # Selecting a built-in preset disables both Rename and Delete
        dlg._photo_sub_combo.current(0)
        dlg._on_photo_sub_preset()
        assert dlg._photo_sub_rename_btn._disabled is True
        assert dlg._photo_sub_del_btn._disabled is True

        dlg._close()

        # Reopening SettingsDialog restores saved custom presets from config
        reloaded = AppConfig.load()
        assert [p["name"] for p in reloaded.custom_subfolder_presets] == ["Студия"]
        assert [p["name"] for p in reloaded.custom_filename_presets] == ["Камера и номер", "Серия"]

        # Right-click context menu on recent folders in sidebar removes one or clears all
        f1 = tmp_path / "FolderA"
        f2 = tmp_path / "FolderB"
        f1.mkdir()
        f2.mkdir()
        cfg.add_recent_folder(str(f1))
        cfg.add_recent_folder(str(f2))
        cfg.save()
        win._rebuild_recent_list()
        win.update()
        assert len(win._recent_container.winfo_children()) == 2

        with monkeypatch.context() as mp:
            mp.setattr(window_mod.tk.Menu, "tk_popup", lambda self_menu, *_a: None)
            ev = SimpleNamespace(x_root=win.winfo_rootx() + 40, y_root=win.winfo_rooty() + 180)
            assert win._on_recent_folder_context_menu(str(f2), ev) == "break"
            menu = win._recent_context_menu
            assert menu.entrycget(0, "label") == "Удалить из истории"
            assert menu.entrycget(2, "label") == "Очистить историю папок"
            menu.invoke(0)
            win.update()
            assert cfg.recent_folders == [str(f1)]
            assert len(win._recent_container.winfo_children()) == 1
            assert AppConfig.load().recent_folders == [str(f1)]

            # Add a second folder again and invoke "Clear folder history"
            cfg.add_recent_folder(str(f2))
            win._rebuild_recent_list()
            assert win._on_recent_folder_context_menu(str(f2), ev) == "break"
            win._recent_context_menu.invoke(2)
            win.update()
            assert cfg.recent_folders == []
            assert len(win._recent_container.winfo_children()) == 0
            assert AppConfig.load().recent_folders == []

        # Live popup_context_menu keeps grab while posted and dismisses cleanly on focus loss / Escape / all OSes
        from just_photo_copier.ui import theme as theme_mod
        cfg.add_recent_folder(str(f1))
        win._rebuild_recent_list()
        win.focus_force()
        win.update()
        win._on_recent_folder_context_menu(str(f1), SimpleNamespace(x_root=win.winfo_rootx() + 40, y_root=win.winfo_rooty() + 180))
        win.update()
        assert win._recent_context_menu.winfo_ismapped() == 1
        assert theme_mod._ACTIVE_CONTEXT_MENU is win._recent_context_menu
        assert theme_mod._ACTIVE_MENU_WATCH_ID is not None
        theme_mod.dismiss_active_context_menu()
        win.update()
        assert win._recent_context_menu.winfo_ismapped() == 0
        assert win.grab_current() is None
        assert theme_mod._ACTIVE_CONTEXT_MENU is None
        assert theme_mod._ACTIVE_MENU_WATCH_ID is None

        # Verify synchronous Win32 & macOS popup paths (focus before Win32 TrackPopupMenu + cleanup)
        for plat in ("win32", "darwin"):
            calls: list[str] = []
            fake_top = SimpleNamespace(
                focus_displayof=lambda: None,
                focus_set=lambda: calls.append("top_focus"),
            )
            fake_parent = SimpleNamespace(winfo_toplevel=lambda: fake_top)
            fake_menu = SimpleNamespace(
                tk_popup=lambda x, y: calls.append(f"popup:{x},{y}"),
                winfo_exists=lambda: True,
                grab_release=lambda: calls.append("grab_release"),
            )
            with monkeypatch.context() as mp:
                mp.setattr(theme_mod.sys, "platform", plat)
                theme_mod.popup_context_menu(fake_menu, fake_parent, 100, 200)  # type: ignore[arg-type]
            if plat == "win32":
                assert calls == ["top_focus", "popup:100,200", "grab_release"]
            else:
                assert calls == ["popup:100,200", "grab_release"]
            assert theme_mod._ACTIVE_CONTEXT_MENU is None
    finally:
        win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_settings_local_subfolders_toggle_rescans_open_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Toggling 'Include subfolders (for local folders)' in Settings immediately rescans an open local folder."""
    import time
    from just_photo_copier.models import MediaSource, SourceType

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    root = tmp_path / "LocalParent"
    sub = root / "ChildFolder"
    sub.mkdir(parents=True)
    Image.new("RGB", (80, 60), color=(40, 120, 200)).save(root / "PARENT_01.JPG")
    Image.new("RGB", (80, 60), color=(200, 120, 40)).save(sub / "CHILD_01.JPG")

    cfg = AppConfig(
        photo_dest_dir=str(tmp_path / "dest"),
        language="ru",
        check_updates_on_startup=False,
    )
    assert cfg.include_local_subfolders is False
    cfg.save()
    set_locale("ru")
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession(exiftool_bin="")
    thumbs = ThumbnailService(exiftool)

    def _wait_scan(win: MainWindow, expected_count: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            win.update()
            if not win._is_busy and len(win._all_items) == expected_count:
                return
            time.sleep(0.02)
        raise AssertionError(
            f"Timed out waiting for {expected_count} items (busy={win._is_busy}, count={len(win._all_items)})"
        )

    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        win.withdraw()
        win.update()

        src = MediaSource(
            id=f"folder:{root}",
            name=root.name,
            subtitle=str(root),
            source_type=SourceType.FOLDER,
            path=root,
        )
        # Default (include_local_subfolders=False) shows only root file
        win._start_scan(src)
        _wait_scan(win, 1)
        assert [i.filename for i in win._all_items] == ["PARENT_01.JPG"]

        win._on_settings_clicked(initial_page="rules")
        dlg = win._settings_dlg
        assert dlg is not None
        win.update()
        assert dlg._local_subfolders_var.get() is False

        # Enable local subfolders -> rescan includes subfolder file
        dlg._local_subfolders_var.set(True)
        dlg._on_local_subfolders_toggled()
        _wait_scan(win, 2)
        assert sorted(i.filename for i in win._all_items) == ["CHILD_01.JPG", "PARENT_01.JPG"]
        assert AppConfig.load().include_local_subfolders is True

        # Disable local subfolders -> rescan shows only root file again
        dlg._local_subfolders_var.set(False)
        dlg._on_local_subfolders_toggled()
        _wait_scan(win, 1)
        assert [i.filename for i in win._all_items] == ["PARENT_01.JPG"]
        assert AppConfig.load().include_local_subfolders is False

        dlg._close()
    finally:
        win._on_close()
        exiftool.close()
        history.close()


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_clicking_unmounted_gvfs_phone_mounts_and_scans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clicking an unmounted MTP/PTP phone mounts it via mount_gvfs_uri and scans its DCIM contents."""
    import time
    from just_photo_copier.models import MediaSource, SourceType

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    gvfs_mount = tmp_path / "gvfs" / "mtp:host=SAMSUNG_SAMSUNG_Android_R5CX825PV0N"
    cam_dir = gvfs_mount / "Internal storage" / "DCIM" / "Camera"
    cam_dir.mkdir(parents=True)
    Image.new("RGB", (80, 60), color=(40, 160, 90)).save(cam_dir / "20261227_190000.jpg")

    mounted_uris: list[str] = []

    def fake_mount_gvfs(uri: str) -> Path:
        mounted_uris.append(uri)
        return gvfs_mount

    monkeypatch.setattr(window_mod, "mount_gvfs_uri", fake_mount_gvfs)

    cfg = AppConfig(
        photo_dest_dir=str(tmp_path / "dest"),
        language="ru",
        check_updates_on_startup=False,
    )
    cfg.save()
    set_locale("ru")
    history = HistoryDB(tmp_path / "history.db")
    exiftool = ExifToolSession(exiftool_bin="")
    thumbs = ThumbnailService(exiftool)

    win = MainWindow(config=cfg, history=history, exiftool=exiftool, thumbs=thumbs)
    try:
        win.withdraw()
        win.update()

        phone = MediaSource(
            id="gvfs-unmounted:mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/",
            name="SAMSUNG Android",
            subtitle="Не подключено (MTP) — нажмите для подключения",
            source_type=SourceType.GVFS,
            uri="mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/",
            gphoto_port="usb:003,009",
            is_mounted=False,
            has_dcim=True,
        )
        win._on_device_clicked(phone)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            win.update()
            if not win._is_busy and len(win._all_items) == 1:
                break
            time.sleep(0.02)

        assert mounted_uris == ["mtp://SAMSUNG_SAMSUNG_Android_R5CX825PV0N/"]
        assert [i.filename for i in win._all_items] == ["20261227_190000.jpg"]
        assert win._active_source is not None
        assert win._active_source.source_type == SourceType.GVFS
        assert win._active_source.is_mounted is True
        assert win._active_source.path == gvfs_mount

        # Empty GVFS mount (phone locked / USB not in 'File transfer' mode) shows reminder & empty-state hint
        locked_mount = tmp_path / "gvfs" / "mtp:host=SAMSUNG_LOCKED"
        locked_mount.mkdir(parents=True)
        info_calls: list[tuple[str, str]] = []
        monkeypatch.setattr(
            window_mod.messagebox,
            "showinfo",
            lambda title, body, **_kw: info_calls.append((title, body)),
        )
        locked_phone = MediaSource(
            id=f"gvfs:{locked_mount}",
            name="SAMSUNG Android",
            subtitle="Камера (MTP/PTP)",
            source_type=SourceType.GVFS,
            path=locked_mount,
            is_mounted=True,
            has_dcim=True,
        )
        win._start_scan(locked_phone)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            win.update()
            if not win._is_busy and info_calls:
                break
            time.sleep(0.02)
        assert len(info_calls) == 1
        assert info_calls[0][0] == "Требуется доступ по USB"
        assert "Передача файлов" in info_calls[0][1]
        assert win._empty_title_var.get() == "Нет доступа к памяти устройства"

        # Unlocked phone with accessible storage folder that simply has 0 photos does NOT trigger USB reminder
        unlocked_empty = tmp_path / "gvfs" / "mtp:host=SAMSUNG_EMPTY_STORAGE"
        (unlocked_empty / "Internal storage" / "DCIM").mkdir(parents=True)
        unlocked_phone = MediaSource(
            id=f"gvfs:{unlocked_empty}",
            name="SAMSUNG Android",
            subtitle="Камера (MTP/PTP)",
            source_type=SourceType.GVFS,
            path=unlocked_empty,
            is_mounted=True,
            has_dcim=True,
        )
        win._start_scan(unlocked_phone)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            win.update()
            if not win._is_busy and win._active_source is unlocked_phone:
                break
            time.sleep(0.02)
        win.update()
        assert len(info_calls) == 1  # no additional USB reminder
        assert win._empty_title_var.get() == "Медиафайлы не найдены"
    finally:
        win._on_close()
        exiftool.close()
        history.close()
