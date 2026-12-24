"""Unit tests for Task 0.1: Workspace, Docker Compose & Postgres 18 Init."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]

REQUIRED_ENV_KEYS = (
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "INTERNAL_API_KEY",
    "ADMIN_API_KEY",
    "ALERT_WEBHOOK_URL",
    "LLM_KEY_ENCRYPTION_KEY",
)

FORBIDDEN_SECRET_PREFIXES = (
    "sk-",
    "AIza",
    "gsk_",
    "rzp_live_",
    "EAAG",
)


def _load_yaml_mapping(path: Path) -> dict[object, Any]:
    assert path.is_file(), f"Expected file does not exist: {path}"
    parsed: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict), f"{path.name} must parse to a YAML mapping"
    return parsed


def _parse_env_file(path: Path) -> dict[str, str]:
    assert path.is_file(), f"Expected file does not exist: {path}"
    env_vars: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        env_vars[key] = value
    return env_vars


def _parse_makefile_targets(path: Path) -> dict[str, list[str]]:
    assert path.is_file(), f"Expected file does not exist: {path}"
    targets: dict[str, list[str]] = {}
    current_target: str | None = None
    target_pattern = re.compile(r"^([A-Za-z0-9_.-]+)\s*:(?!=)")
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if raw_line.startswith("\t") and current_target is not None:
            targets[current_target].append(raw_line.lstrip("\t"))
            continue
        match = target_pattern.match(raw_line)
        if match:
            name = match.group(1)
            if name != ".PHONY":
                current_target = name
                targets.setdefault(name, [])
            else:
                current_target = None
        elif raw_line.strip() and not raw_line.lstrip().startswith("#"):
            current_target = None
    return targets


def test_infra_1c_docker_compose_postgres_and_volumes() -> None:
    """infra#1c: docker-compose.yml defines postgres:18-alpine and named volumes."""
    compose = _load_yaml_mapping(REPO_ROOT / "docker-compose.yml")

    services = compose.get("services")
    assert isinstance(services, dict), (
        "docker-compose.yml must define top-level 'services'"
    )
    postgres = services.get("postgres")
    assert isinstance(postgres, dict), (
        "docker-compose.yml must define 'services.postgres'"
    )

    image = postgres.get("image")
    assert image == "postgres:18-alpine", (
        f"Expected postgres image 'postgres:18-alpine', got {image!r}"
    )

    healthcheck = postgres.get("healthcheck")
    assert isinstance(healthcheck, dict) and healthcheck.get("test"), (
        "services.postgres must define a healthcheck with a 'test' command"
    )

    pg_volumes = postgres.get("volumes")
    assert isinstance(pg_volumes, list) and pg_volumes, (
        "services.postgres must mount volumes for data and init-dbs.sql"
    )

    top_volumes = compose.get("volumes")
    assert isinstance(top_volumes, dict), (
        "docker-compose.yml must declare top-level 'volumes'"
    )
    assert "media_data" in top_volumes, (
        "Top-level volumes must declare 'media_data' for /data/media"
    )

    init_sql_mounted = False
    pg_data_named_volume = False

    for entry in pg_volumes:
        source = ""
        target = ""
        if isinstance(entry, str):
            parts = entry.split(":")
            if len(parts) >= 2:
                source, target = parts[0], parts[1]
        elif isinstance(entry, dict):
            source = str(entry.get("source", ""))
            target = str(entry.get("target", ""))

        normalized_source = source.removeprefix("./")
        if normalized_source == "infra/postgres/init-dbs.sql" and target.startswith(
            "/docker-entrypoint-initdb.d/"
        ):
            init_sql_mounted = True

        if source in top_volumes and target.startswith("/var/lib/postgresql"):
            pg_data_named_volume = True

    assert init_sql_mounted, (
        "services.postgres must mount ./infra/postgres/init-dbs.sql "
        "into /docker-entrypoint-initdb.d/"
    )
    assert pg_data_named_volume, (
        "services.postgres must mount a declared top-level named volume "
        "at /var/lib/postgresql"
    )
    assert (REPO_ROOT / "infra" / "postgres" / "init-dbs.sql").is_file(), (
        "infra/postgres/init-dbs.sql must exist"
    )


def test_infra_3_pyproject_toml_workspace_and_tooling() -> None:
    """infra#3: Root pyproject.toml configures Python 3.13, uv, ruff, mypy, pytest."""
    pyproject_path = REPO_ROOT / "pyproject.toml"
    assert pyproject_path.is_file(), "Root pyproject.toml must exist"

    data: dict[str, Any] = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    project = data.get("project")
    assert isinstance(project, dict), "pyproject.toml must contain [project]"
    requires_python = str(project.get("requires-python", "")).replace(" ", "")
    assert ">=3.13" in requires_python and "<3.14" in requires_python, (
        f"requires-python must pin Python 3.13 (>=3.13,<3.14), got {requires_python!r}"
    )

    tool = data.get("tool")
    assert isinstance(tool, dict), "pyproject.toml must contain [tool]"

    uv_workspace = tool.get("uv", {}).get("workspace", {})
    members = uv_workspace.get("members", [])
    assert isinstance(members, list), "[tool.uv.workspace].members must be a list"
    for expected_member in ("libs/*", "services/*", "tools/*"):
        assert expected_member in members, (
            f"[tool.uv.workspace].members must include {expected_member!r}; "
            f"got {members!r}"
        )

    assert isinstance(tool.get("ruff"), dict), (
        "pyproject.toml must configure [tool.ruff]"
    )

    mypy_cfg = tool.get("mypy")
    assert isinstance(mypy_cfg, dict) and mypy_cfg.get("strict") is True, (
        "pyproject.toml must configure [tool.mypy] with strict = true"
    )

    assert isinstance(tool.get("importlinter"), dict), (
        "pyproject.toml must configure [tool.importlinter]"
    )

    pytest_opts = tool.get("pytest", {}).get("ini_options", {})
    has_auto_asyncio = (
        isinstance(pytest_opts, dict) and pytest_opts.get("asyncio_mode") == "auto"
    )
    assert has_auto_asyncio, (
        'pyproject.toml must configure [tool.pytest.ini_options] '
        'with asyncio_mode = "auto"'
    )


def test_infra_4_env_example_keys_and_no_live_secrets() -> None:
    """infra#4: .env.example documents baseline keys, empty webhook, no live secrets."""
    env_vars = _parse_env_file(REPO_ROOT / ".env.example")

    for key in REQUIRED_ENV_KEYS:
        assert key in env_vars, f".env.example must document required key {key!r}"

    mode_keys = [k for k in env_vars if k.endswith("_MODE")]
    assert mode_keys, ".env.example must document provider *_MODE toggles"
    for mode_key in mode_keys:
        assert env_vars[mode_key] in {"real", "fake"}, (
            f"{mode_key} must default to 'real' or 'fake', got {env_vars[mode_key]!r}"
        )

    webhook_url = env_vars["ALERT_WEBHOOK_URL"]
    assert webhook_url == "", (
        f"ALERT_WEBHOOK_URL must be empty by default, got {webhook_url!r}"
    )

    for key, value in env_vars.items():
        for prefix in FORBIDDEN_SECRET_PREFIXES:
            assert not value.startswith(prefix), (
                f".env.example key {key!r} must not use live secret prefix {prefix!r}"
            )


def test_infra_5_makefile_targets() -> None:
    """infra#5: Makefile defines up, down, lint, test, and migrate targets."""
    targets = _parse_makefile_targets(REPO_ROOT / "Makefile")

    for required in ("up", "down", "lint", "test", "migrate"):
        assert required in targets, f"Makefile must define target '{required}'"

    lint_recipe = "\n".join(targets["lint"])
    assert "ruff" in lint_recipe, "Makefile 'lint' target must invoke ruff"
    assert "mypy" in lint_recipe, "Makefile 'lint' target must invoke mypy"
    has_import_linter = any(
        token in lint_recipe
        for token in ("lint-imports", "import-linter", "importlinter")
    )
    assert has_import_linter, (
        "Makefile 'lint' target must invoke import-linter (lint-imports)"
    )

    test_recipe = "\n".join(targets["test"])
    assert "pytest" in test_recipe, "Makefile 'test' target must invoke pytest"


def test_infra_6_github_actions_ci_workflow() -> None:
    """infra#6: ci.yml runs make lint and make test on Python 3.13 + uv."""
    workflow = _load_yaml_mapping(REPO_ROOT / ".github" / "workflows" / "ci.yml")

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

    run_commands: list[str] = []
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            continue
        for step in steps:
            if isinstance(step, dict) and isinstance(step.get("run"), str):
                run_commands.append(step["run"])

    combined_runs = "\n".join(run_commands)
    assert "make lint" in combined_runs, "ci.yml must execute 'make lint'"
    assert "make test" in combined_runs, "ci.yml must execute 'make test'"
