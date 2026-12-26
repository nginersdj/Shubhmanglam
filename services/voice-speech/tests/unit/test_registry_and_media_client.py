"""Unit tests for ProviderRegistry and HttpMediaStorageClient (2.3a#12)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from voice_speech.adapters.clients.media_storage_client import HttpMediaStorageClient
from voice_speech.adapters.providers.bolna_stt import BolnaSttProvider
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.local_stt import LocalSttProvider
from voice_speech.adapters.providers.navana_stt import NavanaSttProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.domain.errors import UnknownProviderError
from voice_speech.ports.clients import MediaStorageError
from voice_speech.settings import VoiceSpeechSettings


def test_2_3a_12a_provider_registry_modes_and_unknown_error() -> None:
    """2.3a#12(a): Register/resolve STT providers by mode; unknown raises cleanly."""
    fake_settings = VoiceSpeechSettings(
        navana_mode="fake",
        bolna_mode="fake",
        local_voice_mode="fake",
    )
    fake_reg = ProviderRegistry.from_settings(fake_settings)
    assert set(fake_reg.list_stt_ids()) >= {"navana_stt", "bolna_stt", "local_stt"}
    assert isinstance(fake_reg.get_stt("navana_stt"), FakeSttProvider)
    assert isinstance(fake_reg.get_stt("bolna_stt"), FakeSttProvider)
    assert isinstance(fake_reg.get_stt("local_stt"), FakeSttProvider)

    real_settings = VoiceSpeechSettings(
        navana_mode="real",
        navana_base_url="https://api.navana.ai",
        navana_api_key="test-navana-key",
        bolna_mode="real",
        bolna_base_url="https://api.bolna.ai",
        bolna_api_key="test-bolna-key",
        local_voice_mode="real",
        local_voice_base_url="http://local-stt:9000",
    )
    real_reg = ProviderRegistry.from_settings(real_settings)
    assert isinstance(real_reg.get_stt("navana_stt"), NavanaSttProvider)
    assert isinstance(real_reg.get_stt("bolna_stt"), BolnaSttProvider)
    assert isinstance(real_reg.get_stt("local_stt"), LocalSttProvider)

    # Custom registration works
    custom = FakeSttProvider("custom_stt")
    real_reg.register_stt(custom)
    assert real_reg.get_stt("custom_stt") is custom

    # Unknown provider raises clean domain error
    with pytest.raises(UnknownProviderError):
        real_reg.get_stt("nonexistent_stt")


async def test_2_3a_12b_http_media_storage_client_retry_fallback_and_stream_cap() -> (
    None
):
    """2.3a#12(b): Temp-link file_type fallback, 1 retry, early stream abort."""
    attempts: dict[str, int] = {"temp_link_retry": 0}
    chunks_yielded = 0

    class _OversizedStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            nonlocal chunks_yielded
            for _ in range(100):
                chunks_yielded += 1
                yield b"a" * 1024

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/media/med_with_type/temp-link":
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "temp_url": "http://media-storage:8007/v1/media/download/tok_1",
                        "file_type": "audio/ogg",
                    },
                    "error": None,
                    "trace_id": "trc_1",
                },
            )
        if path == "/v1/media/med_no_type/temp-link":
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "temp_url": "http://media-storage:8007/v1/media/download/tok_2",
                    },
                    "error": None,
                    "trace_id": "trc_2",
                },
            )
        if path == "/v1/media/med_retry/temp-link":
            attempts["temp_link_retry"] += 1
            if attempts["temp_link_retry"] == 1:
                return httpx.Response(
                    503,
                    json={
                        "schema_version": "1.0",
                        "status": "Storage Unavailable",
                        "data": None,
                        "error": {"code": "TEMP_ERR", "message": "transient"},
                        "trace_id": "trc_3",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "temp_url": "http://media-storage:8007/v1/media/download/tok_3",
                        "file_type": "audio/mpeg",
                    },
                    "error": None,
                    "trace_id": "trc_3",
                },
            )
        if path == "/v1/media/download/tok_oversized":
            return httpx.Response(200, stream=_OversizedStream())
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = HttpMediaStorageClient(
            base_url="http://media-storage:8007",
            internal_api_key="test-key",
            client=http_client,
        )

        # (1) file_type present
        info1 = await client.get_temp_link("med_with_type", trace_id="trc_1")
        assert info1.file_type == "audio/ogg"
        assert info1.temp_url.endswith("/tok_1")

        # (2) file_type absent -> fallback application/octet-stream
        info2 = await client.get_temp_link("med_no_type", trace_id="trc_2")
        assert info2.file_type == "application/octet-stream"

        # (3) 1 transient 503 retry succeeds
        info3 = await client.get_temp_link("med_retry", trace_id="trc_3")
        assert attempts["temp_link_retry"] == 2
        assert info3.file_type == "audio/mpeg"

        # (4) oversized download stream aborted early without reading full 100 KB
        data = await client.download_bytes(
            "http://media-storage:8007/v1/media/download/tok_oversized",
            max_bytes=4096,
            trace_id="trc_4",
        )
        assert len(data) > 4096
        assert chunks_yielded < 20  # Aborted early, never consumed all 100 chunks

        # Sanity: MediaStorageError is importable and typed
        assert issubclass(MediaStorageError, Exception)
