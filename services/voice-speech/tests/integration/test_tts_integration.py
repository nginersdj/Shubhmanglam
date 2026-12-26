"""Integration tests for ffmpeg pause stitching, media-storage & llm (2.3b#15-17)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from media_storage.bootstrap import build_container as build_media_container
from media_storage.main import create_app as create_media_app
from media_storage.settings import MediaStorageSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from voice_speech.adapters.clients.fake_llm import FakeLlmClient
from voice_speech.adapters.clients.llm_client import HttpLlmClient
from voice_speech.adapters.clients.media_storage_client import HttpMediaStorageClient
from voice_speech.adapters.providers.audio_processor import FfmpegAudioProcessor
from voice_speech.adapters.providers.fake_tts import FakeTtsProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import build_container as build_voice_container
from voice_speech.main import create_app as create_voice_app
from voice_speech.ports.providers import ProviderTtsOutput
from voice_speech.settings import VoiceSpeechSettings

REPO_ROOT = Path(__file__).resolve().parents[4]
MEDIA_SERVICE_DIR = REPO_ROOT / "services" / "media-storage"
LLM_SERVICE_DIR = REPO_ROOT / "services" / "llm"
VOICE_SERVICE_DIR = REPO_ROOT / "services" / "voice-speech"


def _db_url(env_var: str, db_name: str) -> str:
    if env_var in os.environ:
        return os.environ[env_var]
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db_name}"


def _run_alembic(service_dir: Path, database_url: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        ["uv", "run", "--directory", str(service_dir), "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"alembic upgrade head failed for {service_dir.name}:\n"
        f"{result.stdout}\n{result.stderr}"
    )


def _make_wav(duration_sec: float = 0.5, freq: int = 440) -> bytes:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={duration_sec}",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "wav",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return result.stdout


def _probe_audio(audio_bytes: bytes) -> dict[str, Any]:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,channels,sample_rate",
            "-of",
            "json",
            "pipe:0",
        ],
        input=audio_bytes,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="ignore")
    parsed: dict[str, Any] = json.loads(result.stdout.decode("utf-8"))
    return parsed


def test_2_3b_15_ffmpeg_concat_with_pauses_produces_mono_ogg_opus() -> None:
    """2.3b#15: FfmpegAudioProcessor.concat_with_pauses emits mono OGG/Opus."""
    seg1 = _make_wav(0.5, 440)
    seg2 = _make_wav(0.5, 550)
    processor = FfmpegAudioProcessor()

    result = processor.concat_with_pauses([(seg1, 0.8), (seg2, 1.3)])
    assert result.mime_type == "audio/ogg; codecs=opus"
    assert len(result.audio_bytes) > 0

    probe = _probe_audio(result.audio_bytes)
    streams = probe.get("streams")
    assert isinstance(streams, list) and len(streams) == 1
    stream = streams[0]
    assert stream["codec_name"] == "opus"
    assert stream["channels"] == 1

    probed_dur = processor.probe_duration_sec(result.audio_bytes, result.mime_type)
    assert probed_dur is not None
    assert probed_dur >= 0.5 + 0.5 + 1.8


async def test_2_3b_16_tts_with_real_media_storage_ffmpeg_and_postgres(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#16: POST /v1/tts uploads OGG/Opus to media-storage & logs in db_voice."""
    media_db_url = _db_url("MEDIA_TEST_DATABASE_URL", "db_media")
    voice_db_url = _db_url("VOICE_TEST_DATABASE_URL", "db_voice")
    _run_alembic(MEDIA_SERVICE_DIR, media_db_url)
    _run_alembic(VOICE_SERVICE_DIR, voice_db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-p5-23b-key")

    media_engine = create_async_engine(media_db_url, pool_size=4)
    voice_engine = create_async_engine(voice_db_url, pool_size=4)
    try:
        async with media_engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE temp_access_links, media_records, "
                    "idempotency_records, cleanup_runs RESTART IDENTITY CASCADE"
                )
            )
        async with voice_engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE stt_transcript_cache, stt_dedup_leases, "
                    "daily_voice_counters, voice_usage_logs, voice_provider_health "
                    "RESTART IDENTITY CASCADE"
                )
            )

        media_settings = MediaStorageSettings(
            database_url=media_db_url,
            media_storage_backend="local_volume",
            media_storage_root=str(tmp_path / "media_vol"),
            media_internal_base_url="http://media-storage:8007",
            internal_api_key="test-p5-23b-key",
            admin_api_key="test-admin-key",
        )
        media_container = build_media_container(media_settings)
        media_app = create_media_app(media_container, start_worker=False)

        async with media_app.router.lifespan_context(media_app):
            media_http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=media_app),
                base_url="http://media-storage:8007",
            )
            try:
                fake_tts = FakeTtsProvider(
                    "navana_tts",
                    default_output=ProviderTtsOutput(
                        audio_bytes=_make_wav(0.6, 440),
                        mime_type="audio/wav",
                        audio_duration_sec=0.6,
                    ),
                )
                voice_settings = VoiceSpeechSettings(
                    database_url=voice_db_url,
                    internal_api_key="test-p5-23b-key",
                    admin_api_key="test-admin-key",
                    navana_mode="fake",
                    bolna_mode="fake",
                    local_voice_mode="fake",
                )
                voice_container = build_voice_container(
                    voice_settings,
                    media_client=HttpMediaStorageClient(
                        base_url="http://media-storage:8007",
                        internal_api_key="test-p5-23b-key",
                        client=media_http,
                    ),
                    llm_client=FakeLlmClient(),
                    audio_processor=FfmpegAudioProcessor(),
                    provider_registry=ProviderRegistry(
                        tts_providers={"navana_tts": fake_tts}
                    ),
                )
                voice_app = create_voice_app(voice_container)

                async with (
                    voice_app.router.lifespan_context(voice_app),
                    httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=voice_app),
                        base_url="http://voice-speech:8002",
                    ) as voice_http,
                ):
                    resp = await voice_http.post(
                        "/v1/tts",
                        headers={
                            "X-Internal-Api-Key": "test-p5-23b-key",
                            "X-Caller-Service": "conversation-brain",
                            "X-Trace-Id": "trc_23b_16",
                        },
                        json={
                            "text": "Namaste Ramesh ji.",
                            "language": "english",
                            "priority": "paid",
                        },
                    )
                    assert resp.status_code == 200, resp.text
                    media_id = resp.json()["data"]["audio_media_id"]
                    assert media_id.startswith("med_")

                    # Fetch back via media-storage temp-link + internal download
                    tl = await media_http.post(
                        f"/v1/media/{media_id}/temp-link",
                        headers={
                            "X-Internal-Api-Key": "test-p5-23b-key",
                            "X-Caller-Service": "messaging-gateway",
                        },
                    )
                    assert tl.status_code == 200, tl.text
                    dl_url = tl.json()["data"]["download_url"]
                    dl = await media_http.get(
                        dl_url,
                        headers={
                            "X-Internal-Api-Key": "test-p5-23b-key",
                            "X-Caller-Service": "messaging-gateway",
                        },
                    )
                    assert dl.status_code == 200
                    probe = _probe_audio(dl.content)
                    assert probe["streams"][0]["codec_name"] == "opus"

                async with voice_engine.connect() as conn:
                    count = (
                        await conn.execute(
                            text(
                                "SELECT COUNT(*) FROM voice_usage_logs "
                                "WHERE operation = 'tts' AND trace_id = 'trc_23b_16'"
                            )
                        )
                    ).scalar_one()
                    assert count == 1
            finally:
                await media_http.aclose()
                if "voice_container" in locals() and voice_container.close_callback:
                    await voice_container.close_callback()
                if media_container.close_callback:
                    await media_container.close_callback()
    finally:
        await media_engine.dispose()
        await voice_engine.dispose()


async def test_2_3b_17_tts_with_real_llm_service_script_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#17: voice-speech calls real llm POST /v1/generate (script_rewrite)."""
    from llm_service.bootstrap import build_container as build_llm_container
    from llm_service.bootstrap import seed_defaults as seed_llm_defaults
    from llm_service.main import create_app as create_llm_app
    from llm_service.settings import LlmSettings

    llm_db_url = _db_url("LLM_TEST_DATABASE_URL", "db_llm")
    voice_db_url = _db_url("VOICE_TEST_DATABASE_URL", "db_voice")
    _run_alembic(LLM_SERVICE_DIR, llm_db_url)
    _run_alembic(VOICE_SERVICE_DIR, voice_db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-p5-p2-key")

    fernet_key = os.environ.get(
        "LLM_KEY_ENCRYPTION_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
    )
    llm_settings = LlmSettings(
        database_url=llm_db_url,
        internal_api_key="test-p5-p2-key",
        admin_api_key="test-admin-key",
        llm_key_encryption_key=fernet_key,
        llm_provider_mode="fake",
    )
    llm_container = build_llm_container(llm_settings)
    await seed_llm_defaults(llm_container)
    llm_app = create_llm_app(llm_container)

    # Snapshot and replace llm_provider_keys with dummy keys encrypted under fernet_key
    # so the test is self-contained without clobbering any prior db_llm rows.
    llm_engine = create_async_engine(llm_db_url, pool_size=2)
    prior_keys: list[dict[str, object]] = []
    try:
        from datetime import UTC, datetime

        from llm_service.adapters.db.models import ProviderKeyModel
        from llm_service.domain.entities import ProviderKeyStatus, ProviderName
        from llm_service.domain.rules import compute_key_fingerprint
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        async with llm_engine.begin() as conn:
            existing = (
                (
                    await conn.execute(
                        text(
                            "SELECT provider_name, encrypted_api_key, "
                            "key_fingerprint, status, rotated_at, "
                            "updated_by, updated_at FROM llm_provider_keys"
                        )
                    )
                )
                .mappings()
                .all()
            )
            prior_keys = [dict(row) for row in existing]
            now = datetime.now(UTC)
            dummy_raw = "sk-test-fake-key-23b17"
            dummy_rows = [
                {
                    "provider_name": provider.value,
                    "encrypted_api_key": llm_container.cipher.encrypt(dummy_raw),
                    "key_fingerprint": compute_key_fingerprint(dummy_raw),
                    "status": ProviderKeyStatus.ACTIVE.value,
                    "rotated_at": now,
                    "updated_by": "test_2_3b_17",
                    "updated_at": now,
                }
                for provider in ProviderName
            ]
            stmt = pg_insert(ProviderKeyModel).values(dummy_rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=["provider_name"],
                set_={
                    "encrypted_api_key": stmt.excluded.encrypted_api_key,
                    "key_fingerprint": stmt.excluded.key_fingerprint,
                    "status": stmt.excluded.status,
                    "rotated_at": stmt.excluded.rotated_at,
                    "updated_by": stmt.excluded.updated_by,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            await conn.execute(stmt)

        async with llm_app.router.lifespan_context(llm_app):
            llm_http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=llm_app),
                base_url="http://llm:8003",
            )
            try:
                voice_settings = VoiceSpeechSettings(
                    database_url=voice_db_url,
                    internal_api_key="test-p5-p2-key",
                    admin_api_key="test-admin-key",
                    navana_mode="fake",
                    bolna_mode="fake",
                    local_voice_mode="fake",
                )
                fake_tts = FakeTtsProvider(
                    "navana_tts",
                    default_output=ProviderTtsOutput(
                        audio_bytes=_make_wav(0.5, 440),
                        mime_type="audio/wav",
                        audio_duration_sec=0.5,
                    ),
                )
                from voice_speech.adapters.db.fake_uow import FakeMediaStorageClient

                voice_container = build_voice_container(
                    voice_settings,
                    media_client=FakeMediaStorageClient(),
                    llm_client=HttpLlmClient(
                        base_url="http://llm:8003",
                        internal_api_key="test-p5-p2-key",
                        client=llm_http,
                    ),
                    audio_processor=FfmpegAudioProcessor(),
                    provider_registry=ProviderRegistry(
                        tts_providers={"navana_tts": fake_tts}
                    ),
                )
                voice_app = create_voice_app(voice_container)

                async with (
                    voice_app.router.lifespan_context(voice_app),
                    httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=voice_app),
                        base_url="http://voice-speech:8002",
                    ) as voice_http,
                ):
                    resp = await voice_http.post(
                        "/v1/tts",
                        headers={
                            "X-Internal-Api-Key": "test-p5-p2-key",
                            "X-Caller-Service": "conversation-brain",
                            "X-Trace-Id": "trc_23b_17",
                        },
                        json={
                            "text": "Namaste Ramesh ji, aapki kundli dekhte hain.",
                            "language": "hinglish",
                        },
                    )
                    assert resp.status_code == 200, resp.text
                    assert resp.json()["status"] == "Success"
                    assert resp.json()["data"]["audio_media_id"].startswith("med_")
            finally:
                await llm_http.aclose()
                if "voice_container" in locals() and voice_container.close_callback:
                    await voice_container.close_callback()
                await llm_container.close()
    finally:
        async with llm_engine.begin() as conn:
            await conn.execute(text("DELETE FROM llm_provider_keys"))
            if prior_keys:
                await conn.execute(pg_insert(ProviderKeyModel).values(prior_keys))
        await llm_engine.dispose()
