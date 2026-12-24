"""Integration tests for Task 0.1-fix1: CI Postgres startup enables standalone tests."""

from __future__ import annotations

import os
import re
import socket
import subprocess
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"

EXPECTED_DATABASES = (
    "db_gateway",
    "db_voice",
    "db_llm",
    "db_brain",
    "db_astrology",
    "db_orders",
    "db_media",
)

_DOCKER_COMPOSE_UP_RE = re.compile(
    r"\bdocker\s+compose\b[^\n]*\bup\b[^\n]*(?:-d\b|--detach\b)[^\n]*\bpostgres\b"
    r"|\bdocker\s+compose\b[^\n]*\bup\b[^\n]*\bpostgres\b[^\n]*(?:-d\b|--detach\b)"
)
_READINESS_WAIT_RE = re.compile(r"--wait\b|\bpg_isready\b|\bhealthy\b")


def _run(cmd: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _extract_ci_postgres_startup_command() -> str:
    assert CI_WORKFLOW_PATH.is_file(), f"Expected CI workflow at {CI_WORKFLOW_PATH}"
    parsed: object = yaml.safe_load(CI_WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict), "ci.yml must parse to a YAML mapping"

    jobs: Any = parsed.get("jobs")
    assert isinstance(jobs, dict) and jobs, "ci.yml must define at least one job"

    for job_cfg in jobs.values():
        if not isinstance(job_cfg, dict):
            continue
        steps = job_cfg.get("steps", [])
        if not isinstance(steps, list):
            continue
        make_test_idx: int | None = None
        for idx, step in enumerate(steps):
            if (
                isinstance(step, dict)
                and isinstance(step.get("run"), str)
                and "make test" in step["run"]
            ):
                make_test_idx = idx
                break
        if make_test_idx is None:
            continue
        for step in steps[:make_test_idx]:
            if not isinstance(step, dict):
                continue
            run_script = step.get("run")
            if (
                isinstance(run_script, str)
                and _DOCKER_COMPOSE_UP_RE.search(run_script)
                and _READINESS_WAIT_RE.search(run_script)
            ):
                return run_script

    raise AssertionError(
        "No Postgres Docker Compose startup step found before 'make test' in "
        ".github/workflows/ci.yml"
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


def test_infra_6b_ci_postgres_startup_runs_shared_integration_standalone() -> None:
    """infra#6b: CI Postgres startup boots Postgres 18 for standalone shared tests."""
    startup_cmd = _extract_ci_postgres_startup_command()

    stop = _run(["docker", "compose", "stop", "postgres"], timeout=60)
    assert stop.returncode == 0, (
        f"docker compose stop postgres failed (rc={stop.returncode}):\n"
        f"stdout: {stop.stdout}\nstderr: {stop.stderr}"
    )

    start = _run(["bash", "-euo", "pipefail", "-c", startup_cmd], timeout=120)
    assert start.returncode == 0, (
        f"CI Postgres startup command failed (rc={start.returncode}):\n"
        f"cmd: {startup_cmd!r}\nstdout: {start.stdout}\nstderr: {start.stderr}"
    )

    ps = _run(["docker", "compose", "ps", "-q", "postgres"], timeout=15)
    container_id = ps.stdout.strip()
    assert ps.returncode == 0 and container_id, "Postgres container is not running"

    inspect = _run(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", container_id],
        timeout=15,
    )
    assert inspect.returncode == 0 and inspect.stdout.strip() == "healthy", (
        f"Expected Postgres container health 'healthy', got {inspect.stdout.strip()!r}"
    )

    port = int(os.environ.get("POSTGRES_PORT", "5433"))
    with socket.create_connection(("127.0.0.1", port), timeout=5.0):
        pass

    version_num = int(_psql_query("postgres", "SHOW server_version_num;"))
    assert 180000 <= version_num < 190000, (
        f"Expected PostgreSQL 18.x (180000..189999), got {version_num}"
    )

    raw_dbs = _psql_query(
        "postgres",
        "SELECT datname FROM pg_database WHERE datistemplate = false;",
    )
    present_dbs = {line.strip() for line in raw_dbs.splitlines() if line.strip()}
    missing = set(EXPECTED_DATABASES) - present_dbs
    assert not missing, f"Missing expected logical databases: {sorted(missing)}"

    shared_integration = _run(
        ["uv", "run", "pytest", "libs/shared/tests/integration"],
        timeout=180,
    )
    assert shared_integration.returncode == 0, (
        "Standalone libs/shared/tests/integration failed "
        f"(rc={shared_integration.returncode}):\n"
        f"stdout:\n{shared_integration.stdout}\nstderr:\n{shared_integration.stderr}"
    )
