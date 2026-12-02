"""Destination folder and filename template engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import AppConfig
from .metadata import extract_orig_number, shorten_camera_name
from .models import MediaItem, MediaType


@dataclass(frozen=True)
class TagSpec:
    """Metadata describing an EXIF/template token for user hints and insertion."""

    token: str
    label: str
    example: str
    category: str


TAG_SPECS: tuple[TagSpec, ...] = (
    # Дата и время
    TagSpec("{YYYY}", "Год (4 цифры)", "2026", "Дата и время (EXIF)"),
    TagSpec("{YY}", "Год (2 цифры)", "26", "Дата и время (EXIF)"),
    TagSpec("{MM}", "Месяц", "07", "Дата и время (EXIF)"),
    TagSpec("{DD}", "День", "15", "Дата и время (EXIF)"),
    TagSpec("{HH}", "Час (00-23)", "18", "Дата и время (EXIF)"),
    TagSpec("{mm}", "Минуты", "42", "Дата и время (EXIF)"),
    TagSpec("{ss}", "Секунды", "09", "Дата и время (EXIF)"),
    # Камера и объектив
    TagSpec("{camera}", "Марка и модель камеры", "Sony A7 IV", "Камера и объектив (EXIF)"),
    TagSpec("{cam}", "Короткое имя камеры", "A7IV", "Камера и объектив (EXIF)"),
    TagSpec("{make}", "Производитель (Make)", "Sony", "Камера и объектив (EXIF)"),
    TagSpec("{model}", "Модель камеры (Model)", "A7 IV", "Камера и объектив (EXIF)"),
    TagSpec("{lens}", "Объектив (LensModel)", "FE 24-70mm F2.8 GM", "Камера и объектив (EXIF)"),
    # Параметры съёмки
    TagSpec("{iso}", "Чувствительность ISO", "ISO400", "Параметры съёмки (EXIF)"),
    TagSpec("{aperture}", "Диафрагма (FNumber)", "f2.8", "Параметры съёмки (EXIF)"),
    TagSpec("{shutter}", "Выдержка (ExposureTime)", "1-250", "Параметры съёмки (EXIF)"),
    TagSpec("{focal}", "Фокусное расстояние", "50mm", "Параметры съёмки (EXIF)"),
    # Файл и счётчик
    TagSpec("{orig}", "Исходное имя файла", "IMG_4821", "Файл и счётчик"),
    TagSpec("{num}", "Оригинальный номер снимка (вкл. позицию в серии)", "4821", "Файл и счётчик"),
    TagSpec("{shutter_count}", "Счётчик затвора из EXIF", "15420", "Файл и счётчик"),
    TagSpec("{seq}", "Порядковый номер в импорте", "0001", "Файл и счётчик"),
    TagSpec("{type}", "Тип (Photo / RAW / Video)", "RAW", "Файл и счётчик"),
    TagSpec("{ext}", "Расширение (строчные)", "cr3", "Файл и счётчик"),
    TagSpec("{EXT}", "Расширение (ЗАГЛАВНЫЕ)", "CR3", "Файл и счётчик"),
    # Пользовательская метка
    TagSpec("{label}", "Пользовательская метка (запрос при импорте)", "Отпуск", "Пользовательская метка"),
)

VALID_TOKENS: frozenset[str] = frozenset(spec.token.strip("{}") for spec in TAG_SPECS) | {"camera_short"}

SUBFOLDER_PRESETS: list[tuple[str, str]] = [
    ("Год / ГГГГ-ММ-ДД", "{YYYY}/{YYYY}-{MM}-{DD}"),
    ("Год / ГГГГ-ММ-ДД_Метка", "{YYYY}/{YYYY}-{MM}-{DD}_{label}"),
    ("Год / ГГГГ-ММ-ДД - Метка", "{YYYY}/{YYYY}-{MM}-{DD} - {label}"),
    ("Год / ГГГГ-ММ-ДД / Метка", "{YYYY}/{YYYY}-{MM}-{DD}/{label}"),
    ("Год / Месяц / День", "{YYYY}/{MM}/{DD}"),
    ("Год / ГГГГ-ММ", "{YYYY}/{YYYY}-{MM}"),
    ("Дата (ГГГГ-ММ-ДД)", "{YYYY}-{MM}-{DD}"),
    ("Камера / ГГГГ-ММ-ДД", "{cam}/{YYYY}-{MM}-{DD}"),
    ("Без подпапок", ""),
]

FILENAME_PRESETS: list[tuple[str, str]] = [
    ("Оригинальное имя", "{orig}"),
    ("Дата_Время_Оригинал", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{orig}"),
    ("Дата_Время_НомерСнимка", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{num}"),
    ("ГГГГ-ММ-ДД_ЧЧ-ММ-СС_Оригинал", "{YYYY}-{MM}-{DD}_{HH}-{mm}-{ss}_{orig}"),
    ("Дата_Время_СчётчикИмпорта", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{seq}"),
    ("КороткаяКамера_Дата_НомерСнимка", "{cam}_{YYYY}{MM}{DD}_{num}"),
    ("Камера_Дата_НомерСнимка", "{camera}_{YYYY}{MM}{DD}_{num}"),
]

TOKEN_HELP = " ".join(spec.token for spec in TAG_SPECS)

_TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_LABEL_TOKEN_RE = re.compile(r"\{label\}")
_EMPTY_LABEL_WITH_PREV_SEP_RE = re.compile(r"(?:\s*[-–—_,;:]\s*|[/\\\s.]+)\{label\}")
_EMPTY_LABEL_LEADING_RE = re.compile(r"^\{label\}(?:\s*[-–—_,;:]\s*|[/\\\s.]+)?")


def template_uses_label(*templates: str) -> bool:
    """Return True if any template contains the {label} placeholder."""
    return any(_LABEL_TOKEN_RE.search(t) for t in templates if t)


def strip_empty_label(template: str) -> str:
    """Remove {label} and the preceding separator (after the previous field) when label is empty."""
    cleaned = _EMPTY_LABEL_WITH_PREV_SEP_RE.sub("", template)
    cleaned = _EMPTY_LABEL_LEADING_RE.sub("", cleaned)
    return cleaned.replace("{label}", "")


def sanitize_component(value: str, fallback: str = "file") -> str:
    """Sanitize a single path component (folder segment or filename stem)."""
    cleaned = _INVALID_CHARS_RE.sub("_", value).strip().strip(".")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    return cleaned


def _build_tokens(item: MediaItem, seq: int = 1, custom_label: str | None = None) -> dict[str, str]:
    dt = item.taken_at
    camera = sanitize_component(item.camera_model, fallback="UnknownCamera") if item.camera_model else "UnknownCamera"
    make = sanitize_component(item.camera_make, fallback="UnknownMake") if item.camera_make else "UnknownMake"
    model = sanitize_component(item.camera_model_short, fallback="UnknownModel") if item.camera_model_short else camera
    short_raw = item.camera_short or shorten_camera_name(item.camera_make, item.camera_model_short or item.camera_model)
    cam = sanitize_component(short_raw, fallback="Cam") if short_raw else "Cam"
    lens = sanitize_component(item.lens_model, fallback="UnknownLens") if item.lens_model else "UnknownLens"
    iso = sanitize_component(item.iso, fallback="ISO") if item.iso else "ISO"
    aperture = sanitize_component(item.aperture, fallback="f0") if item.aperture else "f0"
    shutter = sanitize_component(item.shutter, fallback="0s") if item.shutter else "0s"
    focal = sanitize_component(item.focal_length, fallback="0mm") if item.focal_length else "0mm"
    orig_num_raw = item.orig_number or extract_orig_number(item.stem)
    orig_num = sanitize_component(orig_num_raw, fallback="0000") if orig_num_raw else "0000"
    shutter_cnt = sanitize_component(item.shutter_count, fallback="0") if item.shutter_count else "0"
    type_name = {
        MediaType.PHOTO: "Photo",
        MediaType.RAW: "RAW",
        MediaType.VIDEO: "Video",
    }[item.media_type]
    ext_no_dot = item.ext.lstrip(".")
    tokens = {
        "YYYY": f"{dt.year:04d}",
        "YY": f"{dt.year % 100:02d}",
        "MM": f"{dt.month:02d}",
        "DD": f"{dt.day:02d}",
        "HH": f"{dt.hour:02d}",
        "mm": f"{dt.minute:02d}",
        "ss": f"{dt.second:02d}",
        "orig": sanitize_component(item.stem, fallback="media"),
        "num": orig_num,
        "shutter_count": shutter_cnt,
        "ext": ext_no_dot.lower(),
        "EXT": ext_no_dot.upper(),
        "camera": camera,
        "cam": cam,
        "camera_short": cam,
        "make": make,
        "model": model,
        "lens": lens,
        "iso": iso,
        "aperture": aperture,
        "shutter": shutter,
        "focal": focal,
        "type": type_name,
        "seq": f"{seq:04d}",
    }
    if custom_label is not None and custom_label.strip():
        tokens["label"] = sanitize_component(custom_label.strip(), fallback="label")
    return tokens


def find_unknown_tokens(*templates: str) -> list[str]:
    """Return list of unknown {token} placeholders found across templates."""
    unknown: list[str] = []
    seen: set[str] = set()
    for tpl in templates:
        for match in _TOKEN_RE.finditer(tpl):
            key = match.group(1)
            if key not in VALID_TOKENS and key not in seen:
                seen.add(key)
                unknown.append(f"{{{key}}}")
    return unknown


def render_template(template: str, tokens: dict[str, str]) -> str:
    """Safely expand {token} placeholders without raising on unknown tokens."""
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return tokens.get(key, match.group(0))

    return _TOKEN_RE.sub(_replace, template)


def build_relative_subfolder(
    template: str,
    item: MediaItem,
    seq: int = 1,
    custom_label: str | None = None,
) -> Path:
    """Render a relative subfolder path safely (preventing path traversal)."""
    effective_tpl = template.strip()
    if custom_label is not None and not custom_label.strip():
        effective_tpl = strip_empty_label(effective_tpl).strip()
    if not effective_tpl:
        return Path()
    tokens = _build_tokens(item, seq=seq, custom_label=custom_label)
    rendered = render_template(effective_tpl, tokens)
    parts: list[str] = []
    for raw_part in rendered.replace("\\", "/").split("/"):
        part = raw_part.strip()
        if not part or part in {".", ".."}:
            continue
        parts.append(sanitize_component(part, fallback="misc"))
    return Path(*parts) if parts else Path()


def build_stem(
    template: str,
    item: MediaItem,
    seq: int = 1,
    custom_label: str | None = None,
) -> str:
    """Render destination filename stem (without extension)."""
    effective_tpl = template.strip() or "{orig}"
    if custom_label is not None and not custom_label.strip():
        effective_tpl = strip_empty_label(effective_tpl).strip() or "{orig}"
    tokens = _build_tokens(item, seq=seq, custom_label=custom_label)
    rendered = render_template(effective_tpl, tokens)
    # Remove any accidental directory separators inside filename
    rendered = rendered.replace("/", "_").replace("\\", "_")
    return sanitize_component(rendered, fallback=sanitize_component(item.stem, "media"))


def preview_destination(
    item: MediaItem,
    config: AppConfig,
    seq: int = 1,
    custom_label: str | None = None,
) -> Path:
    """Compute the ideal destination path (before collision suffixes) for display/import."""
    is_video = item.media_type == MediaType.VIDEO
    base_dir = Path(config.effective_video_dest_dir() if is_video else config.photo_dest_dir).expanduser()
    sub_tpl = config.video_subfolder_template if is_video else config.photo_subfolder_template
    name_tpl = config.video_filename_template if is_video else config.photo_filename_template

    subfolder = build_relative_subfolder(sub_tpl, item, seq=seq, custom_label=custom_label)
    stem = build_stem(name_tpl, item, seq=seq, custom_label=custom_label)
    ext = item.ext if item.ext.startswith(".") else f".{item.ext}"
    return base_dir / subfolder / f"{stem}{ext}"


def resolve_collision_paths(
    base_dir: Path,
    stem: str,
    extensions: list[str],
    policy: str = "rename",
    reserved: set[Path] | None = None,
) -> list[Path] | None:
    """Resolve final destination paths for 1 file or a RAW+JPEG pair atomically.

    Returns None when policy == 'skip' and any target already exists (or is reserved).
    """
    taken = reserved if reserved is not None else set()
    norm_exts = [e if e.startswith(".") else f".{e}" for e in extensions]

    def _candidates(suffix: str) -> list[Path]:
        return [base_dir / f"{stem}{suffix}{ext}" for ext in norm_exts]

    initial = _candidates("")
    exists_any = any(p.exists() or p in taken for p in initial)

    if not exists_any or policy == "overwrite":
        return initial

    if policy == "skip":
        return None

    counter = 1
    while True:
        cand = _candidates(f"_{counter}")
        if not any(p.exists() or p in taken for p in cand):
            return cand
        counter += 1


def format_example(subfolder_tpl: str, filename_tpl: str, media_type: MediaType = MediaType.PHOTO) -> str:
    """Generate a human-readable example relative path for the settings UI."""
    sample = MediaItem(
        uid="sample",
        filename="IMG_4821.CR3" if media_type != MediaType.VIDEO else "CLIP_0012.MP4",
        stem="IMG_4821" if media_type != MediaType.VIDEO else "CLIP_0012",
        ext=".CR3" if media_type != MediaType.VIDEO else ".MP4",
        media_type=media_type,
        size=24_000_000,
        mtime=0.0,
        taken_at=datetime(2026, 7, 15, 18, 42, 9),
        camera_model="Sony A7 IV",
        camera_make="Sony",
        camera_model_short="A7 IV",
        camera_short="A7IV",
        lens_model="FE 24-70mm F2.8 GM",
        iso="ISO400",
        aperture="f2.8",
        shutter="1-250",
        focal_length="50mm",
        orig_number="4821",
        shutter_count="15420",
    )
    sub = build_relative_subfolder(subfolder_tpl, sample, seq=1, custom_label="Отпуск")
    stem = build_stem(filename_tpl, sample, seq=1, custom_label="Отпуск")
    rel = sub / f"{stem}{sample.ext}"
    return str(rel)
