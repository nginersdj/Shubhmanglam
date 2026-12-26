"""Integration: Postgres db_voice schema, seed, health & leases (2.3a#15-16)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from voice_speech.adapters.db.fake_uow import (
    FakeAudioProcessor,
    FakeMediaStorageClient,
)
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import build_container
from voice_speech.main import create_app
from voice_speech.ports.providers import ProviderSttOutput, SttProviderError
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
    alembic_ini = SERVICE_DIR / "alembic.ini"
    assert alembic_ini.is_file(), f"Missing {alembic_ini}"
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


def _headers(trace_id: str = "trc_int_23a") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-integration-key",
        "X-Caller-Service": "messaging-gateway",
        "X-Trace-Id": trace_id,
    }


async def test_2_3a_15_postgres_schema_constraints_seed_and_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#15: 7 tables, uq_persona_single_default, idempotent seed & health."""
    db_url = _db_voice_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")

    engine = create_async_engine(db_url, pool_size=4)
    try:
        async with engine.connect() as conn:
            tables_res = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            tables = {row[0] for row in tables_res.all()}
            expected_tables = {
                "persona_profiles",
                "stt_transcript_cache",
                "stt_dedup_leases",
                "daily_voice_counters",
                "voice_usage_logs",
                "voice_provider_health",
                "service_config",
            }
            assert expected_tables.issubset(tables), (
                f"Missing tables: {expected_tables - tables}"
            )

        settings = VoiceSpeechSettings(
            database_url=db_url,
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
            navana_mode="fake",
            bolna_mode="fake",
            local_voice_mode="fake",
        )
        # Start lifespan twice to verify idempotent seed
        for _ in range(2):
            app = create_app(settings=settings)
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client,
            ):
                r_health = await client.get("/healthz")
                assert r_health.status_code == 200
                r_ready = await client.get("/readyz")
                assert r_ready.status_code == 200

        async with engine.connect() as conn:
            persona_row = (
                await conn.execute(
                    text(
                        "SELECT persona_id, is_default, speaking_pace "
                        "FROM persona_profiles WHERE persona_id = 'pandit_ji_v1'"
                    )
                )
            ).first()
            assert persona_row is not None
            assert persona_row.is_default is True
            assert Decimal(str(persona_row.speaking_pace)) == Decimal("0.85")

            cfg_rows = (
                await conn.execute(text("SELECT key FROM service_config"))
            ).all()
            cfg_keys = {r[0] for r in cfg_rows}
            assert {
                "stt_enabled",
                "supported_languages",
                "stt_max_file_bytes",
            }.issubset(cfg_keys)

        # Partial unique index uq_persona_single_default rejects 2nd is_default=TRUE
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO persona_profiles "
                        "(persona_id, display_name, is_default, is_active, "
                        "tone_description, "
                        "speaking_pace, pronunciation_dict_json, pause_timings_json, "
                        "language_rules_json, provider_voice_map_json, updated_by) "
                        "VALUES ('duplicate_default', 'Dup', TRUE, TRUE, 'calm', 0.85, "
                        "'{}'::jsonb, '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, 'test')"
                    )
                )
    finally:
        await engine.dispose()


async def test_2_3a_16_concurrent_stt_dedup_lease_takeover_and_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#16: 3 concurrent STT calls -> 1 provider call, 2 waiters, leases."""
    db_url = _db_voice_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")

    engine = create_async_engine(db_url, pool_size=6)
    try:
        await _truncate_voice_tables(engine)

        media_client = FakeMediaStorageClient()
        media_client.put("med_conc_1", b"OggS" + b"\x00" * 256)
        media_client.put("med_stale_1", b"OggS" + b"\x00" * 256)
        media_client.put("med_fail_1", b"OggS" + b"\x00" * 256)

        fake_stt = FakeSttProvider(
            "navana_stt",
            default_output=ProviderSttOutput(
                transcript="Concurrent voice note test",
                detected_language="hinglish",
                audio_duration_sec=10.0,
                estimated_cost_usd_micros=1667,
            ),
            delay_sec=0.3,
        )
        registry = ProviderRegistry(stt_providers={"navana_stt": fake_stt})
        audio_processor = FakeAudioProcessor(duration_sec=10.0)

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
            media_client=media_client,
            audio_processor=audio_processor,
            provider_registry=registry,
        )
        app = create_app(container)

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            # 1. Fire 3 concurrent requests for same uncached med_conc_1
            responses = await asyncio.gather(
                *[
                    client.post(
                        "/v1/stt",
                        headers=_headers(f"trc_conc_{i}"),
                        json={"audio_media_id": "med_conc_1"},
                    )
                    for i in range(3)
                ]
            )

            assert all(r.status_code == 200 for r in responses)
            bodies = [r.json() for r in responses]
            assert all(
                b["data"]["transcript"] == "Concurrent voice note test" for b in bodies
            )
            from_cache_flags = [b["data"]["from_cache"] for b in bodies]
            assert from_cache_flags.count(False) == 1
            assert from_cache_flags.count(True) == 2
            assert len(fake_stt.calls) == 1

            # Counter incremented once & lease row deleted
            async with engine.connect() as conn:
                secs = (
                    await conn.execute(
                        text("SELECT SUM(stt_seconds_used) FROM daily_voice_counters")
                    )
                ).scalar_one()
                assert Decimal(str(secs)) == Decimal("10.00")

                lease_cnt = (
                    await conn.execute(
                        text(
                            "SELECT COUNT(*) FROM stt_dedup_leases "
                            "WHERE audio_media_id = 'med_conc_1'"
                        )
                    )
                ).scalar_one()
                assert lease_cnt == 0

            # 2. Stale expired lease is taken over cleanly
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO stt_dedup_leases "
                        "(audio_media_id, holder_id, expires_at) "
                        "VALUES ('med_stale_1', 'dead_worker', :exp)"
                    ),
                    {"exp": datetime.now(UTC) - timedelta(seconds=30)},
                )
            fake_stt.delay_sec = 0.0
            r_stale = await client.post(
                "/v1/stt",
                headers=_headers("trc_stale"),
                json={"audio_media_id": "med_stale_1"},
            )
            assert r_stale.status_code == 200
            assert r_stale.json()["data"]["from_cache"] is False

            async with engine.connect() as conn:
                stale_cnt = (
                    await conn.execute(
                        text(
                            "SELECT COUNT(*) FROM stt_dedup_leases "
                            "WHERE audio_media_id = 'med_stale_1'"
                        )
                    )
                ).scalar_one()
                assert stale_cnt == 0

            # 3. Lease released when provider raises error
            await container.config_store.set(
                "stt_retry_window_sec", 1, updated_by="test"
            )
            fake_stt.enqueue(SttProviderError("VENDOR_500", "boom"))
            fake_stt.enqueue(SttProviderError("VENDOR_500", "boom"))
            fake_stt.enqueue(SttProviderError("VENDOR_500", "boom"))
            r_fail = await client.post(
                "/v1/stt",
                headers=_headers("trc_fail"),
                json={"audio_media_id": "med_fail_1"},
            )
            assert r_fail.status_code == 503
            async with engine.connect() as conn:
                fail_lease_cnt = (
                    await conn.execute(
                        text(
                            "SELECT COUNT(*) FROM stt_dedup_leases "
                            "WHERE audio_media_id = 'med_fail_1'"
                        )
                    )
                ).scalar_one()
                assert fail_lease_cnt == 0
    finally:
        if "container" in locals() and container.close_callback is not None:
            await container.close_callback()
        await engine.dispose()
