"""Bolna TTS provider adapter."""

from __future__ import annotations

import httpx

from voice_speech.adapters.providers._http_tts import post_tts_synthesize
from voice_speech.ports.providers import ProviderTtsOutput


class BolnaTtsProvider:
    """HTTP adapter for Bolna TTS API."""

    provider_id: str = "bolna_tts"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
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
            error_prefix="BOLNA",
            vendor_label="Bolna",
            text=text,
            language=language,
            voice_id=voice_id,
            speaking_pace=speaking_pace,
            timeout_sec=timeout_sec,
            api_key=self._api_key,
            client=self._client,
        )
