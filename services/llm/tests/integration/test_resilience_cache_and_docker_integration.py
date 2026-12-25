"""Integration tests: HALF_OPEN lease, budgets, 24h cache & Docker (1.3b#17-#20)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from cryptography.fernet import Fernet
from llm_service.adapters.db.circuit_breaker_store import PostgresCircuitBreakerStore
from llm_service.adapters.db.fake_uow import FakeProviderRegistry
from llm_service.adapters.providers.fake_provider import FakeProviderAdapter
from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase
from llm_service.application.dto import UpsertProviderKeyCommand
from llm_service.bootstrap import build_container, seed_defaults
from llm_service.domain.entities import ProviderKeyStatus, ProviderName
from llm_service.domain.state_machine import CircuitBreakerState, CircuitState
from llm_service.main import create_app
from llm_service.ports.providers import ProviderCallResponse
from llm_service.settings import LlmSettings
from shared.kv_store import PostgresKeyValueStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_DIR = REPO_ROOT / "services" / "llm"


def _db_llm_url() -> str:
    if "LLM_TEST_DATABASE_URL" in os.environ:
        return os.environ["LLM_TEST_DATABASE_URL"]
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/db_llm"


def _run_alembic_upgrade(database_url: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        ["uv", "run", "--directory", str(SERVICE_DIR), "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"alembic upgrade head failed: {result.stdout}\n{result.stderr}"
    )


async def _truncate_llm_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE llm_budget_counters, llm_budget_policies, "
                "llm_usage_logs, llm_task_profiles, llm_provider_keys, "
                "kv_store, service_config RESTART IDENTITY CASCADE"
            )
        )


def _fake_registry() -> tuple[
    FakeProviderRegistry, dict[ProviderName, FakeProviderAdapter]
]:
    adapters: dict[ProviderName, FakeProviderAdapter] = {
        ProviderName.ANTHROPIC: FakeProviderAdapter(
            ProviderName.ANTHROPIC, supports_prompt_reuse=True
        ),
        ProviderName.OPENAI: FakeProviderAdapter(ProviderName.OPENAI),
        ProviderName.GEMINI: FakeProviderAdapter(ProviderName.GEMINI),
        ProviderName.GROQ: FakeProviderAdapter(
            ProviderName.GROQ, supports_thinking_control=False
        ),
        ProviderName.CEREBRAS: FakeProviderAdapter(
            ProviderName.CEREBRAS, supports_thinking_control=False
        ),
    }
    return FakeProviderRegistry(dict(adapters)), adapters


async def test_1_3b_17_postgres_atomic_half_open_lease_and_expiry_reclaim() -> None:
    """1.3b#17: Only 1 of 5 callers acquires HALF_OPEN lease; expired reclaimable."""
    db_url = _db_llm_url()
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, pool_size=8)
    try:
        await _truncate_llm_tables(engine)
        store = PostgresCircuitBreakerStore(engine)
        now = datetime.now(UTC)

        # Seed llm:cb:anthropic in OPEN state with open_until in the past
        await store.save_state(
            ProviderName.ANTHROPIC,
            CircuitBreakerState(
                state=CircuitState.OPEN,
                consecutive_failures=3,
                open_until=now - timedelta(seconds=5),
                probe_expires_at=None,
            ),
        )

        # 5 concurrent coroutines race to acquire OPEN -> HALF_OPEN lease
        results = await asyncio.gather(
            *(
                store.try_acquire_half_open_lease(
                    ProviderName.ANTHROPIC, now=now, lease_seconds=90
                )
                for _ in range(5)
            )
        )
        assert results.count(True) == 1
        assert results.count(False) == 4

        state_after = await store.get_state(ProviderName.ANTHROPIC)
        assert state_after.state == CircuitState.HALF_OPEN
        assert state_after.probe_expires_at is not None
        assert state_after.probe_expires_at > now

        # Expired HALF_OPEN probe lease can be reclaimed by a new caller
        await store.save_state(
            ProviderName.ANTHROPIC,
            CircuitBreakerState(
                state=CircuitState.HALF_OPEN,
                consecutive_failures=3,
                open_until=now - timedelta(seconds=120),
                probe_expires_at=now - timedelta(seconds=1),
            ),
        )
        reclaim_results = await asyncio.gather(
            *(
                store.try_acquire_half_open_lease(
                    ProviderName.ANTHROPIC, now=now, lease_seconds=90
                )
                for _ in range(3)
            )
        )
        assert reclaim_results.count(True) == 1
        assert reclaim_results.count(False) == 2
    finally:
        await engine.dispose()


async def test_1_3b_18_postgres_concurrent_budget_call_cap_zero_overshoot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#18: 6 concurrent calls vs max_call_count=3 -> 3x200, 3x429, 0 overshoot."""
    db_url = _db_llm_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-int-13b-18")
    monkeypatch.setenv("ADMIN_API_KEY", "test-adm-13b-18")

    engine = create_async_engine(db_url, pool_size=10)
    try:
        await _truncate_llm_tables(engine)
        fernet_key = Fernet.generate_key().decode("utf-8")
        registry, _ = _fake_registry()
        settings = LlmSettings(
            database_url=db_url,
            internal_api_key="test-int-13b-18",
            admin_api_key="test-adm-13b-18",
            llm_key_encryption_key=fernet_key,
            llm_provider_mode="fake",
        )
        container = build_container(settings, provider_registry=registry)
        try:
            await seed_defaults(container)
            await container.manage_keys_use_case.upsert_key(
                UpsertProviderKeyCommand(
                    provider_name=ProviderName.ANTHROPIC,
                    api_key="sk-ant-concurrency-1800",
                    status=ProviderKeyStatus.ACTIVE,
                    operator_id="op_int",
                )
            )

            # Set daily global/* policy max_call_count = 3
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE llm_budget_policies "
                        "SET max_call_count = 3, max_spend_usd_micros = NULL "
                        "WHERE scope_type = 'global' AND scope_value = '*' "
                        "AND period_type = 'daily'"
                    )
                )

            app = create_app(container)
            hdrs = {
                "X-Internal-Api-Key": "test-int-13b-18",
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_int_13b_18",
            }
            payload = {
                "task_type": "chat",
                "instructions": "Greet.",
                "inputs": [{"role": "user", "content": "Namaste"}],
            }

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                responses = await asyncio.gather(
                    *(
                        client.post("/v1/generate", headers=hdrs, json=payload)
                        for _ in range(6)
                    )
                )
        finally:
            await container.close()

        codes = [r.status_code for r in responses]
        assert codes.count(200) == 3, f"Expected 3x200, got {codes}"
        assert codes.count(429) == 3, f"Expected 3x429, got {codes}"
        for r in responses:
            if r.status_code == 429:
                assert r.json()["status"] == "Budget Exceeded"

        async with engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            "SELECT c.call_count, c.hard_stop_alerted_at "
                            "FROM llm_budget_counters c "
                            "JOIN llm_budget_policies p ON p.policy_id = c.policy_id "
                            "WHERE p.scope_type = 'global' AND p.scope_value = '*' "
                            "AND p.period_type = 'daily'"
                        )
                    )
                )
                .mappings()
                .one()
            )
            assert row["call_count"] == 3
            assert row["hard_stop_alerted_at"] is not None
    finally:
        await engine.dispose()


async def test_1_3b_19_postgres_24h_cache_restart_cleanup_and_admin_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#19: Cache survives fresh app; cleanup prunes expired; metrics PII-safe."""
    db_url = _db_llm_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-int-13b-19")
    monkeypatch.setenv("ADMIN_API_KEY", "test-adm-13b-19")

    engine = create_async_engine(db_url, pool_size=8)
    try:
        await _truncate_llm_tables(engine)
        fernet_key = Fernet.generate_key().decode("utf-8")
        sensitive_prompt = "SENSITIVE_REWRITE_PROMPT_1994"
        sensitive_output = "SENSITIVE_REWRITE_OUTPUT_DEVANAGARI"

        settings = LlmSettings(
            database_url=db_url,
            internal_api_key="test-int-13b-19",
            admin_api_key="test-adm-13b-19",
            llm_key_encryption_key=fernet_key,
            llm_provider_mode="fake",
        )
        req_payload = {
            "task_type": "script_rewrite",
            "instructions": f"Rewrite Hinglish {sensitive_prompt}",
            "inputs": [{"role": "user", "content": "Aapka din shubh ho"}],
            "allow_response_caching": True,
        }
        int_hdrs = {
            "X-Internal-Api-Key": "test-int-13b-19",
            "X-Caller-Service": "voice-speech",
            "X-Trace-Id": "trc_int_13b_19",
        }
        adm_hdrs = {
            "X-Admin-Api-Key": "test-adm-13b-19",
            "X-Operator-Id": "ops-int",
            "X-Trace-Id": "trc_int_13b_19_adm",
        }

        # (a) First container writes 24h cache entry
        reg1, adapters1 = _fake_registry()
        adapters1[ProviderName.OPENAI].enqueue(
            ProviderCallResponse(
                text=sensitive_output,
                input_tokens=120,
                cached_input_tokens=0,
                output_tokens=30,
            )
        )
        c1 = build_container(settings, provider_registry=reg1)
        try:
            await seed_defaults(c1)
            await c1.manage_keys_use_case.upsert_key(
                UpsertProviderKeyCommand(
                    provider_name=ProviderName.OPENAI,
                    api_key="sk-oai-cache-1900",
                    status=ProviderKeyStatus.ACTIVE,
                    operator_id="op_int",
                )
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(c1)),
                base_url="http://test",
            ) as client1:
                r1 = await client1.post(
                    "/v1/generate", headers=int_hdrs, json=req_payload
                )
                assert r1.status_code == 200
                assert r1.json()["data"]["from_cache"] is False
        finally:
            await c1.close()

        # Fresh container repeats same call -> Postgres cache hit, 0 provider calls
        reg2, adapters2 = _fake_registry()
        c2 = build_container(settings, provider_registry=reg2)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(c2)),
                base_url="http://test",
            ) as client2:
                r2 = await client2.post(
                    "/v1/generate", headers=int_hdrs, json=req_payload
                )
                assert r2.status_code == 200
                b2 = r2.json()
                assert b2["status"] == "Success"
                assert b2["data"]["from_cache"] is True
                assert b2["data"]["estimated_cost_usd_micros"] == 0
                assert b2["data"]["result_text"] == sensitive_output
                assert len(adapters2[ProviderName.OPENAI].calls) == 0

                # (b) Insert expired cache + non-expiring cb row -> run cleanup
                kv_store = PostgresKeyValueStore(engine)
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO kv_store "
                            "(key, value_json, expires_at, updated_at) "
                            "VALUES "
                            "(:k1, CAST(:v1 AS jsonb), "
                            "now() - interval '10 minutes', now()), "
                            "(:k2, CAST(:v2 AS jsonb), NULL, now()) "
                            "ON CONFLICT (key) DO UPDATE SET "
                            "value_json = EXCLUDED.value_json, "
                            "expires_at = EXCLUDED.expires_at, "
                            "updated_at = EXCLUDED.updated_at"
                        ),
                        {
                            "k1": "llm:cache:expired",
                            "v1": '{"expired": true}',
                            "k2": "llm:cb:anthropic",
                            "v2": '{"state": "CLOSED", "consecutive_failures": 0}',
                        },
                    )

                cleanup_uc = CacheCleanupUseCase(kv_store)
                deleted = await cleanup_uc.execute()
                assert deleted == 1
                assert await kv_store.get("llm:cache:expired") is None
                assert await kv_store.get("llm:cb:anthropic") is not None

                # Live cache entry still exists
                async with engine.connect() as conn:
                    live_cache_count = (
                        await conn.execute(
                            text(
                                "SELECT count(*) FROM kv_store "
                                "WHERE key LIKE 'llm:cache:%'"
                            )
                        )
                    ).scalar_one()
                    assert live_cache_count == 1

                # (c) GET /v1/admin/metrics returns aggregates with zero raw text
                r_metrics = await client2.get(
                    "/v1/admin/metrics?window_hours=24",
                    headers=adm_hdrs,
                )
                assert r_metrics.status_code == 200
                m_data = r_metrics.json()["data"]
                assert m_data["total_calls"] == 2
                assert m_data["cache_hit_rate"] == pytest.approx(0.5)
                assert "anthropic" in m_data["circuit_breakers"]
                assert sensitive_prompt not in r_metrics.text
                assert sensitive_output not in r_metrics.text
        finally:
            await c2.close()
    finally:
        await engine.dispose()


def test_1_3b_20_docker_compose_and_dockerfile_wiring() -> None:
    """1.3b#20: docker-compose defines llm:8003; Dockerfile runs alembic + uvicorn."""
    compose_path = REPO_ROOT / "docker-compose.yml"
    dockerfile_path = SERVICE_DIR / "Dockerfile"

    assert compose_path.is_file(), "Root docker-compose.yml must exist"
    assert dockerfile_path.is_file(), "services/llm/Dockerfile must exist"

    compose: dict[str, Any] = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose.get("services", {})
    assert "llm" in services, "docker-compose.yml must define 'llm' service"

    llm_svc = services["llm"]
    ports_str = " ".join(str(p) for p in llm_svc.get("ports", []))
    assert "8003" in ports_str, f"llm service must expose port 8003, got {ports_str!r}"

    depends_on = llm_svc.get("depends_on", {})
    assert "postgres" in depends_on
    if isinstance(depends_on, dict):
        assert depends_on["postgres"].get("condition") == "service_healthy"

    healthcheck = llm_svc.get("healthcheck", {})
    hc_test = (
        " ".join(healthcheck.get("test", []))
        if isinstance(healthcheck.get("test"), list)
        else str(healthcheck.get("test", ""))
    )
    assert "/healthz" in hc_test or "/readyz" in hc_test, (
        f"llm healthcheck must probe /healthz or /readyz, got {hc_test!r}"
    )

    env_cfg = llm_svc.get("environment", {})
    env_keys = (
        set(env_cfg.keys())
        if isinstance(env_cfg, dict)
        else {item.split("=", 1)[0] for item in env_cfg}
    )
    for required_var in (
        "DATABASE_URL",
        "INTERNAL_API_KEY",
        "ADMIN_API_KEY",
        "LLM_KEY_ENCRYPTION_KEY",
    ):
        assert required_var in env_keys, (
            f"Missing {required_var} in llm compose environment"
        )

    dockerfile_text = dockerfile_path.read_text(encoding="utf-8")
    assert "uv" in dockerfile_text
    assert "alembic upgrade head" in dockerfile_text
    assert "uvicorn" in dockerfile_text
    assert "llm_service.main:app" in dockerfile_text
