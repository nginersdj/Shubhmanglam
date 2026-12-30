"""Contract tests for Task C2.4-fix1: .env.example and docker-compose.yml hygiene.

Covers approved cases:
- C2.4-fix1#6: STRICT_STAGE_TRANSITIONS in .env.example; right-sized API DB pool
  and retained worker pool/grace/depends_on in docker-compose.yml
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def _extract_service_block(compose_text: str, service_name: str) -> str:
    pattern = rf"(?ms)^  {re.escape(service_name)}:\n(.*?)(?=^  [a-zA-Z0-9_-]+:\n|\Z)"
    match = re.search(pattern, compose_text)
    assert match is not None, (
        f"Service {service_name!r} not found in docker-compose.yml"
    )
    return match.group(1)


def _extract_default_int(block: str, var_name: str) -> int:
    match = re.search(rf"{re.escape(var_name)}:\s*\$\{{[^}}]+:-(\d+)\}}", block)
    assert match is not None, f"Expected defaulted env var {var_name} in service block"
    return int(match.group(1))


def test_c2_4_fix1_6_env_example_and_compose_pool_hygiene() -> None:
    """Case C2.4-fix1#6: STRICT_STAGE_TRANSITIONS & right-sized API DB pool."""
    env_text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "STRICT_STAGE_TRANSITIONS" in env_text, (
        ".env.example must document STRICT_STAGE_TRANSITIONS"
    )

    compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    api_block = _extract_service_block(compose_text, "conversation-brain")
    worker_block = _extract_service_block(compose_text, "conversation-brain-worker")

    assert 'ENABLE_WORKERS: "false"' in api_block
    api_pool_size = _extract_default_int(api_block, "DB_POOL_SIZE")
    api_max_overflow = _extract_default_int(api_block, "DB_MAX_OVERFLOW")
    assert api_pool_size < 20, (
        f"API DB_POOL_SIZE default should be < 20, got {api_pool_size}"
    )
    assert api_max_overflow <= 5, (
        f"API DB_MAX_OVERFLOW default should be <= 5, got {api_max_overflow}"
    )

    assert "DB_POOL_SIZE: ${DB_POOL_SIZE:-20}" in worker_block
    assert "DB_MAX_OVERFLOW: ${DB_MAX_OVERFLOW:-10}" in worker_block
    assert "stop_grace_period: 40s" in worker_block
    assert "conversation-brain:" in worker_block
    assert "condition: service_healthy" in worker_block
