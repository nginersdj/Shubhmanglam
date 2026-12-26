"""Bolna STT provider adapter."""

from __future__ import annotations

import httpx

from voice_speech.adapters.providers._http_stt import post_stt_transcribe
from voice_speech.ports.providers import ProviderSttOutput


class BolnaSttProvider:
    """HTTP adapter for Bolna STT API."""

    provider_id: str = "bolna_stt"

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
            error_prefix="BOLNA",
            vendor_label="Bolna",
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            language_hint=language_hint,
            noise_filter=noise_filter,
            timeout_sec=timeout_sec,
            api_key=self._api_key,
            client=self._client,
        )
