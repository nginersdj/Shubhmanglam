"""Local/self-hosted STT provider adapter."""

from __future__ import annotations

import httpx

from voice_speech.adapters.providers._http_stt import post_stt_transcribe
from voice_speech.ports.providers import ProviderSttOutput


class LocalSttProvider:
    """HTTP adapter for local/self-hosted STT server."""

    provider_id: str = "local_stt"

    def __init__(
        self,
        *,
        base_url: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    async def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str | None,
        noise_filter: bool,
        timeout_sec: float,
    ) -> ProviderSttOutput:
        return await post_stt_transcribe(
            base_url=self._base_url,
            error_prefix="LOCAL",
            vendor_label="Local",
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            language_hint=language_hint,
            noise_filter=noise_filter,
            timeout_sec=timeout_sec,
            api_key=None,
            client=self._client,
        )
