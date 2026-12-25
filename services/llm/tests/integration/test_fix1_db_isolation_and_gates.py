"""Integration tests for Task 1.4-fix1: test-DB isolation & P2 quality gates."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
LLM_CONFTEST = REPO_ROOT / "services" / "llm" / "tests" / "integration" / "conftest.py"
EVAL_CONFTEST = (
    REPO_ROOT / "tools" / "eval-cli" / "tests" / "integration" / "conftest.py"
)


def _live_db_llm_url() -> str:
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/db_llm"


async def _snapshot_live_db_llm() -> tuple[
    list[tuple[str, str, str]],
    list[tuple[str, object]],
]:
    engine = create_async_engine(_live_db_llm_url(), pool_size=2)
    try:
        async with engine.connect() as conn:
            keys_rows = (
                await conn.execute(
                    text(
                        "SELECT provider_name, key_fingerprint, status "
                        "FROM llm_provider_keys ORDER BY provider_name"
                    )
                )
            ).all()
            cfg_rows = (
                await conn.execute(
                    text("SELECT key, value_json FROM service_config ORDER BY key")
                )
            ).all()
            return (
                [(str(r[0]), str(r[1]), str(r[2])) for r in keys_rows],
                [(str(r[0]), r[1]) for r in cfg_rows],
            )
    finally:
        await engine.dispose()


async def test_1_4_fix1_1_conftest_isolates_test_db_from_live_db_llm() -> None:
    """1.4-fix1#1: P2 integration conftest isolates DB and never mutates live db_llm."""
    # Guard: fail cleanly before touching Postgres if conftest fixtures do not exist yet
    assert LLM_CONFTEST.is_file(), f"Missing test-DB isolation fixture: {LLM_CONFTEST}"
    assert EVAL_CONFTEST.is_file(), (
        f"Missing test-DB isolation fixture: {EVAL_CONFTEST}"
    )

    # Current session's LLM_TEST_DATABASE_URL must never target live /db_llm
    active_test_url = os.environ.get("LLM_TEST_DATABASE_URL", "")
    assert active_test_url != "", (
        "conftest.py must set LLM_TEST_DATABASE_URL to an isolated test DB"
    )
    assert not active_test_url.rstrip("/").endswith("/db_llm"), (
        f"LLM_TEST_DATABASE_URL must never point to live db_llm: {active_test_url}"
    )

    # Snapshot live db_llm (read-only) before running both integration suites with
    # LLM_TEST_DATABASE_URL unset in subprocess environment.
    before_keys, before_cfg = await _snapshot_live_db_llm()

    clean_env = {k: v for k, v in os.environ.items() if k != "LLM_TEST_DATABASE_URL"}
    clean_env["LLM_PROVIDER_MODE"] = "fake"

    res_llm = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "services/llm/tests/integration/test_postgres_llm_integration.py",
        ],
        cwd=REPO_ROOT,
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert res_llm.returncode == 0, (
        f"llm integration test failed with unset LLM_TEST_DATABASE_URL:\n"
        f"stdout:\n{res_llm.stdout}\nstderr:\n{res_llm.stderr}"
    )

    res_eval = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tools/eval-cli/tests/integration/test_eval_cli_llm_integration.py",
        ],
        cwd=REPO_ROOT,
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert res_eval.returncode == 0, (
        f"eval-cli integration test failed with unset LLM_TEST_DATABASE_URL:\n"
        f"stdout:\n{res_eval.stdout}\nstderr:\n{res_eval.stderr}"
    )

    after_keys, after_cfg = await _snapshot_live_db_llm()
    assert after_keys == before_keys, (
        f"Live db_llm.llm_provider_keys was mutated! "
        f"before={before_keys!r} after={after_keys!r}"
    )
    assert after_cfg == before_cfg, (
        f"Live db_llm.service_config was mutated! "
        f"before={before_cfg!r} after={after_cfg!r}"
    )


def test_1_4_fix1_8_p2_coverage_and_lock_gates(tmp_path: Path) -> None:
    """1.4-fix1#8: >=80% coverage on llm_service.domain+application & eval_cli."""
    llm_cov_json = tmp_path / "llm_cov.json"
    res_llm_cov = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=llm_service.domain",
            "--cov=llm_service.application",
            "--cov-fail-under=80",
            f"--cov-report=json:{llm_cov_json}",
            "services/llm/tests/unit",
            "services/llm/tests/contract",
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "LLM_PROVIDER_MODE": "fake"},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert res_llm_cov.returncode == 0, (
        f"llm coverage gate failed (rc={res_llm_cov.returncode}):\n"
        f"stdout:\n{res_llm_cov.stdout}\nstderr:\n{res_llm_cov.stderr}"
    )
    llm_report = json.loads(llm_cov_json.read_text(encoding="utf-8"))
    assert float(llm_report["totals"]["percent_covered"]) >= 80.0

    eval_cov_json = tmp_path / "eval_cov.json"
    res_eval_cov = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=eval_cli",
            "--cov-fail-under=80",
            f"--cov-report=json:{eval_cov_json}",
            "tools/eval-cli/tests/unit",
            "tools/eval-cli/tests/contract",
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "LLM_PROVIDER_MODE": "fake"},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert res_eval_cov.returncode == 0, (
        f"eval_cli coverage gate failed (rc={res_eval_cov.returncode}):\n"
        f"stdout:\n{res_eval_cov.stdout}\nstderr:\n{res_eval_cov.stderr}"
    )
    eval_report = json.loads(eval_cov_json.read_text(encoding="utf-8"))
    assert float(eval_report["totals"]["percent_covered"]) >= 80.0

    res_lock = subprocess.run(
        [sys.executable, ".agents/scripts/tests_lock.py", "check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert res_lock.returncode == 0, (
        f"tests_lock.py check failed:\n{res_lock.stdout}\n{res_lock.stderr}"
    )
