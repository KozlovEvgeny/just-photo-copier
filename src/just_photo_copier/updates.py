"""Check GitHub Releases for newer versions and collect release changelogs."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import APP_REPO_URL, __version__

_VER_NUM_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)")


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata and changelog for one GitHub release."""

    tag: str
    version: str
    name: str
    body: str
    html_url: str
    published_at: str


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
    api_url = f"https://api.github.com/repos/{slug}/releases?per_page=20"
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
