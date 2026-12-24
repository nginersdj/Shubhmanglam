"""Integration tests for Task 0.1: Workspace, Docker Compose & Postgres 18 Init."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

EXPECTED_DATABASES = (
    "db_gateway",
    "db_voice",
    "db_llm",
    "db_brain",
    "db_astrology",
    "db_orders",
    "db_media",
)


def _run(cmd: list[str], *, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _wait_for_postgres_healthy(*, timeout_seconds: int = 60) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        ps = _run(["docker", "compose", "ps", "-q", "postgres"], timeout=15)
        container_id = ps.stdout.strip()
        if ps.returncode == 0 and container_id:
            inspect = _run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{.State.Health.Status}}",
                    container_id,
                ],
                timeout=15,
            )
            last_status = inspect.stdout.strip() or inspect.stderr.strip()
            if inspect.returncode == 0 and last_status == "healthy":
                return
        time.sleep(1.0)
    raise AssertionError(
        f"Postgres container did not become healthy within {timeout_seconds}s "
        f"(last status: {last_status!r})"
    )


def _psql_query(database: str, sql: str) -> str:
    shell_cmd = f'psql -U "${{POSTGRES_USER:-postgres}}" -d "{database}" -tAc "{sql}"'
    result = _run(
        ["docker", "compose", "exec", "-T", "postgres", "sh", "-c", shell_cmd],
        timeout=30,
    )
    assert result.returncode == 0, (
        f"psql query on database {database!r} failed (rc={result.returncode}):\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    return result.stdout.strip()


def _assert_all_7_databases_accept_connections() -> None:
    raw_dbs = _psql_query(
        "postgres",
        "SELECT datname FROM pg_database WHERE datistemplate = false;",
    )
    present_dbs = {line.strip() for line in raw_dbs.splitlines() if line.strip()}
    missing = set(EXPECTED_DATABASES) - present_dbs
    assert not missing, (
        f"Missing expected logical databases: {sorted(missing)} "
        f"(found: {sorted(present_dbs)})"
    )

    for db_name in EXPECTED_DATABASES:
        value = _psql_query(db_name, "SELECT 1;")
        assert value == "1", (
            f"Expected 'SELECT 1;' on {db_name!r} to return '1', got {value!r}"
        )


def test_infra_1_postgres_18_all_7_logical_dbs() -> None:
    """infra#1: Postgres 18.x boots via docker compose with all 7 logical databases."""
    assert (REPO_ROOT / "docker-compose.yml").is_file(), "docker-compose.yml must exist"
    assert (REPO_ROOT / "infra" / "postgres" / "init-dbs.sql").is_file(), (
        "infra/postgres/init-dbs.sql must exist"
    )

    up = _run(["docker", "compose", "up", "-d", "postgres"], timeout=120)
    assert up.returncode == 0, (
        f"docker compose up -d postgres failed (rc={up.returncode}):\n"
        f"stdout: {up.stdout}\nstderr: {up.stderr}"
    )

    _wait_for_postgres_healthy(timeout_seconds=60)

    version_num_raw = _psql_query("postgres", "SHOW server_version_num;")
    version_num = int(version_num_raw)
    assert 180000 <= version_num < 190000, (
        f"Expected PostgreSQL 18.x (180000..189999), got {version_num}"
    )

    _assert_all_7_databases_accept_connections()


def test_infra_1b_postgres_restart_preserves_all_7_dbs() -> None:
    """infra#1b: docker compose restart postgres preserves all 7 logical databases."""
    assert (REPO_ROOT / "docker-compose.yml").is_file(), "docker-compose.yml must exist"

    up = _run(["docker", "compose", "up", "-d", "postgres"], timeout=120)
    assert up.returncode == 0, (
        f"docker compose up -d postgres failed (rc={up.returncode}):\n"
        f"stdout: {up.stdout}\nstderr: {up.stderr}"
    )
    _wait_for_postgres_healthy(timeout_seconds=60)

    restart = _run(["docker", "compose", "restart", "postgres"], timeout=120)
    assert restart.returncode == 0, (
        f"docker compose restart postgres failed (rc={restart.returncode}):\n"
        f"stdout: {restart.stdout}\nstderr: {restart.stderr}"
    )
    _wait_for_postgres_healthy(timeout_seconds=60)

    _assert_all_7_databases_accept_connections()


def test_infra_2_make_lint_passes() -> None:
    """infra#2: make lint exits 0 across ruff, mypy --strict, and import-linter."""
    assert (REPO_ROOT / "pyproject.toml").is_file(), "Root pyproject.toml must exist"
    assert (REPO_ROOT / "Makefile").is_file(), "Root Makefile must exist"

    result = _run(["make", "lint"], timeout=180)
    assert result.returncode == 0, (
        f"make lint failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
