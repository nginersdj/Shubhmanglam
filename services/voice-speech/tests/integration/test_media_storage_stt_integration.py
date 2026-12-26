"""Integration: voice-speech <-> real media-storage (P1) + ffprobe (2.3a#17)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import httpx
import pytest
from media_storage.bootstrap import build_container as build_media_container
from media_storage.main import create_app as create_media_app
from media_storage.settings import MediaStorageSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from voice_speech.adapters.clients.media_storage_client import HttpMediaStorageClient
from voice_speech.adapters.providers.audio_processor import FfmpegAudioProcessor
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import build_container as build_voice_container
from voice_speech.main import create_app as create_voice_app
from voice_speech.ports.providers import ProviderSttOutput
from voice_speech.settings import VoiceSpeechSettings

REPO_ROOT = Path(__file__).resolve().parents[4]
MEDIA_SERVICE_DIR = REPO_ROOT / "services" / "media-storage"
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


def _make_real_ogg_opus(duration_sec: float = 2.0) -> bytes:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-c:a",
            "libopus",
            "-b:a",
            "24k",
            "-f",
            "ogg",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return result.stdout


async def test_2_3a_17_voice_speech_with_real_media_storage_and_ffprobe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#17: Upload OGG/Opus to media-storage -> STT 200; deleted -> 422."""
    media_db_url = _db_url("MEDIA_TEST_DATABASE_URL", "db_media")
    voice_db_url = _db_url("VOICE_TEST_DATABASE_URL", "db_voice")
    _run_alembic(MEDIA_SERVICE_DIR, media_db_url)
    _run_alembic(VOICE_SERVICE_DIR, voice_db_url)

    monkeypatch.setenv("INTERNAL_API_KEY", "test-p5-p1-key")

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
            internal_api_key="test-p5-p1-key",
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
                ogg_bytes = _make_real_ogg_opus(2.0)

                # Upload voice note #1 (active)
                up1 = await media_http.post(
                    "/v1/media",
                    headers={
                        "X-Internal-Api-Key": "test-p5-p1-key",
                        "X-Caller-Service": "messaging-gateway",
                        "X-Idempotency-Key": "idem-p5-17-a",
                    },
                    data={"category": "user_voice_notes", "file_type": "audio/ogg"},
                    files={"file": ("voice1.ogg", ogg_bytes, "audio/ogg")},
                )
                assert up1.status_code == 200, up1.text
                media_id_1 = up1.json()["data"]["media_id"]

                # Upload voice note #2 and immediately delete it
                up2 = await media_http.post(
                    "/v1/media",
                    headers={
                        "X-Internal-Api-Key": "test-p5-p1-key",
                        "X-Caller-Service": "messaging-gateway",
                        "X-Idempotency-Key": "idem-p5-17-b",
                    },
                    data={"category": "user_voice_notes", "file_type": "audio/ogg"},
                    files={"file": ("voice2.ogg", ogg_bytes, "audio/ogg")},
                )
                assert up2.status_code == 200, up2.text
                media_id_deleted = up2.json()["data"]["media_id"]

                del2 = await media_http.delete(
                    f"/v1/media/{media_id_deleted}",
                    headers={
                        "X-Internal-Api-Key": "test-p5-p1-key",
                        "X-Caller-Service": "messaging-gateway",
                        "X-Idempotency-Key": "idem-p5-17-del",
                    },
                )
                assert del2.status_code == 200, del2.text

                # Wire HttpMediaStorageClient -> media_app + real FfmpegAudioProcessor
                http_media_client = HttpMediaStorageClient(
                    base_url="http://media-storage:8007",
                    internal_api_key="test-p5-p1-key",
                    client=media_http,
                )
                fake_stt = FakeSttProvider(
                    "navana_stt",
                    default_output=ProviderSttOutput(
                        transcript="Namaste pandit ji",
                        detected_language="hinglish",
                    ),
                )
                voice_settings = VoiceSpeechSettings(
                    database_url=voice_db_url,
                    internal_api_key="test-p5-p1-key",
                    admin_api_key="test-admin-key",
                    navana_mode="fake",
                    bolna_mode="fake",
                    local_voice_mode="fake",
                )
                voice_container = build_voice_container(
                    voice_settings,
                    media_client=http_media_client,
                    audio_processor=FfmpegAudioProcessor(),
                    provider_registry=ProviderRegistry(
                        stt_providers={"navana_stt": fake_stt}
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
                    # (a) Active voice note -> 200 Success with real probed duration
                    r_ok = await voice_http.post(
                        "/v1/stt",
                        headers={
                            "X-Internal-Api-Key": "test-p5-p1-key",
                            "X-Caller-Service": "messaging-gateway",
                            "X-Trace-Id": "trc_p5_p1_a",
                        },
                        json={"audio_media_id": media_id_1},
                    )
                    assert r_ok.status_code == 200, r_ok.text
                    data = r_ok.json()["data"]
                    assert data["transcript"] == "Namaste pandit ji"
                    assert data["from_cache"] is False
                    assert 1.8 <= data["audio_duration_sec"] <= 2.2

                    # (b) Deleted voice note -> 422 Invalid Input / Limit Exceeded
                    r_del = await voice_http.post(
                        "/v1/stt",
                        headers={
                            "X-Internal-Api-Key": "test-p5-p1-key",
                            "X-Caller-Service": "messaging-gateway",
                            "X-Trace-Id": "trc_p5_p1_b",
                        },
                        json={"audio_media_id": media_id_deleted},
                    )
                    assert r_del.status_code == 422
                    assert r_del.json()["status"] == "Invalid Input / Limit Exceeded"
            finally:
                await media_http.aclose()
                if "voice_container" in locals() and voice_container.close_callback:
                    await voice_container.close_callback()
                if media_container.close_callback:
                    await media_container.close_callback()
    finally:
        await media_engine.dispose()
        await voice_engine.dispose()
