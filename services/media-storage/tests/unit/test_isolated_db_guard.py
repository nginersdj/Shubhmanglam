"""Unit tests for media-storage isolated test-DB guard (Task 1.2-fix2)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load_integration_conftest() -> ModuleType:
    conftest_path = (
        Path(__file__).resolve().parent.parent / "integration" / "conftest.py"
    )
    spec = importlib.util.spec_from_file_location("media_int_conftest", conftest_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_media_fix2_1_targets_live_db_media() -> None:
    """media#fix2-1: identifies live db_media URLs case-insensitively."""
    mod = _load_integration_conftest()
    assert mod._targets_live_db_media(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media"
    )
    assert mod._targets_live_db_media(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/DB_MEDIA/"
    )
    assert not mod._targets_live_db_media(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media_test_123"
    )


def test_media_fix2_2_refuses_live_db_media_without_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """media#fix2-2: refuses destructive tests against live db_media."""
    mod = _load_integration_conftest()
    monkeypatch.setenv(
        "MEDIA_TEST_DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media",
    )
    monkeypatch.delenv("ALLOW_LIVE_DB_MEDIA_TESTS", raising=False)

    gen = mod.isolated_media_test_database.__wrapped__()
    with pytest.raises(RuntimeError, match="live db_media"):
        next(gen)
