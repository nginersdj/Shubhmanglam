"""Navana Bodhi STT provider adapter (POST https://stt.navana.ai/api/transcribe)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx

from voice_speech.ports.providers import ProviderSttOutput, SttProviderError


class NavanaSttProvider:
    """HTTP adapter for Navana Bodhi STT API."""

    provider_id: str = "navana_stt"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "hi-banking-v2-8khz",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._client = client

    async def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str | None,
        noise_filter: bool,
        timeout_sec: float,
    ) -> ProviderSttOutput:
        url = f"{self._base_url}/api/transcribe"
        headers = {"X-Api-Key": self._api_key}
        data: dict[str, str] = {
            "model": self._model,
            "transaction_id": str(uuid4()),
        }
        filename = "recording.wav" if "wav" in mime_type else "recording.ogg"
        files = {"audio_file": (filename, audio_bytes, mime_type)}

        try:
            if self._client is not None:
                resp = await self._client.post(
                    url,
                    headers=headers,
                    data=data,
                    files=files,
                    timeout=timeout_sec,
                )
            else:
                async with httpx.AsyncClient(timeout=timeout_sec) as owned_client:
                    resp = await owned_client.post(
                        url,
                        headers=headers,
                        data=data,
                        files=files,
                    )
        except httpx.HTTPError as exc:
            raise SttProviderError(
                "NAVANA_TRANSPORT_ERROR", type(exc).__name__
            ) from exc

        if resp.status_code != 200:
            raise SttProviderError(
                f"NAVANA_HTTP_{resp.status_code}",
                f"Navana STT failed with HTTP {resp.status_code}",
            )

        try:
            payload: dict[str, Any] = resp.json()
        except ValueError as exc:
            raise SttProviderError(
                "NAVANA_INVALID_JSON",
                "Invalid JSON from Navana STT",
            ) from exc

        transcript = payload.get("transcript")
        if not isinstance(transcript, str):
            transcript = payload.get("text")
        if not isinstance(transcript, str):
            raise SttProviderError(
                "NAVANA_INVALID_PAYLOAD",
                "Missing transcript/text in Navana STT response",
            )

        detected_language = payload.get("detected_language")
        if not isinstance(detected_language, str):
            detected_language = payload.get("language") or language_hint
        raw_dur = payload.get("audio_duration_sec")
        audio_duration_sec = (
            float(raw_dur) if isinstance(raw_dur, int | float) else None
        )
        return ProviderSttOutput(
            transcript=transcript,
            detected_language=(
                detected_language if isinstance(detected_language, str) else None
            ),
            audio_duration_sec=audio_duration_sec,
        )
