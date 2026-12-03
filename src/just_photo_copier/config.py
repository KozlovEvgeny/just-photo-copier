"""Persistent JSON configuration for Just Photo Copier."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, normalize_locale

_USER_DIR_RE = re.compile(r'^(XDG_\w+_DIR)="(.*)"$')


def _read_xdg_user_dir(key: str, fallback: Path) -> str:
    env_val = os.environ.get(key)
    if env_val:
        return os.path.expandvars(env_val)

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
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "just-photo-copier" / "config.json"


def default_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "just-photo-copier"


def default_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "just-photo-copier"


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
    scan_camera_folders_only: bool = True
    ignore_system_and_hidden_dirs: bool = True
    collision_policy: str = "rename"  # "rename" | "skip" | "overwrite"
    theme: str = "light"  # "light" | "dark"
    language: str = DEFAULT_LOCALE  # "en" | "fr" | "de" | "it" | "es" | "ru"
    last_custom_label: str = ""
    custom_label_history: list[str] = field(default_factory=list)
    recent_folders: list[str] = field(default_factory=list)
    window_width: int = 1180
    window_height: int = 760

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        target = path or default_config_path()
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        defaults = asdict(cls())
        filtered = {k: v for k, v in raw.items() if k in defaults}
        merged = {**defaults, **filtered}
        if merged.get("collision_policy") not in {"rename", "skip", "overwrite"}:
            merged["collision_policy"] = "rename"
        if merged.get("theme") not in {"light", "dark"}:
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
        return cls(**merged)

    def save(self, path: Path | None = None) -> None:
        target = path or default_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)

    def add_recent_folder(self, folder: str, limit: int = 8) -> None:
        norm = str(Path(folder))
        items = [f for f in self.recent_folders if f != norm]
        items.insert(0, norm)
        self.recent_folders = items[:limit]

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
