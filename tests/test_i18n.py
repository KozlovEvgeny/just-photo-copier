"""Tests for localization catalogs, default language config, and locale switching."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from just_photo_copier.config import AppConfig
from just_photo_copier.devices import format_bytes, format_eta
from just_photo_copier.history import HistoryDB
from just_photo_copier.i18n import (
    DEFAULT_LOCALE,
    LOCALE_DISPLAY_NAMES,
    SUPPORTED_LOCALES,
    _TRANSLATIONS,
    get_locale,
    normalize_locale,
    set_locale,
    tr,
    tr_for,
)
from just_photo_copier.templates import get_filename_presets, get_subfolder_presets, get_tag_specs


def test_all_locales_have_complete_translation_keys() -> None:
    assert set(SUPPORTED_LOCALES) == {"en", "fr", "de", "it", "es", "ru"}
    assert set(LOCALE_DISPLAY_NAMES) == set(SUPPORTED_LOCALES)

    base_keys = set(_TRANSLATIONS[DEFAULT_LOCALE])
    assert base_keys
    for lang in SUPPORTED_LOCALES:
        lang_keys = set(_TRANSLATIONS[lang])
        missing = base_keys - lang_keys
        extra = lang_keys - base_keys
        assert not missing, f"Locale {lang!r} is missing keys: {sorted(missing)}"
        assert not extra, f"Locale {lang!r} has extra keys: {sorted(extra)}"
        for key, value in _TRANSLATIONS[lang].items():
            assert isinstance(value, str) and value.strip(), f"Empty value for {lang}.{key}"


def test_default_config_locale_is_english_and_persists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    fresh = AppConfig.load()
    assert fresh.language == "en"

    fresh.language = "de"
    fresh.save()

    reloaded = AppConfig.load()
    assert reloaded.language == "de"

    # Unsupported locale in JSON falls back to English
    cfg_path = tmp_path / "cfg" / "just-photo-copier" / "config.json"
    cfg_path.write_text('{"language": "xx-BAD"}', encoding="utf-8")
    fallback = AppConfig.load()
    assert fallback.language == "en"
    assert normalize_locale("fr_FR.UTF-8") == "fr"


def test_localized_presets_tags_and_formatters() -> None:
    prev = get_locale()
    try:
        for lang in SUPPORTED_LOCALES:
            set_locale(lang)
            assert get_locale() == lang
            assert tr("settings.tab.about") == tr_for(lang, "settings.tab.about")
            specs = get_tag_specs(lang)
            assert len(specs) == 24
            assert len(get_subfolder_presets(lang)) == 9
            assert len(get_filename_presets(lang)) == 7
            assert format_eta(None) == tr_for(lang, "eta.calculating")
            assert tr_for(lang, "unit.kb") in format_bytes(2048)
    finally:
        set_locale(prev)


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="No display server available",
)
def test_restart_prompt_uses_current_session_locale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tkinter as tk
    from just_photo_copier.ui import settings_dialog as settings_mod
    from just_photo_copier.ui.settings_dialog import SettingsDialog

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    prev = get_locale()
    root = tk.Tk()
    root.withdraw()
    history = HistoryDB(tmp_path / "hist.db")
    cfg = AppConfig(language="de")
    set_locale("de")

    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(
        settings_mod.messagebox,
        "showinfo",
        lambda title, msg, **_kw: shown.append((title, msg)),
    )

    try:
        dlg = SettingsDialog(
            parent=root,
            config=cfg,
            history=history,
            on_changed=lambda: None,
        )
        # Switch from active German session to Italian -> restart popup must be in German!
        it_idx = dlg._language_codes.index("it")
        dlg._language_combo.current(it_idx)
        dlg._on_language_changed(None)  # type: ignore[arg-type]

        assert cfg.language == "it"
        assert len(shown) == 1
        title, body = shown[0]
        assert title == tr_for("de", "settings.language.restart_title")
        assert body == tr_for("de", "settings.language.restart_body", language="Italiano")
        dlg._close()
    finally:
        root.destroy()
        history.close()
        set_locale(prev)


def test_help_sections_complete_for_all_locales() -> None:
    from just_photo_copier.help_content import _HELP_CONTENT, get_help_sections

    assert set(_HELP_CONTENT) == set(SUPPORTED_LOCALES)
    base_ids = [s.section_id for s in _HELP_CONTENT[DEFAULT_LOCALE]]
    assert len(base_ids) >= 6

    prev = get_locale()
    try:
        for lang in SUPPORTED_LOCALES:
            set_locale(lang)
            sections = get_help_sections()
            assert [s.section_id for s in sections] == base_ids
            for sec in sections:
                assert sec.title.strip()
                assert sec.body.strip()
            if lang != DEFAULT_LOCALE:
                assert sections[0].title != _HELP_CONTENT[DEFAULT_LOCALE][0].title
    finally:
        set_locale(prev)
