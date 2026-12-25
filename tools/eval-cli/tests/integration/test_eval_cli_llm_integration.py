"""Integration tests: eval-cli -> real llm FastAPI app + Postgres db_llm (1.4#8-#9)."""

from __future__ import annotations

import io
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from eval_cli.cli import run_cli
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
LLM_SERVICE_DIR = REPO_ROOT / "services" / "llm"


def _db_llm_url() -> str:
    if "LLM_TEST_DATABASE_URL" in os.environ:
        return os.environ["LLM_TEST_DATABASE_URL"]
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/db_llm"


def _run_llm_alembic_upgrade(database_url: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        [
            "uv",
            "run",
            "--directory",
            str(LLM_SERVICE_DIR),
            "alembic",
            "upgrade",
            "head",
        ],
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


async def test_1_4_8_eval_cli_offline_chain_budget_isolation_and_pii_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.4#8: eval-cli uses Offline chain (groq), Offline budget only, PII-zero."""
    db_url = _db_llm_url()
    _run_llm_alembic_upgrade(db_url)
    internal_key = "test-int-14-8"
    admin_key = "test-adm-14-8"
    monkeypatch.setenv("INTERNAL_API_KEY", internal_key)
    monkeypatch.setenv("ADMIN_API_KEY", admin_key)

    marker = "EVAL_MARKER_SECRET_148_JAIPUR"
    output_marker = "EVAL_OUTPUT_SECRET_148_PRIVATE"

    engine = create_async_engine(db_url, pool_size=6)
    try:
        await _truncate_llm_tables(engine)
        fernet_key = Fernet.generate_key().decode("utf-8")
        registry, adapters = _fake_registry()
        adapters[ProviderName.GROQ].enqueue(
            ProviderCallResponse(
                text=f"Warmth 5/5 ({output_marker})",
                input_tokens=200,
                output_tokens=80,
                cached_input_tokens=0,
            )
        )

        settings = LlmSettings(
            database_url=db_url,
            internal_api_key=internal_key,
            admin_api_key=admin_key,
            llm_key_encryption_key=fernet_key,
            llm_provider_mode="fake",
        )
        container = build_container(settings, provider_registry=registry)
        try:
            await seed_defaults(container)
            for pname, key_val in (
                (ProviderName.ANTHROPIC, "sk-ant-fake-1481"),
                (ProviderName.OPENAI, "sk-oai-fake-1482"),
                (ProviderName.GROQ, "sk-grq-fake-1483"),
                (ProviderName.CEREBRAS, "sk-cer-fake-1484"),
            ):
                await container.manage_keys_use_case.upsert_key(
                    UpsertProviderKeyCommand(
                        provider_name=pname,
                        api_key=key_val,
                        status=ProviderKeyStatus.ACTIVE,
                        operator_id="op_eval_int",
                    )
                )

            app = create_app(container)
            asgi_transport = httpx.ASGITransport(app=app)

            # Configure evaluation Live vs Offline chains + Live/Offline daily policies
            async with httpx.AsyncClient(
                transport=asgi_transport, base_url="http://llm-test"
            ) as admin_client:
                patch_resp = await admin_client.patch(
                    "/v1/admin/config",
                    headers={
                        "X-Admin-Api-Key": admin_key,
                        "X-Operator-Id": "op_eval_int",
                        "X-Trace-Id": "trc_14_8_patch",
                    },
                    json={
                        "task_profiles": [
                            {
                                "task_type": "evaluation",
                                "live_chain": [
                                    {
                                        "provider": "anthropic",
                                        "model": "claude-sonnet-4-5",
                                    },
                                    {"provider": "openai", "model": "gpt-4o"},
                                ],
                                "offline_chain": [
                                    {
                                        "provider": "groq",
                                        "model": "llama-3.3-70b-versatile",
                                    },
                                    {"provider": "cerebras", "model": "llama3.3-70b"},
                                ],
                            }
                        ],
                        "budget_policies": [
                            {
                                "scope_type": "execution_mode",
                                "scope_value": "Live",
                                "period_type": "daily",
                                "max_spend_usd_micros": 10_000_000,
                                "max_call_count": 100,
                                "is_enabled": True,
                            },
                            {
                                "scope_type": "execution_mode",
                                "scope_value": "Offline",
                                "period_type": "daily",
                                "max_spend_usd_micros": 10_000_000,
                                "max_call_count": 100,
                                "is_enabled": True,
                            },
                        ],
                    },
                )
                assert patch_resp.status_code == 200, patch_resp.text

            stdout = io.StringIO()
            stderr = io.StringIO()
            exit_code = await run_cli(
                [
                    "--llm-url",
                    "http://llm-test",
                    "--instructions",
                    f"Evaluate warmth for prompt {marker}.",
                    "--input",
                    f"Namaste {marker}, agla mahina shubh rahega.",
                ],
                env={"INTERNAL_API_KEY": internal_key},
                transport=asgi_transport,
                stdout=stdout,
                stderr=stderr,
            )
        finally:
            await container.close()

        assert exit_code == 0, f"stderr={stderr.getvalue()}"
        cli_output = json.loads(stdout.getvalue())
        assert cli_output["status"] == "Success"
        assert cli_output["result_text"]
        assert cli_output["estimated_cost_usd_micros"] > 0

        raw_out_lower = (stdout.getvalue() + "\n" + stderr.getvalue()).lower()
        for forbidden in (
            "groq",
            "anthropic",
            "openai",
            "cerebras",
            "llama-3.3-70b-versatile",
            "claude-sonnet-4-5",
            "sk-grq-fake-1483",
            internal_key.lower(),
        ):
            assert forbidden not in raw_out_lower

        assert len(adapters[ProviderName.GROQ].calls) == 1
        assert len(adapters[ProviderName.ANTHROPIC].calls) == 0

        async with engine.connect() as conn:
            log_rows = (
                (await conn.execute(text("SELECT * FROM llm_usage_logs")))
                .mappings()
                .all()
            )
            assert len(log_rows) == 1
            log_row = log_rows[0]
            assert log_row["task_type"] == "evaluation"
            assert log_row["execution_mode"] == "Offline"
            assert log_row["source_tag"] == "eval-cli"
            assert log_row["caller_service"] == "eval-cli"
            assert log_row["provider_used"] == "groq"
            row_blob = json.dumps(dict(log_row), default=str)
            assert marker not in row_blob
            assert output_marker not in row_blob

            counters = (
                (
                    await conn.execute(
                        text(
                            "SELECT p.scope_type, p.scope_value, p.period_type, "
                            "c.call_count, c.spend_usd_micros "
                            "FROM llm_budget_policies p "
                            "LEFT JOIN llm_budget_counters c "
                            "ON c.policy_id = p.policy_id "
                            "WHERE p.scope_type = 'execution_mode' "
                            "AND p.period_type = 'daily'"
                        )
                    )
                )
                .mappings()
                .all()
            )
            by_mode = {row["scope_value"]: row for row in counters}
            assert by_mode["Offline"]["call_count"] == 1
            assert (by_mode["Offline"]["spend_usd_micros"] or 0) > 0
            assert (by_mode["Live"]["call_count"] or 0) == 0
            assert (by_mode["Live"]["spend_usd_micros"] or 0) == 0
    finally:
        await engine.dispose()


async def test_1_4_9_eval_cli_respects_offline_kill_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.4#9: offline_mode_enabled=false -> 503 Service Disabled, 0 provider calls."""
    db_url = _db_llm_url()
    _run_llm_alembic_upgrade(db_url)
    internal_key = "test-int-14-9"
    admin_key = "test-adm-14-9"
    monkeypatch.setenv("INTERNAL_API_KEY", internal_key)
    monkeypatch.setenv("ADMIN_API_KEY", admin_key)

    engine = create_async_engine(db_url, pool_size=6)
    try:
        await _truncate_llm_tables(engine)
        fernet_key = Fernet.generate_key().decode("utf-8")
        registry, adapters = _fake_registry()
        settings = LlmSettings(
            database_url=db_url,
            internal_api_key=internal_key,
            admin_api_key=admin_key,
            llm_key_encryption_key=fernet_key,
            llm_provider_mode="fake",
        )
        container = build_container(settings, provider_registry=registry)
        try:
            await seed_defaults(container)
            await container.manage_keys_use_case.upsert_key(
                UpsertProviderKeyCommand(
                    provider_name=ProviderName.GROQ,
                    api_key="sk-grq-fake-1490",
                    status=ProviderKeyStatus.ACTIVE,
                    operator_id="op_eval_int",
                )
            )
            app = create_app(container)
            asgi_transport = httpx.ASGITransport(app=app)

            async with httpx.AsyncClient(
                transport=asgi_transport, base_url="http://llm-test"
            ) as admin_client:
                patch_resp = await admin_client.patch(
                    "/v1/admin/config",
                    headers={
                        "X-Admin-Api-Key": admin_key,
                        "X-Operator-Id": "op_eval_int",
                        "X-Trace-Id": "trc_14_9_patch",
                    },
                    json={"offline_mode_enabled": False},
                )
                assert patch_resp.status_code == 200, patch_resp.text

            stdout = io.StringIO()
            stderr = io.StringIO()
            exit_code = await run_cli(
                [
                    "--llm-url",
                    "http://llm-test",
                    "--instructions",
                    "Evaluate tone.",
                    "--input",
                    "Sample text.",
                ],
                env={"INTERNAL_API_KEY": internal_key},
                transport=asgi_transport,
                stdout=stdout,
                stderr=stderr,
            )
        finally:
            await container.close()

        assert exit_code == 1
        combined = stdout.getvalue() + "\n" + stderr.getvalue()
        assert "Service Disabled" in combined
        assert "Traceback" not in combined
        for pname, adapter in adapters.items():
            assert len(adapter.calls) == 0, (
                f"Expected 0 calls to {pname.value}, got {len(adapter.calls)}"
            )
    finally:
        await engine.dispose()
