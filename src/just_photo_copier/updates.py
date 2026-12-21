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
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import APP_REPO_URL, __version__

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

    @property
    def has_update(self) -> bool:
        return bool(self.newer_releases)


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


def resolve_release_zip_url(release: ReleaseInfo, repo_url: str = APP_REPO_URL) -> str:
    """Return the GitHub ZIP archive URL for ``release``."""
    if release.zipball_url.strip():
        return release.zipball_url.strip()
    slug = _github_repo_slug(repo_url)
    quoted_tag = urllib.parse.quote(release.tag.strip(), safe="")
    return f"https://github.com/{slug}/archive/refs/tags/{quoted_tag}.zip"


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
    latest = candidates[0][1]
    newer = [info for _ver, info in candidates if is_newer_version(info.version, current_version)]

    return UpdateCheckResult(
        current_version=current_version,
        latest=latest,
        newer_releases=newer,
        releases_url=base_releases_url,
    )


def check_for_updates(
    *,
    current_version: str = __version__,
    repo_url: str = APP_REPO_URL,
    timeout: float = 10.0,
) -> UpdateCheckResult:
    """Query GitHub Releases API and return newer releases (with changelogs), if any."""
    slug = _github_repo_slug(repo_url)
    api_url = f"https://api.github.com/repos/{slug}/releases?per_page=50"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Just-Photo-Copier/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub API HTTP {exc.code}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(str(exc)) from exc

    try:
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid response from GitHub API: {exc}") from exc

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
        zip_url = resolve_release_zip_url(release, repo_url=repo_url)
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
