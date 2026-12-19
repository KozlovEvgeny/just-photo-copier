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
from just_photo_copier.ui.settings_dialog import SettingsDialog
from just_photo_copier.ui.window import LabelPromptDialog, MainWindow, _resolve_initial_folder_arg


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
            dlg._camera_only_var.set(False)
            dlg._on_camera_only_toggled()
            dlg._ignore_sys_var.set(False)
            dlg._on_ignore_sys_toggled()
            assert cfg.scan_camera_folders_only is False
            assert cfg.ignore_system_and_hidden_dirs is False

            # About tab content
            assert dlg._about_author_lbl.cget("text") == "Evgeny Kozlov"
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

            # Toggle re-import duplicates checkbox in main toolbar
            assert win._reimport_var.get() is False
            win._reimport_var.set(True)
            win._on_reimport_toggled()
            assert cfg.skip_duplicates is False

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

            # Toggle light/dark window theme dynamically
            assert cfg.theme == "light"
            win._on_toggle_theme()
            assert cfg.theme == "dark"
            assert win._theme_btn.cget("text") == "Light theme"
            win._on_toggle_theme()
            assert cfg.theme == "light"
            assert win._theme_btn.cget("text") == "Dark theme"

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

            # Ctrl+A selects all visible items
            win._on_select_all_pressed(SimpleNamespace(widget=win))
            assert len(_selected_names()) == 5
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
