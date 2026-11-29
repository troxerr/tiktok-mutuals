"""Shared database fixture."""

from __future__ import annotations

from pathlib import Path

import pytest

from tiktok_mutuals.db import initialize_database


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "mutuals-test.db"
    initialize_database(path)
    return path
