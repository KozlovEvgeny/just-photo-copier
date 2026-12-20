"""Offline unit tests for GitHub release update checking."""

from __future__ import annotations

import json
import urllib.error
from io import BytesIO

import pytest

from just_photo_copier.updates import (
    ReleaseInfo,
    UpdateCheckResult,
    check_for_updates,
    is_newer_version,
    parse_github_releases,
    parse_version,
)


def test_parse_version_and_comparison() -> None:
    assert parse_version("0.7.1") == (0, 7, 1)
    assert parse_version("v0.8.0") == (0, 8, 0)
    assert parse_version("V1.2.0-rc1") == (1, 2, 0)
    assert parse_version("v10.2") == (10, 2)
    assert parse_version("release-10.2") is None
    assert parse_version("no-digits") is None

    assert is_newer_version("v0.7.2", "0.7.1") is True
    assert is_newer_version("v0.8", "0.7.9") is True
    assert is_newer_version("0.7.1", "v0.7.1") is False
    assert is_newer_version("0.7.0", "0.7.1") is False
    assert is_newer_version("0.8.0", "0.8.0.0") is False


def test_parse_github_releases_filters_prereleases_and_orders_newer() -> None:
    items = [
        {
            "tag_name": "v0.7.0",
            "name": "v0.7.0",
            "body": "Old release",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "v0.7.1",
            "name": "v0.7.1",
            "body": "Current release",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "v0.7.2",
            "name": "Hotfix 0.7.2",
            "body": "- Bug fix A",
            "html_url": "https://example.invalid/releases/tag/v0.7.2",
            "published_at": "2026-12-21T10:00:00Z",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "v0.8.0-beta",
            "name": "Beta",
            "body": "Should be ignored",
            "draft": False,
            "prerelease": True,
        },
        {
            "tag_name": "v0.9.0",
            "name": "Draft",
            "body": "Should be ignored",
            "draft": True,
            "prerelease": False,
        },
        {
            "tag_name": "v0.8.0",
            "name": "v0.8.0",
            "body": "- Big feature B\n- Improvement C",
            "html_url": "https://example.invalid/releases/tag/v0.8.0",
            "published_at": "2026-12-25T12:00:00Z",
            "draft": False,
            "prerelease": False,
        },
    ]

    result = parse_github_releases(
        items,
        current_version="0.7.1",
        repo_url="https://github.com/KozlovEvgeny/just-photo-copier",
    )
    assert isinstance(result, UpdateCheckResult)
    assert result.has_update is True
    assert result.latest is not None
    assert result.latest.tag == "v0.8.0"
    assert [r.tag for r in result.newer_releases] == ["v0.8.0", "v0.7.2"]
    assert result.releases_url == "https://github.com/KozlovEvgeny/just-photo-copier/releases"

    up_to_date = parse_github_releases(items, current_version="0.8.0")
    assert up_to_date.has_update is False
    assert up_to_date.latest is not None and up_to_date.latest.tag == "v0.8.0"
    assert up_to_date.newer_releases == []


def test_check_for_updates_mocked_http_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps([
        {
            "tag_name": "v0.7.5",
            "name": "v0.7.5",
            "body": "Release notes",
            "html_url": "https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.7.5",
            "published_at": "2026-12-22T09:00:00Z",
            "draft": False,
            "prerelease": False,
        }
    ]).encode("utf-8")

    class _Resp(BytesIO):
        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *_a: object) -> None:
            self.close()

    seen_urls: list[str] = []

    def _fake_urlopen(req: object, timeout: float = 10.0) -> _Resp:
        full_url = getattr(req, "full_url", str(req))
        seen_urls.append(full_url)
        assert timeout == 5.0
        return _Resp(payload)

    monkeypatch.setattr("just_photo_copier.updates.urllib.request.urlopen", _fake_urlopen)
    res = check_for_updates(
        current_version="0.7.1",
        repo_url="https://github.com/KozlovEvgeny/just-photo-copier",
        timeout=5.0,
    )
    assert seen_urls == [
        "https://api.github.com/repos/KozlovEvgeny/just-photo-copier/releases?per_page=20"
    ]
    assert res.has_update is True
    assert res.newer_releases == [
        ReleaseInfo(
            tag="v0.7.5",
            version="0.7.5",
            name="v0.7.5",
            body="Release notes",
            html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.7.5",
            published_at="2026-12-22T09:00:00Z",
        )
    ]

    def _raise_http_error(req: object, timeout: float = 10.0) -> _Resp:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("just_photo_copier.updates.urllib.request.urlopen", _raise_http_error)
    with pytest.raises(RuntimeError, match="offline"):
        check_for_updates(current_version="0.7.1")
