"""Check GitHub Releases for newer versions, collect changelogs, and install updates."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

from . import APP_REPO_URL, __version__
from .config import default_cache_dir

_VER_NUM_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)")

_PRESERVED_TOP_NAMES = frozenset({
    ".git",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".idea",
    ".vscode",
    ".DS_Store",
    "__pycache__",
})

_EXECUTABLE_NAMES = frozenset({
    "run.sh",
    "install.sh",
    "uninstall.sh",
    "just-photo-copier.desktop",
})

_DEFERRED_LAUNCH_CODE = (
    "import json, os, runpy, shutil, sys, time; "
    "cfg = json.loads(sys.argv[1]); "
    "moves = cfg['moves']; staging = cfg['staging']; argv = cfg['argv']; "
    "deadline = time.monotonic() + 8.0; "
    "pending = [(s, d) for s, d in moves]; "
    "while pending and time.monotonic() < deadline:\n"
    "    nxt = []\n"
    "    for src, dst in pending:\n"
    "        try:\n"
    "            os.makedirs(os.path.dirname(dst), exist_ok=True)\n"
    "            os.replace(src, dst)\n"
    "        except OSError:\n"
    "            nxt.append((src, dst))\n"
    "    pending = nxt\n"
    "    if pending: time.sleep(0.2)\n"
    "if staging: shutil.rmtree(staging, ignore_errors=True)\n"
    "sys.argv = argv\n"
    "runpy.run_module('just_photo_copier.main', run_name='__main__')\n"
)


class UpdatePreconditionError(RuntimeError):
    """Raised when self-update cannot proceed safely from the current installation."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


class UpdateCancelledError(RuntimeError):
    """Raised when the user cancels an active update download."""


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata and changelog for one GitHub release."""

    tag: str
    version: str
    name: str
    body: str
    html_url: str
    published_at: str
    zipball_url: str = ""


@dataclass(frozen=True)
class UpdateCheckResult:
    """Result returned by ``check_for_updates``."""

    current_version: str
    latest: ReleaseInfo | None
    newer_releases: list[ReleaseInfo]
    releases_url: str
    all_releases: list[ReleaseInfo] = field(default_factory=list)

    @property
    def has_update(self) -> bool:
        return bool(self.newer_releases)

    @property
    def history_releases(self) -> list[ReleaseInfo]:
        """Return releases up to and including ``current_version`` (newest first)."""
        return [
            r for r in self.all_releases if not is_newer_version(r.version, self.current_version)
        ]


@dataclass(frozen=True)
class AppliedUpdateResult:
    """Summary returned after applying an update archive to ``app_root``."""

    version: str
    app_root: Path
    pending_moves: list[tuple[Path, Path]]
    staging_dir: Path | None


def parse_version(raw: str) -> tuple[int, ...] | None:
    """Parse a release tag or version string (e.g. 'v0.7.1') into an integer tuple."""
    text = str(raw or "").strip()
    match = _VER_NUM_RE.match(text)
    if not match:
        return None
    parts = [int(p) for p in match.group(1).split(".")]
    return tuple(parts) if parts else None


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True if ``candidate`` is strictly newer than ``current``."""
    cand_t = parse_version(candidate)
    curr_t = parse_version(current)
    if cand_t is None or curr_t is None:
        return False
    width = max(len(cand_t), len(curr_t))
    cand_pad = cand_t + (0,) * (width - len(cand_t))
    curr_pad = curr_t + (0,) * (width - len(curr_t))
    return cand_pad > curr_pad


def _github_repo_slug(repo_url: str) -> str:
    parsed = urllib.parse.urlparse(repo_url.strip())
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return "KozlovEvgeny/just-photo-copier"


def candidate_release_zip_urls(release: ReleaseInfo, repo_url: str = APP_REPO_URL) -> list[str]:
    """Return candidate ZIP download URLs, preferring rate-limit-free tag archives."""
    urls: list[str] = []
    zipball = release.zipball_url.strip()
    if zipball.startswith(("http://127.0.0.1", "http://localhost")):
        urls.append(zipball)
    tag = release.tag.strip()
    if tag:
        slug = _github_repo_slug(repo_url)
        quoted_tag = urllib.parse.quote(tag, safe="")
        urls.append(f"https://github.com/{slug}/archive/refs/tags/{quoted_tag}.zip")
    if zipball and zipball not in urls:
        urls.append(zipball)
    return urls


def resolve_release_zip_url(release: ReleaseInfo, repo_url: str = APP_REPO_URL) -> str:
    """Return the primary GitHub ZIP archive URL for ``release``."""
    candidates = candidate_release_zip_urls(release, repo_url=repo_url)
    if candidates:
        return candidates[0]
    slug = _github_repo_slug(repo_url)
    return f"https://github.com/{slug}/archive/refs/heads/main.zip"


class _AtomHtmlToMarkdown(HTMLParser):
    """Convert GitHub releases.atom HTML content into concise Markdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._list_stack: list[tuple[str, int]] = []
        self._link_href: str | None = None
        self._link_buf: list[str] = []
        self._in_pre = False

    def _emit(self, text: str) -> None:
        if self._link_href is not None:
            self._link_buf.append(text)
        else:
            self._out.append(text)

    def _ends_with_newline(self) -> bool:
        joined = "".join(self._out[-4:])
        return not joined or joined.endswith("\n")

    def _ensure_newline(self) -> None:
        if not self._ends_with_newline():
            self._out.append("\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._ensure_newline()
            self._emit("### ")
        elif t == "ul":
            self._ensure_newline()
            self._list_stack.append(("ul", 0))
        elif t == "ol":
            self._ensure_newline()
            self._list_stack.append(("ol", 0))
        elif t == "li":
            self._ensure_newline()
            indent = "  " * max(0, len(self._list_stack) - 1)
            if self._list_stack and self._list_stack[-1][0] == "ol":
                kind, num = self._list_stack[-1]
                num += 1
                self._list_stack[-1] = (kind, num)
                self._emit(f"{indent}{num}. ")
            else:
                self._emit(f"{indent}- ")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t == "pre":
            self._in_pre = True
            self._ensure_newline()
        elif t == "code" and not self._in_pre:
            self._emit("`")
        elif t == "br":
            self._emit("\n")
        elif t == "p":
            self._ensure_newline()
        elif t == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if href:
                self._link_href = href
                self._link_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li"):
            self._ensure_newline()
            if t != "li":
                self._emit("\n")
        elif t in ("ul", "ol"):
            if self._list_stack:
                self._list_stack.pop()
            self._ensure_newline()
        elif t in ("strong", "b"):
            self._emit("**")
        elif t == "pre":
            self._in_pre = False
            self._ensure_newline()
        elif t == "code" and not self._in_pre:
            self._emit("`")
        elif t == "a" and self._link_href is not None:
            href = self._link_href
            label = "".join(self._link_buf).strip()
            self._link_href = None
            self._link_buf = []
            if label and href.startswith(("http://", "https://")):
                self._emit(f"[{label}]({href})")
            elif label:
                self._emit(label)

    def handle_data(self, data: str) -> None:
        # Collapse newlines emitted by HTML formatting inside block tags without losing inline spaces.
        if not self._in_pre:
            text = data.replace("\r\n", "\n")
            if text == "\n" and self._ends_with_newline():
                return
            if "\n" in text:
                text = " ".join(part for part in text.splitlines() if part.strip())
                if not text:
                    return
                if data.startswith(" "):
                    text = " " + text
                if data.endswith(" "):
                    text = text + " "
        else:
            text = data
        self._emit(text)

    def markdown(self) -> str:
        raw = "".join(self._out)
        lines = [line.rstrip() for line in raw.splitlines()]
        cleaned: list[str] = []
        prev_blank = False
        for line in lines:
            if not line:
                if cleaned and not prev_blank:
                    cleaned.append("")
                prev_blank = True
            else:
                cleaned.append(line)
                prev_blank = False
        return "\n".join(cleaned).strip()


def _atom_html_to_markdown(html_content: str) -> str:
    parser = _AtomHtmlToMarkdown()
    parser.feed(html_content or "")
    parser.close()
    return parser.markdown()


def parse_github_releases_atom(
    xml_bytes: bytes,
    *,
    current_version: str,
    repo_url: str = APP_REPO_URL,
) -> UpdateCheckResult:
    """Parse GitHub ``releases.atom`` XML feed into an ``UpdateCheckResult``."""
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml_bytes)
    base_releases_url = f"{repo_url.rstrip('/')}/releases"
    raw_items: list[dict[str, object]] = []

    for entry in root.findall("atom:entry", ns):
        link_el = entry.find("atom:link[@rel='alternate']", ns)
        if link_el is None:
            link_el = entry.find("atom:link", ns)
        html_url = str(link_el.attrib.get("href", "") if link_el is not None else "").strip()
        tag = ""
        if "/releases/tag/" in html_url:
            tag = urllib.parse.unquote(html_url.rsplit("/releases/tag/", 1)[-1].split("?", 1)[0]).strip()
        if not tag:
            id_el = entry.find("atom:id", ns)
            if id_el is not None and id_el.text:
                tag = id_el.text.rstrip("/").rsplit("/", 1)[-1].strip()
        if not tag:
            continue

        title_el = entry.find("atom:title", ns)
        name = (title_el.text or tag).strip() if title_el is not None else tag
        upd_el = entry.find("atom:updated", ns)
        published_at = (upd_el.text or "").strip() if upd_el is not None else ""
        content_el = entry.find("atom:content", ns)
        raw_html = "".join(content_el.itertext()) if content_el is not None else ""
        body = _atom_html_to_markdown(raw_html)
        raw_items.append({
            "tag_name": tag,
            "name": name,
            "body": body,
            "html_url": html_url or base_releases_url,
            "published_at": published_at,
            "draft": False,
            "prerelease": False,
        })

    return parse_github_releases(raw_items, current_version=current_version, repo_url=repo_url)


def _releases_cache_path(slug: str) -> Path:
    safe = slug.replace("/", "_").replace("\\", "_")
    return default_cache_dir() / f"releases_api_{safe}.json"


def _read_releases_cache(slug: str) -> tuple[str, list[object]] | None:
    path = _releases_cache_path(slug)
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        etag = str(data.get("etag") or "").strip()
        items = data.get("items")
        if etag and isinstance(items, list):
            return etag, items
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return None


def _write_releases_cache(slug: str, etag: str, items: object) -> None:
    if not etag or not isinstance(items, list):
        return
    path = _releases_cache_path(slug)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"etag": etag, "items": items}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError:
        pass


def _fetch_releases_atom(
    slug: str,
    *,
    current_version: str,
    repo_url: str,
    timeout: float,
) -> UpdateCheckResult:
    atom_url = f"https://github.com/{slug}/releases.atom"
    req = urllib.request.Request(
        atom_url,
        headers={
            "Accept": "application/atom+xml, application/xml, text/xml",
            "User-Agent": f"Just-Photo-Copier/{current_version}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        xml_bytes = resp.read()
    return parse_github_releases_atom(xml_bytes, current_version=current_version, repo_url=repo_url)


def parse_github_releases(
    raw_items: object,
    *,
    current_version: str,
    repo_url: str = APP_REPO_URL,
) -> UpdateCheckResult:
    """Filter, sort, and compare GitHub Releases API JSON entries against ``current_version``."""
    base_releases_url = f"{repo_url.rstrip('/')}/releases"
    if not isinstance(raw_items, list):
        return UpdateCheckResult(
            current_version=current_version,
            latest=None,
            newer_releases=[],
            releases_url=base_releases_url,
        )

    candidates: list[tuple[tuple[int, ...], ReleaseInfo]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        if entry.get("draft") or entry.get("prerelease"):
            continue
        tag = str(entry.get("tag_name") or "").strip()
        parsed_ver = parse_version(tag)
        if parsed_ver is None:
            continue
        norm_ver = ".".join(str(p) for p in parsed_ver)
        name = str(entry.get("name") or tag).strip()
        body = str(entry.get("body") or "").strip()
        html_url = str(entry.get("html_url") or base_releases_url).strip() or base_releases_url
        published_at = str(entry.get("published_at") or "").strip()
        zipball_url = str(entry.get("zipball_url") or "").strip()
        candidates.append(
            (
                parsed_ver,
                ReleaseInfo(
                    tag=tag,
                    version=norm_ver,
                    name=name,
                    body=body,
                    html_url=html_url,
                    published_at=published_at,
                    zipball_url=zipball_url,
                ),
            )
        )

    # Sort descending by padded semantic version tuple so multi-digit parts sort accurately.
    if not candidates:
        return UpdateCheckResult(
            current_version=current_version,
            latest=None,
            newer_releases=[],
            releases_url=base_releases_url,
        )

    max_len = max(len(ver) for ver, _ in candidates)
    candidates.sort(key=lambda pair: pair[0] + (0,) * (max_len - len(pair[0])), reverse=True)
    all_sorted = [info for _ver, info in candidates]
    latest = all_sorted[0]
    newer = [info for info in all_sorted if is_newer_version(info.version, current_version)]

    return UpdateCheckResult(
        current_version=current_version,
        latest=latest,
        newer_releases=newer,
        releases_url=base_releases_url,
        all_releases=all_sorted,
    )


def check_for_updates(
    *,
    current_version: str = __version__,
    repo_url: str = APP_REPO_URL,
    timeout: float = 10.0,
    api_url: str | None = None,
    use_cache: bool = True,
) -> UpdateCheckResult:
    """Query GitHub Releases (with ETag cache & Atom feed fallback on rate limits)."""
    slug = _github_repo_slug(repo_url)
    resolved_api_url = api_url or f"https://api.github.com/repos/{slug}/releases?per_page=50"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Just-Photo-Copier/{current_version}",
    }
    cached = _read_releases_cache(slug) if (use_cache and api_url is None) else None
    if cached is not None:
        headers["If-None-Match"] = cached[0]

    req = urllib.request.Request(resolved_api_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
            resp_headers = getattr(resp, "headers", None)
            resp_etag = str(resp_headers.get("ETag") or "").strip() if resp_headers else ""
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached is not None:
            return parse_github_releases(cached[1], current_version=current_version, repo_url=repo_url)
        if api_url is None and exc.code in (403, 429, 500, 502, 503, 504):
            try:
                return _fetch_releases_atom(
                    slug,
                    current_version=current_version,
                    repo_url=repo_url,
                    timeout=timeout,
                )
            except Exception as atom_exc:
                raise RuntimeError(
                    f"GitHub API HTTP {exc.code}: {exc.reason} (Atom fallback failed: {atom_exc})"
                ) from atom_exc
        raise RuntimeError(f"GitHub API HTTP {exc.code}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(str(exc)) from exc

    try:
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid response from GitHub API: {exc}") from exc

    if resp_etag and isinstance(parsed, list) and use_cache and api_url is None:
        _write_releases_cache(slug, resp_etag, parsed)

    return parse_github_releases(parsed, current_version=current_version, repo_url=repo_url)


def get_app_root() -> Path:
    """Return the root directory of the running Just Photo Copier checkout/folder."""
    return Path(__file__).resolve().parent.parent.parent


def is_dirty_git_repo(app_root: Path) -> bool:
    """Return True if ``app_root`` has a .git directory with uncommitted working tree changes."""
    if not (app_root / ".git").exists():
        return False
    kwargs: dict[str, object] = {
        "cwd": str(app_root),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "timeout": 5.0,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(["git", "status", "--porcelain"], **kwargs)
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    return bool((proc.stdout or "").strip())


def _dir_is_writable(path: Path) -> bool:
    try:
        fd, probe_name = tempfile.mkstemp(prefix=".jpc-write-probe-", dir=str(path))
        os.close(fd)
        Path(probe_name).unlink(missing_ok=True)
        return True
    except OSError:
        return False


def ensure_can_self_update(app_root: Path | None = None) -> Path:
    """Validate that ``app_root`` can be safely updated in-place from a release archive."""
    root = (app_root or get_app_root()).resolve()
    pkg_dir = root / "src" / "just_photo_copier"
    if not (pkg_dir / "__init__.py").is_file():
        raise UpdatePreconditionError("not_standalone", str(root))
    if not _dir_is_writable(root) or not _dir_is_writable(pkg_dir):
        raise UpdatePreconditionError("not_writable", str(root))
    if is_dirty_git_repo(root):
        raise UpdatePreconditionError("dirty_git", str(root))
    return root


def download_release_zip(
    url: str,
    dest_zip: Path,
    *,
    current_version: str = __version__,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 30.0,
) -> Path:
    """Stream a release ZIP archive from ``url`` into ``dest_zip`` atomically."""
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Just-Photo-Copier/{current_version}",
        },
    )
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_zip.with_suffix(dest_zip.suffix + ".part")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_len = resp.headers.get("Content-Length") if resp.headers else None
            try:
                total_bytes = int(raw_len) if raw_len else 0
            except ValueError:
                total_bytes = 0
            downloaded = 0
            if progress_cb is not None:
                progress_cb(0, total_bytes)
            with part_path.open("wb") as fh:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise UpdateCancelledError("Update download cancelled")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total_bytes)
                fh.flush()
        os.replace(part_path, dest_zip)
        return dest_zip
    except UpdateCancelledError:
        part_path.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as exc:
        part_path.unlink(missing_ok=True)
        raise RuntimeError(f"GitHub HTTP {exc.code}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        part_path.unlink(missing_ok=True)
        raise RuntimeError(str(exc)) from exc


def extract_release_archive(zip_path: Path, staging_dir: Path) -> Path:
    """Safely extract ``zip_path`` into ``staging_dir`` and return the extracted project root."""
    staging_resolved = staging_dir.resolve()
    staging_resolved.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        for info in members:
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.startswith("/"):
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
            parts = [p for p in raw_name.split("/") if p]
            if any(p == ".." for p in parts) or (parts and ":" in parts[0]):
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
            target = (staging_resolved / Path(*parts)).resolve() if parts else staging_resolved
            if target != staging_resolved and staging_resolved not in target.parents:
                raise ValueError(f"Archive path escapes staging root: {info.filename}")
        zf.extractall(staging_resolved)

    if (staging_resolved / "src" / "just_photo_copier" / "__init__.py").is_file():
        return staging_resolved

    subdirs = [p for p in staging_resolved.iterdir() if p.is_dir()]
    for sub in subdirs:
        if (sub / "src" / "just_photo_copier" / "__init__.py").is_file():
            return sub
    raise RuntimeError("Downloaded archive does not contain src/just_photo_copier")


def _atomic_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.upd_tmp")
    try:
        shutil.copy2(src, tmp)
        if os.name == "posix" and dst.name in _EXECUTABLE_NAMES:
            cur_mode = tmp.stat().st_mode
            tmp.chmod(cur_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp, dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def apply_extracted_update(
    extracted_root: Path,
    app_root: Path,
    *,
    deferred_dir: Path | None = None,
) -> list[tuple[Path, Path]]:
    """Copy updated project files from ``extracted_root`` to ``app_root``.

    Preserves ``.git``, ``.venv``, user caches/configs, generated ``.ico`` files, and
    removes obsolete ``.py`` modules inside ``src/just_photo_copier``. Returns any locked
    ``(staged_src, dest)`` pairs that could not be replaced while running.
    """
    pending_moves: list[tuple[Path, Path]] = []
    copied_pkg_py: set[Path] = set()
    pkg_rel_root = Path("src") / "just_photo_copier"

    for dirpath, dirnames, filenames in os.walk(extracted_root):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(extracted_root)
        # Never overwrite preserved directories like .git or .venv if present in an archive.
        dirnames[:] = [d for d in dirnames if d not in _PRESERVED_TOP_NAMES]

        for fname in filenames:
            if fname in _PRESERVED_TOP_NAMES:
                continue
            src_file = cur_dir / fname
            rel_file = rel_dir / fname
            dst_file = app_root / rel_file
            if rel_dir == pkg_rel_root or pkg_rel_root in rel_dir.parents:
                if fname.endswith(".py"):
                    copied_pkg_py.add(rel_file)

            try:
                _atomic_copy_file(src_file, dst_file)
            except PermissionError:
                if deferred_dir is None:
                    raise
                staged_copy = deferred_dir / rel_file
                staged_copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, staged_copy)
                pending_moves.append((staged_copy, dst_file))

    # Remove obsolete Python source modules inside src/just_photo_copier only.
    dst_pkg_dir = app_root / pkg_rel_root
    if dst_pkg_dir.is_dir():
        for py_file in list(dst_pkg_dir.rglob("*.py")):
            rel_py = py_file.relative_to(app_root)
            if rel_py not in copied_pkg_py:
                try:
                    py_file.unlink()
                except OSError:
                    pass

    return pending_moves


def install_release_update(
    release: ReleaseInfo,
    *,
    repo_url: str = APP_REPO_URL,
    app_root: Path | None = None,
    current_version: str = __version__,
    progress_cb: Callable[[str, int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> AppliedUpdateResult:
    """Download, verify, extract, and install ``release`` into the current app folder."""
    root = ensure_can_self_update(app_root)
    staging_root = Path(tempfile.mkdtemp(prefix="just-photo-copier-update-"))
    zip_path = staging_root / "release.zip"
    extract_dir = staging_root / "extracted"
    deferred_dir = staging_root / "pending"
    keep_staging = False

    try:
        zip_urls = candidate_release_zip_urls(release, repo_url=repo_url)
        last_err: Exception | None = None
        for zip_url in zip_urls:
            try:
                download_release_zip(
                    zip_url,
                    zip_path,
                    current_version=current_version,
                    progress_cb=(
                        (lambda done, total: progress_cb("download", done, total))
                        if progress_cb is not None
                        else None
                    ),
                    cancel_event=cancel_event,
                )
                last_err = None
                break
            except UpdateCancelledError:
                raise
            except Exception as exc:
                last_err = exc
        if last_err is not None:
            raise last_err
        if cancel_event is not None and cancel_event.is_set():
            raise UpdateCancelledError("Update cancelled")
        if progress_cb is not None:
            progress_cb("install", 0, 0)

        extracted_root = extract_release_archive(zip_path, extract_dir)
        pending_moves = apply_extracted_update(
            extracted_root,
            root,
            deferred_dir=deferred_dir,
        )
        if pending_moves:
            keep_staging = True
            return AppliedUpdateResult(
                version=release.version or release.tag.lstrip("vV"),
                app_root=root,
                pending_moves=pending_moves,
                staging_dir=staging_root,
            )
        return AppliedUpdateResult(
            version=release.version or release.tag.lstrip("vV"),
            app_root=root,
            pending_moves=[],
            staging_dir=None,
        )
    finally:
        if not keep_staging:
            shutil.rmtree(staging_root, ignore_errors=True)


def _select_launch_executable(app_root: Path) -> str:
    if sys.platform == "win32":
        venv_pythonw = app_root / ".venv" / "Scripts" / "pythonw.exe"
        if venv_pythonw.is_file():
            return str(venv_pythonw)
    return sys.executable


def relaunch_application(
    update_result: AppliedUpdateResult,
    *,
    initial_folder: str | None = None,
) -> subprocess.Popen[bytes] | subprocess.Popen[str]:
    """Start a fresh detached process of the updated Just Photo Copier installation."""
    app_root = update_result.app_root
    src_dir = str(app_root / "src")
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    parts = [p for p in existing_pp.split(os.pathsep) if p and p != src_dir]
    env["PYTHONPATH"] = os.pathsep.join([src_dir, *parts])

    exe = _select_launch_executable(app_root)
    extra_args = [initial_folder] if initial_folder else []
    if update_result.pending_moves and update_result.staging_dir is not None:
        payload = json.dumps({
            "moves": [[str(s), str(d)] for s, d in update_result.pending_moves],
            "staging": str(update_result.staging_dir),
            "argv": ["just-photo-copier", *extra_args],
        })
        cmd = [exe, "-c", _DEFERRED_LAUNCH_CODE, payload]
    else:
        cmd = [exe, "-m", "just_photo_copier.main", *extra_args]

    popen_kwargs: dict[str, object] = {
        "cwd": str(app_root),
        "env": env,
        "close_fds": True,
    }
    if sys.platform == "win32":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        popen_kwargs["creationflags"] = detached | new_group
    else:
        popen_kwargs["start_new_session"] = True

    return subprocess.Popen(cmd, **popen_kwargs)


INSTALLER_UPDATED_EXIT_CODE = 10


def _is_ru_locale() -> bool:
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(key, "").strip().lower()
        if val:
            return val.startswith("ru")
    return False


def _inst_msg(ru: str, en: str) -> str:
    return ru if _is_ru_locale() else en


def _installer_confirm_update(tag: str, *, auto_yes: bool) -> bool:
    if auto_yes:
        return True
    prompt = _inst_msg(
        f"Скачать и установить последнюю версию ({tag}) сейчас? [Y/n] ",
        f"Download and install the latest version ({tag}) now? [Y/n] ",
    )
    is_tty = bool(getattr(sys.stdin, "isatty", lambda: False)())
    try:
        if is_tty:
            reply = input(prompt).strip()
            return reply == "" or reply.lower() in {"y", "yes", "д", "да"}
        sys.stdout.write(prompt)
        sys.stdout.flush()
        raw = sys.stdin.readline()
        if not raw:
            return False
        reply = raw.strip()
        return reply.lower() in {"y", "yes", "д", "да"}
    except (EOFError, KeyboardInterrupt, OSError):
        return False


def installer_check_and_update(
    app_root: Path,
    *,
    auto_yes: bool = False,
    timeout: float = 6.0,
) -> int:
    """Check for a newer release during installation and optionally apply it in-place.

    Returns ``INSTALLER_UPDATED_EXIT_CODE`` (10) when an update was installed so the
    caller can relaunch the updated installer, or ``0`` to continue local installation.
    """
    api_override = os.environ.get("JPC_UPDATE_API_URL", "").strip() or None
    try:
        result = check_for_updates(
            current_version=__version__,
            repo_url=APP_REPO_URL,
            timeout=timeout,
            api_url=api_override,
            use_cache=False,
        )
    except Exception:
        # Offline or GitHub unreachable — continue installing local version silently.
        return 0

    if not result.has_update or result.latest is None:
        return 0

    latest = result.latest
    tag = latest.tag or f"v{latest.version}"

    if is_dirty_git_repo(app_root):
        print(
            _inst_msg(
                f"Внимание: доступна новая версия ({tag}, текущая: {result.current_version}), "
                "но в этой папке есть незакоммиченные изменения Git. Автообновление пропущено.",
                f"Notice: a newer version ({tag}) is available (current: {result.current_version}), "
                "but this folder is a Git checkout with uncommitted changes. Skipping automatic update.",
            )
        )
        return 0

    print(
        _inst_msg(
            f"Доступна новая версия Just Photo Copier: {tag} (текущая: {result.current_version})",
            f"A newer version of Just Photo Copier is available: {tag} (current: {result.current_version})",
        )
    )
    if latest.html_url:
        print(
            _inst_msg(
                f"Страница релиза: {latest.html_url}",
                f"Release page: {latest.html_url}",
            )
        )

    if not _installer_confirm_update(tag, auto_yes=auto_yes):
        print(
            _inst_msg(
                f"Продолжается установка текущей версии ({result.current_version})...",
                f"Continuing installation of current version ({result.current_version})...",
            )
        )
        return 0

    print(
        _inst_msg(
            f"Скачивание и установка {tag}...",
            f"Downloading and installing {tag}...",
        )
    )
    try:
        install_release_update(
            latest,
            repo_url=APP_REPO_URL,
            app_root=app_root,
            current_version=result.current_version,
        )
    except Exception as exc:
        print(
            _inst_msg(
                f"Предупреждение: не удалось автоматически обновиться до {tag} ({exc}). Продолжается установка текущей версии.",
                f"Warning: automatic update to {tag} failed ({exc}). Continuing with current version.",
            ),
            file=sys.stderr,
        )
        return 0

    print(
        _inst_msg(
            f"Just Photo Copier обновлён до {tag}. Перезапуск установщика...",
            f"Updated Just Photo Copier to {tag}. Restarting installer...",
        )
    )
    return INSTALLER_UPDATED_EXIT_CODE


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Just Photo Copier update helper")
    parser.add_argument("--installer-check", action="store_true", help="Check/apply release update during installation")
    parser.add_argument("--root", type=str, default="", help="Application root directory")
    parser.add_argument("--yes", action="store_true", help="Install available update without interactive confirmation")
    ns = parser.parse_args()
    if ns.installer_check:
        target_root = Path(ns.root).resolve() if ns.root else get_app_root()
        raise SystemExit(installer_check_and_update(target_root, auto_yes=ns.yes))
