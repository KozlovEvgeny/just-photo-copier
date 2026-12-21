"""Offline unit tests for GitHub release update checking."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import urllib.error
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from just_photo_copier.updates import (
    AppliedUpdateResult,
    ReleaseInfo,
    UpdateCancelledError,
    UpdateCheckResult,
    UpdatePreconditionError,
    candidate_release_zip_urls,
    check_for_updates,
    ensure_can_self_update,
    extract_release_archive,
    install_release_update,
    is_newer_version,
    parse_github_releases,
    parse_github_releases_atom,
    parse_version,
    relaunch_application,
    resolve_release_zip_url,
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
    assert [r.tag for r in result.history_releases] == ["v0.7.1", "v0.7.0"]
    assert result.releases_url == "https://github.com/KozlovEvgeny/just-photo-copier/releases"

    up_to_date = parse_github_releases(items, current_version="0.8.0")
    assert up_to_date.has_update is False
    assert [r.tag for r in up_to_date.history_releases] == ["v0.8.0", "v0.7.2", "v0.7.1", "v0.7.0"]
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
        "https://api.github.com/repos/KozlovEvgeny/just-photo-copier/releases?per_page=50"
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


def _build_release_zip_bytes(top_dir: str, files: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in files.items():
            arcname = f"{top_dir}/{rel_path}" if top_dir else rel_path
            zf.writestr(arcname, content)
    return buf.getvalue()


def test_resolve_release_zip_url() -> None:
    r_with_zip = ReleaseInfo(
        tag="v0.8.0",
        version="0.8.0",
        name="v0.8.0",
        body="",
        html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
        published_at="",
        zipball_url="https://api.github.com/repos/KozlovEvgeny/just-photo-copier/zipball/v0.8.0",
    )
    assert (
        resolve_release_zip_url(r_with_zip)
        == "https://github.com/KozlovEvgeny/just-photo-copier/archive/refs/tags/v0.8.0.zip"
    )
    assert candidate_release_zip_urls(r_with_zip) == [
        "https://github.com/KozlovEvgeny/just-photo-copier/archive/refs/tags/v0.8.0.zip",
        "https://api.github.com/repos/KozlovEvgeny/just-photo-copier/zipball/v0.8.0",
    ]

    r_fallback = ReleaseInfo(
        tag="v0.8.0",
        version="0.8.0",
        name="v0.8.0",
        body="",
        html_url="",
        published_at="",
    )
    assert (
        resolve_release_zip_url(r_fallback, "https://github.com/KozlovEvgeny/just-photo-copier")
        == "https://github.com/KozlovEvgeny/just-photo-copier/archive/refs/tags/v0.8.0.zip"
    )


def test_extract_release_archive_rejects_zipslip(tmp_path: Path) -> None:
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", b"boom")

    with pytest.raises(ValueError, match="Unsafe archive entry path"):
        extract_release_archive(bad_zip, tmp_path / "stage")


def test_install_release_update_applies_files_and_preserves_venv_and_ico(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_root = tmp_path / "app"
    pkg_dir = app_root / "src" / "just_photo_copier"
    (pkg_dir / "ui").mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text('__version__ = "0.7.3"\n', encoding="utf-8")
    (pkg_dir / "stale_removed.py").write_text("# old module\n", encoding="utf-8")
    (pkg_dir / "ui" / "camera-photo.ico").write_bytes(b"ICO-USER")
    (app_root / ".venv" / "bin").mkdir(parents=True)
    (app_root / ".venv" / "marker.txt").write_text("keep-venv", encoding="utf-8")
    (app_root / "README.md").write_text("old readme\n", encoding="utf-8")

    zip_bytes = _build_release_zip_bytes(
        "KozlovEvgeny-just-photo-copier-deadbeef",
        {
            "src/just_photo_copier/__init__.py": b'__version__ = "0.8.0"\n',
            "src/just_photo_copier/main.py": b"def main(): return 0\n",
            "src/just_photo_copier/ui/dialogs.py": b"# updated\n",
            "README.md": b"new readme\n",
            "run.sh": b"#!/usr/bin/env bash\necho ok\n",
        },
    )

    class _StreamResp(BytesIO):
        def __init__(self, data: bytes) -> None:
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}

        def __enter__(self) -> _StreamResp:
            return self

        def __exit__(self, *_a: object) -> None:
            self.close()

    monkeypatch.setattr(
        "just_photo_copier.updates.urllib.request.urlopen",
        lambda _req, timeout=30.0: _StreamResp(zip_bytes),
    )

    events: list[tuple[str, int, int]] = []
    rel = ReleaseInfo(
        tag="v0.8.0",
        version="0.8.0",
        name="v0.8.0",
        body="New stuff",
        html_url="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0",
        published_at="2026-12-25T10:00:00Z",
        zipball_url="https://example.invalid/zipball/v0.8.0",
    )

    applied = install_release_update(
        rel,
        app_root=app_root,
        progress_cb=lambda st, d, t: events.append((st, d, t)),
    )
    assert applied.version == "0.8.0"
    assert applied.app_root == app_root.resolve()
    assert applied.pending_moves == []
    assert any(st == "download" and d == len(zip_bytes) and t == len(zip_bytes) for st, d, t in events)
    assert ("install", 0, 0) in events

    assert '__version__ = "0.8.0"' in (pkg_dir / "__init__.py").read_text(encoding="utf-8")
    assert (pkg_dir / "main.py").is_file()
    assert (app_root / "README.md").read_text(encoding="utf-8") == "new readme\n"
    assert not (pkg_dir / "stale_removed.py").exists()
    assert (app_root / ".venv" / "marker.txt").read_text(encoding="utf-8") == "keep-venv"
    assert (pkg_dir / "ui" / "camera-photo.ico").read_bytes() == b"ICO-USER"
    if os.name == "posix":
        assert (app_root / "run.sh").stat().st_mode & 0o100


def test_install_release_update_blocks_dirty_git_repo(tmp_path: Path) -> None:
    app_root = tmp_path / "dirty_repo"
    (app_root / "src" / "just_photo_copier").mkdir(parents=True)
    (app_root / "src" / "just_photo_copier" / "__init__.py").write_text('__version__ = "0.7.3"\n')
    subprocess.run(["git", "init"], cwd=app_root, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=app_root,
        check=True,
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=app_root, check=True)
    subprocess.run(["git", "add", "."], cwd=app_root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=app_root, check=True, stdout=subprocess.DEVNULL)

    # Clean repo passes precondition check
    assert ensure_can_self_update(app_root) == app_root.resolve()

    # Uncommitted edit triggers dirty_git precondition error
    (app_root / "src" / "just_photo_copier" / "__init__.py").write_text('__version__ = "0.7.4-dev"\n')
    with pytest.raises(UpdatePreconditionError) as exc_info:
        ensure_can_self_update(app_root)
    assert exc_info.value.code == "dirty_git"


def test_install_release_update_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_root = tmp_path / "cancel_app"
    (app_root / "src" / "just_photo_copier").mkdir(parents=True)
    (app_root / "src" / "just_photo_copier" / "__init__.py").write_text('__version__ = "0.7.3"\n')

    cancel_ev = threading.Event()
    payload = _build_release_zip_bytes(
        "repo-v0.8.0",
        {"src/just_photo_copier/__init__.py": b'__version__ = "0.8.0"\n'},
    )

    class _SlowResp(BytesIO):
        def __init__(self, data: bytes) -> None:
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}

        def read(self, size: int = -1) -> bytes:
            cancel_ev.set()
            return super().read(size)

        def __enter__(self) -> _SlowResp:
            return self

        def __exit__(self, *_a: object) -> None:
            self.close()

    monkeypatch.setattr(
        "just_photo_copier.updates.urllib.request.urlopen",
        lambda _req, timeout=30.0: _SlowResp(payload),
    )

    rel = ReleaseInfo(
        tag="v0.8.0",
        version="0.8.0",
        name="v0.8.0",
        body="",
        html_url="",
        published_at="",
    )
    with pytest.raises(UpdateCancelledError):
        install_release_update(rel, app_root=app_root, cancel_event=cancel_ev)
    assert '__version__ = "0.7.3"' in (app_root / "src" / "just_photo_copier" / "__init__.py").read_text()


def test_relaunch_application_normal_and_deferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_root = tmp_path / "relaunch_app"
    (app_root / "src").mkdir(parents=True)
    launched: list[tuple[list[str], dict[str, object]]] = []

    def _fake_popen(cmd: list[str], **kwargs: object) -> object:
        launched.append((cmd, kwargs))
        return object()

    monkeypatch.setattr("just_photo_copier.updates.subprocess.Popen", _fake_popen)

    res_normal = AppliedUpdateResult(
        version="0.8.0",
        app_root=app_root,
        pending_moves=[],
        staging_dir=None,
    )
    relaunch_application(res_normal)
    assert len(launched) == 1
    cmd0, kw0 = launched[0]
    assert cmd0[1:3] == ["-m", "just_photo_copier.main"]
    assert kw0["cwd"] == str(app_root)
    assert str(app_root / "src") in kw0["env"]["PYTHONPATH"]  # type: ignore[index]

    stage_dir = tmp_path / "stage"
    stage_dir.mkdir()
    res_deferred = AppliedUpdateResult(
        version="0.8.0",
        app_root=app_root,
        pending_moves=[(stage_dir / "a.py", app_root / "src" / "a.py")],
        staging_dir=stage_dir,
    )
    relaunch_application(res_deferred)
    assert len(launched) == 2
    cmd1, _kw1 = launched[1]
    assert cmd1[1] == "-c"
    payload = json.loads(cmd1[3])
    assert payload["staging"] == str(stage_dir)
    assert len(payload["moves"]) == 1


def test_check_for_updates_falls_back_to_atom_on_403_and_uses_etag_304(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    atom_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>tag:github.com,2008:Repository/1/v0.8.0</id>
    <updated>2026-12-21T18:12:05Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.0"/>
    <title>v0.8.0 &#x2014; Auto Update</title>
    <content type="html">&lt;h3&gt;What&#39;s New&lt;/h3&gt;
&lt;ul&gt;
&lt;li&gt;&lt;strong&gt;Updater&lt;/strong&gt;:
&lt;ul&gt;
&lt;li&gt;Uses &lt;code&gt;releases.atom&lt;/code&gt; on 403.&lt;/li&gt;
&lt;/ul&gt;
&lt;/li&gt;
&lt;/ul&gt;</content>
  </entry>
</feed>"""

    class _Resp(BytesIO):
        def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
            super().__init__(data)
            self.headers = headers or {}

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *_a: object) -> None:
            self.close()

    # 1) API HTTP 403 -> transparent fallback to releases.atom
    seen_403: list[str] = []

    def _api_403_then_atom(req: object, timeout: float = 10.0) -> _Resp:
        url = getattr(req, "full_url", str(req))
        seen_403.append(url)
        if "api.github.com" in url:
            raise urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)
        return _Resp(atom_xml)

    monkeypatch.setattr("just_photo_copier.updates.urllib.request.urlopen", _api_403_then_atom)
    res_atom = check_for_updates(current_version="0.7.3")
    assert seen_403 == [
        "https://api.github.com/repos/KozlovEvgeny/just-photo-copier/releases?per_page=50",
        "https://github.com/KozlovEvgeny/just-photo-copier/releases.atom",
    ]
    assert res_atom.has_update is True
    assert res_atom.latest is not None
    assert res_atom.latest.version == "0.8.0"
    assert "### What's New" in res_atom.latest.body
    assert "- **Updater**:" in res_atom.latest.body
    assert "  - Uses `releases.atom` on 403." in res_atom.latest.body

    # 2) Direct ETag caching -> 200 stores ETag, next call sends If-None-Match and handles 304
    api_payload = json.dumps([
        {
            "tag_name": "v0.8.1",
            "name": "v0.8.1",
            "body": "Patch",
            "html_url": "https://github.com/KozlovEvgeny/just-photo-copier/releases/tag/v0.8.1",
            "published_at": "2026-12-22T10:00:00Z",
            "draft": False,
            "prerelease": False,
        }
    ]).encode("utf-8")

    call_num = 0
    seen_etags: list[str | None] = []

    def _etag_urlopen(req: object, timeout: float = 10.0) -> _Resp:
        nonlocal call_num
        call_num += 1
        seen_etags.append(req.get_header("If-none-match"))  # type: ignore[attr-defined]
        if call_num == 1:
            return _Resp(api_payload, headers={"ETag": '"etag-v1"'})
        raise urllib.error.HTTPError(
            getattr(req, "full_url", ""), 304, "Not Modified", {}, None
        )

    monkeypatch.setattr("just_photo_copier.updates.urllib.request.urlopen", _etag_urlopen)
    res1 = check_for_updates(current_version="0.8.0")
    res2 = check_for_updates(current_version="0.8.0")
    assert seen_etags == [None, '"etag-v1"']
    assert res1.latest is not None and res1.latest.version == "0.8.1"
    assert res2.latest is not None and res2.latest.version == "0.8.1"

    parsed_direct = parse_github_releases_atom(atom_xml, current_version="0.7.3")
    assert parsed_direct.latest is not None and parsed_direct.latest.version == "0.8.0"
