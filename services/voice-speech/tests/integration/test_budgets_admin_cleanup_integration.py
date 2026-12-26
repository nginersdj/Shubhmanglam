"""Integration tests for concurrent TTS budget, persistence & cleanup (2.3c#14-16)."""

from __future__ import annotations

import asyncio
import importlib
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from voice_speech.adapters.clients.fake_llm import FakeLlmClient
from voice_speech.adapters.db.fake_uow import (
    FakeAudioProcessor,
    FakeMediaStorageClient,
)
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.fake_tts import FakeTtsProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import build_container
from voice_speech.main import create_app
from voice_speech.settings import VoiceSpeechSettings

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_DIR = REPO_ROOT / "services" / "voice-speech"


def _db_voice_url() -> str:
    if "VOICE_TEST_DATABASE_URL" in os.environ:
        return os.environ["VOICE_TEST_DATABASE_URL"]
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/db_voice"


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
        f"alembic upgrade head failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


async def _truncate_voice_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE stt_transcript_cache, stt_dedup_leases, "
                "daily_voice_counters, voice_usage_logs, voice_provider_health "
                "RESTART IDENTITY CASCADE"
            )
        )


def _internal_headers(trace_id: str) -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-integration-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }


def _admin_headers(operator_id: str = "ops_int") -> dict[str, str]:
    return {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": operator_id,
        "X-Trace-Id": "trc_int_admin",
    }


async def test_2_3c_14_concurrent_tts_budget_reservation_serializes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#14: 3 concurrent 500-char TTS calls, 1000-char cap -> 2x200, 1x429."""
    db_url = _db_voice_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    engine = create_async_engine(db_url, pool_size=8)
    try:
        await _truncate_voice_tables(engine)
        settings = VoiceSpeechSettings(
            database_url=db_url,
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
            navana_mode="fake",
            bolna_mode="fake",
            local_voice_mode="fake",
        )
        container = build_container(
            settings,
            media_client=FakeMediaStorageClient(),
            llm_client=FakeLlmClient(),
            audio_processor=FakeAudioProcessor(duration_sec=2.0),
            provider_registry=ProviderRegistry(
                stt_providers={"navana_stt": FakeSttProvider("navana_stt")},
                tts_providers={"navana_tts": FakeTtsProvider("navana_tts")},
            ),
        )
        app = create_app(container)

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            rp = await client.patch(
                "/v1/admin/config",
                headers=_admin_headers(),
                json={
                    "tts_daily_char_cap": 1000,
                    "tts_paid_reserve_pct": 0,
                    "tts_enabled": True,
                },
            )
            assert rp.status_code == 200

            payload = {
                "text": "a" * 500,
                "language": "hindi",
                "priority": "paid",
                "include_final_script": True,
            }
            responses = await asyncio.gather(
                client.post(
                    "/v1/tts",
                    headers=_internal_headers("trc_conc_1"),
                    json=payload,
                ),
                client.post(
                    "/v1/tts",
                    headers=_internal_headers("trc_conc_2"),
                    json=payload,
                ),
                client.post(
                    "/v1/tts",
                    headers=_internal_headers("trc_conc_3"),
                    json=payload,
                ),
            )

            statuses = sorted(r.status_code for r in responses)
            assert statuses == [200, 200, 429], f"Unexpected statuses: {statuses}"

            succeeded_len = sum(
                len(r.json()["data"]["final_spoken_script"])
                for r in responses
                if r.status_code == 200
            )
            async with engine.connect() as conn:
                total_used = (
                    await conn.execute(
                        text(
                            "SELECT COALESCE(SUM(tts_chars_used_total), 0) "
                            "FROM daily_voice_counters"
                        )
                    )
                ).scalar_one()
            assert int(total_used) == succeeded_len
            assert int(total_used) <= 1000
    finally:
        await engine.dispose()


async def test_2_3c_15_config_persona_and_health_survive_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#15: Config, default persona & provider health survive restart."""
    db_url = _db_voice_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_voice_tables(engine)
        settings = VoiceSpeechSettings(
            database_url=db_url,
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
            navana_mode="fake",
            bolna_mode="fake",
            local_voice_mode="fake",
        )

        # Instance 1: mutate config, switch default persona, mark navana_stt unhealthy
        app1 = create_app(settings=settings)
        async with (
            app1.router.lifespan_context(app1),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app1), base_url="http://test"
            ) as client,
        ):
            r_cfg = await client.patch(
                "/v1/admin/config",
                headers=_admin_headers("ops_restart"),
                json={
                    "tts_enabled": False,
                    "bypassed_providers": ["bolna_tts"],
                },
            )
            assert r_cfg.status_code == 200

            r_per = await client.put(
                "/v1/admin/personas",
                headers=_admin_headers("ops_restart"),
                json={
                    "persona_id": "pandit_ji_restart",
                    "display_name": "Pandit Restart",
                    "is_default": True,
                    "is_active": True,
                    "tone_description": "Calm",
                    "speaking_pace": 0.9,
                    "pause_timings_json": {"sentence_sec": 0.8},
                },
            )
            assert r_per.status_code == 200

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO voice_provider_health "
                    "(provider_id, operation, state, consecutive_failures, updated_at) "
                    "VALUES ('navana_stt', 'stt', 'unhealthy', 3, now()) "
                    "ON CONFLICT (provider_id) DO UPDATE "
                    "SET state='unhealthy', consecutive_failures=3, updated_at=now()"
                )
            )

        # Instance 2 (fresh app/store): verify all persisted state survives
        app2 = create_app(settings=settings)
        async with (
            app2.router.lifespan_context(app2),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app2), base_url="http://test"
            ) as client,
        ):
            cfg2 = (
                await client.get("/v1/admin/config", headers=_admin_headers())
            ).json()["data"]
            assert cfg2["tts_enabled"] is False
            assert cfg2["bypassed_providers"] == ["bolna_tts"]

            personas2 = (
                await client.get("/v1/admin/personas", headers=_admin_headers())
            ).json()["data"]
            defaults = [p for p in personas2 if p["is_default"]]
            assert len(defaults) == 1
            assert defaults[0]["persona_id"] == "pandit_ji_restart"

            metrics2 = (
                await client.get("/v1/admin/metrics", headers=_admin_headers())
            ).json()["data"]
            health_map = {p["provider_id"]: p for p in metrics2["provider_health"]}
            assert health_map["navana_stt"]["state"] == "unhealthy"
            assert health_map["navana_stt"]["consecutive_failures"] == 3
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE service_config, persona_profiles, "
                    "voice_provider_health RESTART IDENTITY CASCADE"
                )
            )
        await engine.dispose()


async def test_2_3c_16_daily_cleanup_worker_retention_and_idempotency() -> None:
    """2.3c#16: Cleanup deletes 31d cache, 91d logs, 366d counters; idempotent."""
    db_url = _db_voice_url()
    _run_alembic_upgrade(db_url)

    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_voice_tables(engine)
        now = datetime.now(UTC)
        old_cache = now - timedelta(days=31)
        fresh_cache = now - timedelta(days=1)
        old_log = now - timedelta(days=91)
        fresh_log = now - timedelta(days=10)
        old_date = (now - timedelta(days=366)).date()
        fresh_date = (now - timedelta(days=30)).date()

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO stt_transcript_cache "
                    "(audio_media_id, status, transcript, provider_id, "
                    "expires_at, created_at) "
                    "VALUES "
                    "('med_old', 'Success', 'old', 'navana_stt', :old_exp, :old_ts), "
                    "('med_fresh', 'Success', 'fresh', 'navana_stt', "
                    ":fresh_exp, :fresh_ts)"
                ),
                {
                    "old_exp": now - timedelta(days=1),
                    "old_ts": old_cache,
                    "fresh_exp": now + timedelta(days=29),
                    "fresh_ts": fresh_cache,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO voice_usage_logs "
                    "(log_id, operation, status, chars_billed, "
                    "estimated_cost_usd_micros, latency_ms, attempts_count, "
                    "from_cache, trace_id, created_at) "
                    "VALUES "
                    "('vlg_old', 'stt', 'Success', 0, 0, 100, 1, false, "
                    "'trc_old', :old_ts), "
                    "('vlg_fresh', 'stt', 'Success', 0, 0, 100, 1, false, "
                    "'trc_fresh', :fresh_ts)"
                ),
                {"old_ts": old_log, "fresh_ts": fresh_log},
            )
            await conn.execute(
                text(
                    "INSERT INTO daily_voice_counters "
                    "(ist_date, stt_seconds_used) "
                    "VALUES (:old_d, 10.0), (:fresh_d, 20.0)"
                ),
                {"old_d": old_date, "fresh_d": fresh_date},
            )

        worker_tasks = importlib.import_module("voice_speech.worker.tasks")
        first = await worker_tasks.run_daily_cleanup(engine, now=now)
        assert first["stt_cache_deleted"] == 1
        assert first["usage_logs_deleted"] == 1
        assert first["daily_counters_deleted"] == 1

        async with engine.connect() as conn:
            cache_ids = {
                r[0]
                for r in (
                    await conn.execute(
                        text("SELECT audio_media_id FROM stt_transcript_cache")
                    )
                ).all()
            }
            log_ids = {
                r[0]
                for r in (
                    await conn.execute(text("SELECT log_id FROM voice_usage_logs"))
                ).all()
            }
            dates = {
                r[0]
                for r in (
                    await conn.execute(
                        text("SELECT ist_date FROM daily_voice_counters")
                    )
                ).all()
            }
        assert cache_ids == {"med_fresh"}
        assert log_ids == {"vlg_fresh"}
        assert dates == {fresh_date}

        second = await worker_tasks.run_daily_cleanup(engine, now=now)
        assert second["stt_cache_deleted"] == 0
        assert second["usage_logs_deleted"] == 0
        assert second["daily_counters_deleted"] == 0
    finally:
        await engine.dispose()
