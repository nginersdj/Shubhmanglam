"""Integration tests: Postgres 18 (db_llm), Alembic, seed & generation (1.3a#18-19)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from llm_service.adapters.db.fake_uow import FakeProviderRegistry
from llm_service.adapters.providers.fake_provider import FakeProviderAdapter
from llm_service.application.dto import UpsertProviderKeyCommand
from llm_service.bootstrap import build_container, seed_defaults
from llm_service.domain.entities import ProviderKeyStatus, ProviderName
from llm_service.main import create_app
from llm_service.ports.providers import ProviderCallResponse
from llm_service.settings import LlmSettings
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


def _run_alembic(database_url: str, *args: str) -> None:
    alembic_ini = SERVICE_DIR / "alembic.ini"
    assert alembic_ini.is_file(), f"Missing {alembic_ini}"
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        ["uv", "run", "--directory", str(SERVICE_DIR), "alembic", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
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


async def test_1_3a_18_alembic_schema_roundtrip_and_idempotent_seed() -> None:
    """1.3a#18: Alembic upgrade/downgrade/upgrade & idempotent startup seed."""
    db_url = _db_llm_url()
    _run_alembic(db_url, "upgrade", "head")
    _run_alembic(db_url, "downgrade", "base")
    _run_alembic(db_url, "upgrade", "head")

    engine = create_async_engine(db_url, pool_size=4)
    try:
        async with engine.connect() as conn:
            tables_res = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            tables = {row[0] for row in tables_res.all()}
            expected_tables = {
                "llm_provider_keys",
                "llm_task_profiles",
                "llm_budget_policies",
                "llm_budget_counters",
                "llm_usage_logs",
                "kv_store",
                "service_config",
            }
            assert expected_tables.issubset(tables), (
                f"Missing tables: {expected_tables - tables}"
            )

            idx_res = await conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
            indexes = {row[0] for row in idx_res.all()}
            assert "uq_budget_policy_scope_period" in indexes

        await _truncate_llm_tables(engine)

        fernet_key = Fernet.generate_key().decode("utf-8")
        seed_anthropic_secret = "sk-ant-seed-secret-1234"
        settings = LlmSettings(
            database_url=db_url,
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
            llm_key_encryption_key=fernet_key,
            anthropic_api_key=seed_anthropic_secret,
            llm_provider_mode="fake",
        )
        container = build_container(settings)
        try:
            # Run startup seed twice to verify idempotency
            await seed_defaults(container)
            await seed_defaults(container)
        finally:
            await container.close()

        async with engine.connect() as conn:
            profiles_count = (
                await conn.execute(text("SELECT count(*) FROM llm_task_profiles"))
            ).scalar_one()
            assert profiles_count == 11

            policies_count = (
                await conn.execute(text("SELECT count(*) FROM llm_budget_policies"))
            ).scalar_one()
            assert policies_count == 4

            pricing_row = (
                await conn.execute(
                    text(
                        "SELECT value_json FROM service_config "
                        "WHERE key = 'model_pricing_usd_per_1m_tokens'"
                    )
                )
            ).scalar_one_or_none()
            assert isinstance(pricing_row, dict)
            assert "anthropic/claude-sonnet-4-5" in pricing_row

            key_row = (
                (
                    await conn.execute(
                        text(
                            "SELECT encrypted_api_key, key_fingerprint, status "
                            "FROM llm_provider_keys WHERE provider_name = 'anthropic'"
                        )
                    )
                )
                .mappings()
                .one()
            )
            assert key_row["status"] == "active"
            assert key_row["key_fingerprint"] == "...1234"
            assert seed_anthropic_secret not in key_row["encrypted_api_key"]
    finally:
        await engine.dispose()


async def test_1_3a_19_postgres_manage_keys_and_end_to_end_generate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3a#19: Upsert keys + Live/Offline/long-instructions generate -> db_llm."""
    db_url = _db_llm_url()
    _run_alembic(db_url, "upgrade", "head")

    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_llm_tables(engine)

        fernet_key = Fernet.generate_key().decode("utf-8")
        ant_fake = FakeProviderAdapter(
            ProviderName.ANTHROPIC, supports_prompt_reuse=True
        )
        groq_fake = FakeProviderAdapter(
            ProviderName.GROQ, supports_thinking_control=False
        )
        registry = FakeProviderRegistry(
            {
                ProviderName.ANTHROPIC: ant_fake,
                ProviderName.OPENAI: FakeProviderAdapter(ProviderName.OPENAI),
                ProviderName.GEMINI: FakeProviderAdapter(ProviderName.GEMINI),
                ProviderName.GROQ: groq_fake,
                ProviderName.CEREBRAS: FakeProviderAdapter(ProviderName.CEREBRAS),
            }
        )

        settings = LlmSettings(
            database_url=db_url,
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
            llm_key_encryption_key=fernet_key,
            llm_provider_mode="fake",
        )
        container = build_container(settings, provider_registry=registry)
        try:
            await seed_defaults(container)

            secret_ant = "sk-ant-integration-9001"
            secret_groq = "sk-grq-integration-9002"
            await container.manage_keys_use_case.upsert_key(
                UpsertProviderKeyCommand(
                    provider_name=ProviderName.ANTHROPIC,
                    api_key=secret_ant,
                    status=ProviderKeyStatus.ACTIVE,
                    operator_id="op_int",
                )
            )
            await container.manage_keys_use_case.upsert_key(
                UpsertProviderKeyCommand(
                    provider_name=ProviderName.GROQ,
                    api_key=secret_groq,
                    status=ProviderKeyStatus.ACTIVE,
                    operator_id="op_int",
                )
            )

            ant_fake.enqueue(
                ProviderCallResponse(
                    text="SECRET_OUT_CHAT_1",
                    input_tokens=200,
                    cached_input_tokens=0,
                    output_tokens=30,
                ),
                ProviderCallResponse(
                    text="SECRET_OUT_FREE_READING_3",
                    input_tokens=1500,
                    cached_input_tokens=1200,
                    output_tokens=400,
                ),
            )
            groq_fake.enqueue(
                ProviderCallResponse(
                    text="SECRET_OUT_EVAL_2",
                    input_tokens=500,
                    cached_input_tokens=0,
                    output_tokens=100,
                )
            )

            app = create_app(container)
            hdrs = {
                "X-Internal-Api-Key": "test-integration-key",
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_int_13a_19",
                "X-Turn-Id": "trn_int_13a_19",
            }
            sensitive_prompt = "SENSITIVE_PROMPT_BIRTH_1991_05_12"

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # 1. chat (Live)
                r1 = await client.post(
                    "/v1/generate",
                    headers=hdrs,
                    json={
                        "task_type": "chat",
                        "execution_mode": "Live",
                        "instructions": f"Pandit-ji chat {sensitive_prompt}",
                        "inputs": [{"role": "user", "content": "Namaste"}],
                    },
                )
                assert r1.status_code == 200
                assert r1.json()["status"] == "Success"

                # 2. evaluation (Offline)
                r2 = await client.post(
                    "/v1/generate",
                    headers=hdrs,
                    json={
                        "task_type": "evaluation",
                        "execution_mode": "Offline",
                        "instructions": f"Evaluate output {sensitive_prompt}",
                        "inputs": [{"role": "user", "content": "Grade this"}],
                    },
                )
                assert r2.status_code == 200
                assert r2.json()["status"] == "Success"

                # 3. free_reading (instructions >= 1024 chars)
                r3 = await client.post(
                    "/v1/generate",
                    headers=hdrs,
                    json={
                        "task_type": "free_reading",
                        "execution_mode": "Live",
                        "instructions": f"{sensitive_prompt} " + ("A" * 1100),
                        "inputs": [{"role": "user", "content": "Read my chart"}],
                    },
                )
                assert r3.status_code == 200
                assert r3.json()["status"] == "Success"
        finally:
            await container.close()

        # Verify persisted usage logs and zero PII / zero plaintext keys in db_llm
        async with engine.connect() as conn:
            logs = (
                (
                    await conn.execute(
                        text(
                            "SELECT log_id, task_type, execution_mode, "
                            "cached_input_tokens, "
                            "estimated_cost_usd_micros, status "
                            "FROM llm_usage_logs ORDER BY created_at ASC"
                        )
                    )
                )
                .mappings()
                .all()
            )
            assert len(logs) == 3
            for row in logs:
                assert str(row["log_id"]).startswith("llg_")
                assert row["status"] == "Success"
                assert isinstance(row["estimated_cost_usd_micros"], int)
                assert row["estimated_cost_usd_micros"] > 0

            by_task = {row["task_type"]: row for row in logs}
            assert by_task["chat"]["execution_mode"] == "Live"
            assert by_task["evaluation"]["execution_mode"] == "Offline"
            assert by_task["free_reading"]["execution_mode"] == "Live"
            assert by_task["free_reading"]["cached_input_tokens"] == 1200

            # Confirm zero raw prompt, output text, or plaintext keys in db_llm
            all_logs_text = str(logs)
            for forbidden in (
                sensitive_prompt,
                "SECRET_OUT_CHAT_1",
                "SECRET_OUT_EVAL_2",
                "SECRET_OUT_FREE_READING_3",
                secret_ant,
                secret_groq,
            ):
                assert forbidden not in all_logs_text

            keys_rows = (
                (
                    await conn.execute(
                        text("SELECT encrypted_api_key FROM llm_provider_keys")
                    )
                )
                .scalars()
                .all()
            )
            for enc_val in keys_rows:
                assert secret_ant not in enc_val
                assert secret_groq not in enc_val
    finally:
        await engine.dispose()
