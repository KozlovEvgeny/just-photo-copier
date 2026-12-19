"""Destination folder and filename template engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import AppConfig
from .i18n import get_locale, tr, tr_for
from .metadata import extract_orig_number, shorten_camera_name
from .models import MediaItem, MediaType


@dataclass(frozen=True)
class TagSpec:
    """Metadata describing an EXIF/template token for user hints and insertion."""

    token: str
    label: str
    example: str
    category: str


_TAG_SPEC_DEFS: tuple[tuple[str, str, str, str], ...] = (
    # Date & time
    ("{YYYY}", "tag.YYYY", "2026", "tag.cat.datetime"),
    ("{YY}", "tag.YY", "26", "tag.cat.datetime"),
    ("{MM}", "tag.MM", "07", "tag.cat.datetime"),
    ("{DD}", "tag.DD", "15", "tag.cat.datetime"),
    ("{HH}", "tag.HH", "18", "tag.cat.datetime"),
    ("{mm}", "tag.mm", "42", "tag.cat.datetime"),
    ("{ss}", "tag.ss", "09", "tag.cat.datetime"),
    # Camera & lens
    ("{camera}", "tag.camera", "Sony A7 IV", "tag.cat.camera"),
    ("{cam}", "tag.cam", "A7IV", "tag.cat.camera"),
    ("{make}", "tag.make", "Sony", "tag.cat.camera"),
    ("{model}", "tag.model", "A7 IV", "tag.cat.camera"),
    ("{lens}", "tag.lens", "FE 24-70mm F2.8 GM", "tag.cat.camera"),
    # Shooting settings
    ("{iso}", "tag.iso", "ISO400", "tag.cat.shooting"),
    ("{aperture}", "tag.aperture", "f2.8", "tag.cat.shooting"),
    ("{shutter}", "tag.shutter", "1-250", "tag.cat.shooting"),
    ("{focal}", "tag.focal", "50mm", "tag.cat.shooting"),
    # File & counter
    ("{orig}", "tag.orig", "IMG_4821", "tag.cat.file"),
    ("{num}", "tag.num", "4821", "tag.cat.file"),
    ("{shutter_count}", "tag.shutter_count", "15420", "tag.cat.file"),
    ("{seq}", "tag.seq", "0001", "tag.cat.file"),
    ("{type}", "tag.type", "RAW", "tag.cat.file"),
    ("{ext}", "tag.ext", "cr3", "tag.cat.file"),
    ("{EXT}", "tag.EXT", "CR3", "tag.cat.file"),
    # Custom label
    ("{label}", "tag.label", "__SAMPLE_LABEL__", "tag.cat.label"),
)

_SUBFOLDER_PRESET_DEFS: tuple[tuple[str, str], ...] = (
    ("preset.sub.year_ymd", "{YYYY}/{YYYY}-{MM}-{DD}"),
    ("preset.sub.year_ymd_label_underscore", "{YYYY}/{YYYY}-{MM}-{DD}_{label}"),
    ("preset.sub.year_ymd_label_dash", "{YYYY}/{YYYY}-{MM}-{DD} - {label}"),
    ("preset.sub.year_ymd_label_slash", "{YYYY}/{YYYY}-{MM}-{DD}/{label}"),
    ("preset.sub.year_m_d", "{YYYY}/{MM}/{DD}"),
    ("preset.sub.year_ym", "{YYYY}/{YYYY}-{MM}"),
    ("preset.sub.ymd", "{YYYY}-{MM}-{DD}"),
    ("preset.sub.camera_ymd", "{cam}/{YYYY}-{MM}-{DD}"),
    ("preset.sub.none", ""),
)

_FILENAME_PRESET_DEFS: tuple[tuple[str, str], ...] = (
    ("preset.file.orig", "{orig}"),
    ("preset.file.dt_orig", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{orig}"),
    ("preset.file.dt_num", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{num}"),
    ("preset.file.dt_dash_orig", "{YYYY}-{MM}-{DD}_{HH}-{mm}-{ss}_{orig}"),
    ("preset.file.dt_seq", "{YYYY}{MM}{DD}_{HH}{mm}{ss}_{seq}"),
    ("preset.file.cam_date_num", "{cam}_{YYYY}{MM}{DD}_{num}"),
    ("preset.file.camera_date_num", "{camera}_{YYYY}{MM}{DD}_{num}"),
)


def get_tag_specs(lang: str | None = None) -> tuple[TagSpec, ...]:
    """Return EXIF/template tag specifications localized for ``lang`` (or active locale)."""
    target = lang or get_locale()
    sample_label = tr_for(target, "sample.label")
    return tuple(
        TagSpec(
            token=token,
            label=tr_for(target, label_key),
            example=sample_label if example == "__SAMPLE_LABEL__" else example,
            category=tr_for(target, cat_key),
        )
        for token, label_key, example, cat_key in _TAG_SPEC_DEFS
    )


def get_subfolder_presets(lang: str | None = None) -> list[tuple[str, str]]:
    """Return subfolder template presets with localized labels."""
    target = lang or get_locale()
    return [(tr_for(target, key), tpl) for key, tpl in _SUBFOLDER_PRESET_DEFS]


def get_filename_presets(lang: str | None = None) -> list[tuple[str, str]]:
    """Return filename template presets with localized labels."""
    target = lang or get_locale()
    return [(tr_for(target, key), tpl) for key, tpl in _FILENAME_PRESET_DEFS]


TAG_SPECS: tuple[TagSpec, ...] = get_tag_specs("en")

VALID_TOKENS: frozenset[str] = frozenset(spec.token.strip("{}") for spec in TAG_SPECS) | {"camera_short"}

SUBFOLDER_PRESETS: list[tuple[str, str]] = get_subfolder_presets("en")

FILENAME_PRESETS: list[tuple[str, str]] = get_filename_presets("en")

TOKEN_HELP = " ".join(spec.token for spec in TAG_SPECS)

_TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WIN_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})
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
    """Sanitize a single path component (folder segment or filename stem) across POSIX & Windows."""
    cleaned = _INVALID_CHARS_RE.sub("_", value).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    head, sep, tail = cleaned.partition(".")
    if head.upper() in _WIN_RESERVED_NAMES:
        cleaned = f"{head}_{sep}{tail}"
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
    sample_label = tr("sample.label")
    sub = build_relative_subfolder(subfolder_tpl, sample, seq=1, custom_label=sample_label)
    stem = build_stem(filename_tpl, sample, seq=1, custom_label=sample_label)
    rel = sub / f"{stem}{sample.ext}"
    return str(rel)
