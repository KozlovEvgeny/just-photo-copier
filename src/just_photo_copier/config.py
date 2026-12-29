"""Persistent JSON configuration for Just Photo Copier."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, normalize_locale

_USER_DIR_RE = re.compile(r'^(XDG_\w+_DIR)="(.*)"$')


def _read_windows_shell_folder(value_name: str) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            raw, _ = winreg.QueryValueEx(key, value_name)
            if raw:
                return os.path.expandvars(str(raw))
    except OSError:
        pass
    return None


def _read_xdg_user_dir(key: str, fallback: Path) -> str:
    env_val = os.environ.get(key)
    if env_val:
        return os.path.expandvars(env_val)

    if sys.platform == "win32":
        win_key = {"XDG_PICTURES_DIR": "My Pictures", "XDG_VIDEOS_DIR": "My Video"}.get(key)
        if win_key:
            win_path = _read_windows_shell_folder(win_key)
            if win_path:
                return win_path
        return str(fallback)

    if sys.platform == "darwin":
        if key == "XDG_VIDEOS_DIR":
            movies = Path.home() / "Movies"
            if movies.is_dir() or not fallback.exists():
                return str(movies)
        return str(fallback)

    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    cfg_dir = Path(xdg_cfg) if xdg_cfg else Path.home() / ".config"
    user_dirs = cfg_dir / "user-dirs.dirs"
    if user_dirs.is_file():
        try:
            for line in user_dirs.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _USER_DIR_RE.match(line.strip())
                if m and m.group(1) == key:
                    raw = m.group(2).replace("$HOME", str(Path.home()))
                    return os.path.expandvars(raw)
        except OSError:
            pass
    return str(fallback)


def _default_pictures_dir() -> str:
    return _read_xdg_user_dir("XDG_PICTURES_DIR", Path.home() / "Pictures")


def _default_videos_dir() -> str:
    return _read_xdg_user_dir("XDG_VIDEOS_DIR", Path.home() / "Videos")


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "just-photo-copier" / "config.json"
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "just-photo-copier" / "config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "just-photo-copier" / "config.json"
    return (Path.home() / ".config") / "just-photo-copier" / "config.json"


def default_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "just-photo-copier"
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "just-photo-copier"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "just-photo-copier"
    return (Path.home() / ".local" / "share") / "just-photo-copier"


def default_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "just-photo-copier"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "just-photo-copier" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "just-photo-copier"
    return (Path.home() / ".cache") / "just-photo-copier"


@dataclass
class AppConfig:
    photo_dest_dir: str = field(default_factory=_default_pictures_dir)
    video_dest_dir: str = field(default_factory=_default_videos_dir)
    separate_video_dir: bool = False
    photo_subfolder_template: str = "{YYYY}/{YYYY}-{MM}-{DD}"
    video_subfolder_template: str = "{YYYY}/{YYYY}-{MM}-{DD}"
    photo_filename_template: str = "{orig}"
    video_filename_template: str = "{orig}"
    pair_raw_jpeg: bool = True
    skip_duplicates: bool = True
    verify_integrity: bool = True
    scan_camera_folders_only: bool = True
    ignore_system_and_hidden_dirs: bool = True
    include_local_subfolders: bool = False
    collision_policy: str = "rename"  # "rename" | "skip" | "overwrite"
    theme: str = "light"  # "light" | "dark"
    language: str = DEFAULT_LOCALE  # "en" | "fr" | "de" | "it" | "es" | "ru"
    check_updates_on_startup: bool = True
    last_custom_label: str = ""
    custom_label_history: list[str] = field(default_factory=list)
    custom_subfolder_presets: list[dict[str, str]] = field(default_factory=list)
    custom_filename_presets: list[dict[str, str]] = field(default_factory=list)
    recent_folders: list[str] = field(default_factory=list)
    window_width: int = 1180
    window_height: int = 760
    window_x: int | None = None
    window_y: int | None = None
    window_maximized: bool = False
    sidebar_width: int = 275
    settings_width: int = 820
    settings_height: int = 710
    settings_x: int | None = None
    settings_y: int | None = None
    help_width: int = 880
    help_height: int = 640
    help_x: int | None = None
    help_y: int | None = None
    dir_picker_width: int = 720
    dir_picker_height: int = 480
    dir_picker_x: int | None = None
    dir_picker_y: int | None = None

    @classmethod
    def _from_raw_dict(cls, raw: object) -> AppConfig:
        if not isinstance(raw, dict):
            raise ValueError("Settings root JSON value must be an object")
        defaults = asdict(cls())
        filtered = {k: v for k, v in raw.items() if k in defaults}
        merged = {**defaults, **filtered}

        for str_key in (
            "photo_dest_dir",
            "video_dest_dir",
            "photo_subfolder_template",
            "video_subfolder_template",
            "photo_filename_template",
            "video_filename_template",
            "last_custom_label",
        ):
            val = merged.get(str_key)
            merged[str_key] = defaults[str_key] if val is None else str(val)

        for bool_key in (
            "separate_video_dir",
            "pair_raw_jpeg",
            "skip_duplicates",
            "verify_integrity",
            "check_updates_on_startup",
            "scan_camera_folders_only",
            "ignore_system_and_hidden_dirs",
            "include_local_subfolders",
            "window_maximized",
        ):
            merged[bool_key] = bool(merged.get(bool_key, defaults[bool_key]))

        for int_key, min_val in (
            ("window_width", 320),
            ("window_height", 240),
            ("sidebar_width", 180),
            ("settings_width", 640),
            ("settings_height", 520),
            ("help_width", 680),
            ("help_height", 460),
            ("dir_picker_width", 360),
            ("dir_picker_height", 240),
        ):
            try:
                parsed = int(merged.get(int_key, defaults[int_key]))
            except (TypeError, ValueError):
                parsed = int(defaults[int_key])
            merged[int_key] = max(min_val, parsed)

        for pos_key in (
            "window_x",
            "window_y",
            "settings_x",
            "settings_y",
            "help_x",
            "help_y",
            "dir_picker_x",
            "dir_picker_y",
        ):
            raw_pos = merged.get(pos_key)
            if raw_pos is None or isinstance(raw_pos, bool):
                merged[pos_key] = None
            else:
                try:
                    pos_val = int(raw_pos)
                    merged[pos_key] = pos_val if -10000 <= pos_val <= 20000 else None
                except (TypeError, ValueError):
                    merged[pos_key] = None

        if merged.get("collision_policy") not in {"rename", "skip", "overwrite"}:
            merged["collision_policy"] = "rename"
        if merged.get("theme") not in {"light", "light_gray", "light_orange", "dark", "gray", "dark_orange"}:
            merged["theme"] = "light"
        if str(merged.get("language", "")).strip().lower() not in SUPPORTED_LOCALES:
            merged["language"] = normalize_locale(str(merged.get("language", "")))

        raw_labels = merged.get("custom_label_history")
        if isinstance(raw_labels, list):
            seen_labels: set[str] = set()
            clean_labels: list[str] = []
            for item in raw_labels:
                text = str(item).strip()
                key = text.casefold()
                if text and key not in seen_labels:
                    seen_labels.add(key)
                    clean_labels.append(text)
            merged["custom_label_history"] = clean_labels
        else:
            merged["custom_label_history"] = []

        for preset_key in ("custom_subfolder_presets", "custom_filename_presets"):
            raw_presets = merged.get(preset_key)
            clean_presets: list[dict[str, str]] = []
            if isinstance(raw_presets, list):
                seen_names: set[str] = set()
                for entry in raw_presets:
                    if not isinstance(entry, dict):
                        continue
                    pname = str(entry.get("name", "")).strip()
                    ptpl = str(entry.get("template", ""))
                    pkey = pname.casefold()
                    if pname and pkey not in seen_names:
                        seen_names.add(pkey)
                        clean_presets.append({"name": pname, "template": ptpl})
            merged[preset_key] = clean_presets

        raw_recent = merged.get("recent_folders")
        if isinstance(raw_recent, list):
            seen_recent: set[str] = set()
            clean_recent: list[str] = []
            for item in raw_recent:
                text = str(item).strip()
                if text and text not in seen_recent:
                    seen_recent.add(text)
                    clean_recent.append(text)
            merged["recent_folders"] = clean_recent[:8]
        else:
            merged["recent_folders"] = []

        return cls(**merged)

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        target = path or default_config_path()
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return cls._from_raw_dict(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            return cls()

    def _write_json_atomic(self, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)

    def save(self, path: Path | None = None) -> None:
        self._write_json_atomic(path or default_config_path())

    def _apply_from(self, other: AppConfig) -> None:
        for f in fields(self):
            val = getattr(other, f.name)
            if isinstance(val, list):
                copied = [dict(x) if isinstance(x, dict) else x for x in val]
                setattr(self, f.name, copied)
            else:
                setattr(self, f.name, val)

    def export_settings(self, path: Path) -> None:
        """Export current application settings (excluding import history DB) to a JSON file."""
        self._write_json_atomic(path)

    def import_settings(self, path: Path, *, save_path: Path | None = None) -> None:
        """Load and apply settings from a JSON file, leaving import history DB untouched."""
        raw = json.loads(path.read_text(encoding="utf-8"))
        loaded = self._from_raw_dict(raw)
        self._apply_from(loaded)
        self.save(save_path)

    def reset_to_defaults(self, *, save_path: Path | None = None) -> None:
        """Restore all settings to defaults, leaving import history DB untouched."""
        self._apply_from(AppConfig())
        self.save(save_path)

    def add_recent_folder(self, folder: str, limit: int = 8) -> None:
        norm = str(Path(folder))
        items = [f for f in self.recent_folders if f != norm]
        items.insert(0, norm)
        self.recent_folders = items[:limit]

    def remove_recent_folder(self, folder: str) -> bool:
        norm = str(Path(folder))
        updated = [f for f in self.recent_folders if f != folder and str(Path(f)) != norm]
        if len(updated) == len(self.recent_folders):
            return False
        self.recent_folders = updated
        return True

    def clear_recent_folders(self) -> None:
        self.recent_folders = []

    def add_custom_label(self, label: str, limit: int = 30) -> None:
        cleaned = label.strip()
        if not cleaned:
            return
        key = cleaned.casefold()
        items = [item for item in self.custom_label_history if item.casefold() != key]
        items.insert(0, cleaned)
        self.custom_label_history = items[:limit]

    def clear_custom_labels(self) -> None:
        self.custom_label_history = []
        self.last_custom_label = ""

    def effective_video_dest_dir(self) -> str:
        if self.separate_video_dir and self.video_dest_dir.strip():
            return self.video_dest_dir
        return self.photo_dest_dir
