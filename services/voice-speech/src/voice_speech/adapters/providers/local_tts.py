"""Local / self-hosted TTS provider adapter."""

from __future__ import annotations

import httpx

from voice_speech.adapters.providers._http_tts import post_tts_synthesize
from voice_speech.ports.providers import ProviderTtsOutput


class LocalTtsProvider:
    """HTTP adapter for self-hosted TTS API."""

    provider_id: str = "local_tts"

    def __init__(
        self,
        *,
        base_url: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    async def synthesize(
        self,
        text: str,
        *,
        language: str,
        voice_id: str | None,
        speaking_pace: float,
        timeout_sec: float,
    ) -> ProviderTtsOutput:
        return await post_tts_synthesize(
            base_url=self._base_url,
            error_prefix="LOCAL",
            vendor_label="Local",
            text=text,
            language=language,
            voice_id=voice_id,
            speaking_pace=speaking_pace,
            timeout_sec=timeout_sec,
            api_key=None,
            client=self._client,
        )
