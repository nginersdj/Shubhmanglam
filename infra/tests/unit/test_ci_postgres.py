"""Unit tests for Task 0.1-fix1: Explicit Postgres 18 startup in GitHub Actions CI."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"

_DOCKER_COMPOSE_UP_RE = re.compile(
    r"\bdocker\s+compose\b[^\n]*\bup\b[^\n]*(?:-d\b|--detach\b)[^\n]*\bpostgres\b"
    r"|\bdocker\s+compose\b[^\n]*\bup\b[^\n]*\bpostgres\b[^\n]*(?:-d\b|--detach\b)"
)
_READINESS_WAIT_RE = re.compile(r"--wait\b|\bpg_isready\b|\bhealthy\b")


def _load_ci_workflow() -> dict[object, Any]:
    assert CI_WORKFLOW_PATH.is_file(), f"Expected CI workflow at {CI_WORKFLOW_PATH}"
    parsed: object = yaml.safe_load(CI_WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict), "ci.yml must parse to a YAML mapping"
    return parsed


def _is_postgres_compose_start_command(run_script: str) -> bool:
    return bool(
        _DOCKER_COMPOSE_UP_RE.search(run_script)
        and _READINESS_WAIT_RE.search(run_script)
    )


def test_infra_6_ci_starts_postgres_before_make_test() -> None:
    """infra#6: ci.yml starts Postgres via Docker Compose before make test."""
    workflow = _load_ci_workflow()

    # PyYAML 1.1 parses unquoted 'on:' as boolean True.
    triggers: object = workflow.get("on") if "on" in workflow else workflow.get(True)
    if isinstance(triggers, dict):
        trigger_names = set(triggers.keys())
    elif isinstance(triggers, list):
        trigger_names = set(triggers)
    else:
        trigger_names = set()

    assert "push" in trigger_names and "pull_request" in trigger_names, (
        f"ci.yml must trigger on both 'push' and 'pull_request', got {triggers!r}"
    )

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and jobs, "ci.yml must define at least one job"

    serialized = yaml.safe_dump(jobs)
    assert "3.13" in serialized, "ci.yml must configure Python 3.13"
    assert "uv" in serialized, "ci.yml must configure or use uv"

    all_run_scripts: list[str] = []
    make_test_jobs: list[tuple[str, dict[str, Any], int]] = []

    for job_name, job_cfg in jobs.items():
        if not isinstance(job_cfg, dict):
            continue
        steps = job_cfg.get("steps", [])
        if not isinstance(steps, list):
            continue
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            run_script = step.get("run")
            if isinstance(run_script, str):
                all_run_scripts.append(run_script)
                if "make test" in run_script:
                    make_test_jobs.append((str(job_name), job_cfg, idx))

    combined_runs = "\n".join(all_run_scripts)
    assert "make lint" in combined_runs, "ci.yml must execute 'make lint'"
    assert make_test_jobs, "ci.yml must have a job with a step executing 'make test'"

    for job_name, job_cfg, make_test_idx in make_test_jobs:
        job_services = job_cfg.get("services")
        if isinstance(job_services, dict):
            assert "postgres" not in job_services, (
                f"CI job {job_name!r} must not declare a conflicting "
                "'services.postgres' container; start Postgres via docker compose "
                "instead so port 5433 does not conflict with "
                "infra/tests/integration/test_infra_integration.py"
            )

        steps = job_cfg.get("steps", [])
        assert isinstance(steps, list)
        prior_runs = [
            step["run"]
            for step in steps[:make_test_idx]
            if isinstance(step, dict) and isinstance(step.get("run"), str)
        ]

        assert any(
            _is_postgres_compose_start_command(run_script) for run_script in prior_runs
        ), (
            f"CI job {job_name!r} must include a step BEFORE 'make test' that starts "
            "Postgres via 'docker compose up -d ... postgres' with '--wait' or an "
            f"explicit readiness wait; prior run steps were: {prior_runs!r}"
        )
