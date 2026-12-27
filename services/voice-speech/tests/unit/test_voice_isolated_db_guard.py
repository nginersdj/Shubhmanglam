"""Unit tests for voice-speech isolated test-DB guard (Task 2.3c-fix1)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load_integration_conftest() -> ModuleType:
    conftest_path = (
        Path(__file__).resolve().parent.parent / "integration" / "conftest.py"
    )
    spec = importlib.util.spec_from_file_location("voice_int_conftest", conftest_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_voice_fix1_1_targets_live_db() -> None:
    """voice#fix1-1: identifies live db_voice/db_media/db_llm URLs."""
    mod = _load_integration_conftest()
    assert mod._targets_live_db(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice",
        "db_voice",
    )
    assert mod._targets_live_db(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/DB_VOICE/",
        "db_voice",
    )
    assert mod._targets_live_db(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media",
        "db_media",
    )
    assert mod._targets_live_db(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm",
        "db_llm",
    )
    assert not mod._targets_live_db(
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice_test_123",
        "db_voice",
    )


@pytest.mark.parametrize(
    ("env_var", "live_db", "allow_env"),
    [
        ("VOICE_TEST_DATABASE_URL", "db_voice", "ALLOW_LIVE_DB_VOICE_TESTS"),
        ("MEDIA_TEST_DATABASE_URL", "db_media", "ALLOW_LIVE_DB_MEDIA_TESTS"),
        ("LLM_TEST_DATABASE_URL", "db_llm", "ALLOW_LIVE_DB_LLM_TESTS"),
    ],
)
def test_voice_fix1_2_refuses_live_db_without_opt_in(
    monkeypatch: pytest.MonkeyPatch,
    env_var: str,
    live_db: str,
    allow_env: str,
) -> None:
    """voice#fix1-2: refuses destructive tests against live db_voice/media/llm."""
    mod = _load_integration_conftest()
    # Set all three to safe fake test URLs first so no DB connections are attempted
    # when checking the target env_var.
    for other_env, other_db, other_allow in [
        ("VOICE_TEST_DATABASE_URL", "db_voice", "ALLOW_LIVE_DB_VOICE_TESTS"),
        ("MEDIA_TEST_DATABASE_URL", "db_media", "ALLOW_LIVE_DB_MEDIA_TESTS"),
        ("LLM_TEST_DATABASE_URL", "db_llm", "ALLOW_LIVE_DB_LLM_TESTS"),
    ]:
        monkeypatch.setenv(
            other_env,
            f"postgresql+asyncpg://postgres:postgres@localhost:5433/{other_db}_test_x",
        )
        monkeypatch.delenv(other_allow, raising=False)

    monkeypatch.setenv(
        env_var,
        f"postgresql+asyncpg://postgres:postgres@localhost:5433/{live_db}",
    )
    monkeypatch.delenv(allow_env, raising=False)

    gen = mod.isolated_voice_test_databases.__wrapped__()
    with pytest.raises(RuntimeError, match=f"live {live_db}"):
        next(gen)
