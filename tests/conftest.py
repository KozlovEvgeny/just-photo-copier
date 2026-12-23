"""Pytest configuration isolating XDG user directories for every test."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_xdg_dirs(tmp_path: Path):
    """Prevent any test from reading or overwriting the real user's config, data, or cache."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("XDG_CONFIG_HOME", str(tmp_path / "_xdg_config"))
        mp.setenv("XDG_DATA_HOME", str(tmp_path / "_xdg_data"))
        mp.setenv("XDG_CACHE_HOME", str(tmp_path / "_xdg_cache"))
        yield
