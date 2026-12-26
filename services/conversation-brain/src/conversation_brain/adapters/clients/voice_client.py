"""HTTP client adapter for voice-speech TTS API."""

from __future__ import annotations

from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import (
    build_correlation_headers,
    parse_envelope_error,
)


class HttpVoiceSpeechClient:
    """Async httpx client calling voice-speech /v1/tts."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http_client = http_client

    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "text": text,
            "language": language,
            "priority": priority,
            "turn_id": turn_id,
            "part_index": part_index,
        }
        if protected_terms is not None:
            body["protected_terms"] = list(protected_terms)

        try:
            response = await self._http_client.post(
                "/v1/tts",
                headers=build_correlation_headers(turn_id=turn_id),
                json=body,
            )
        except httpx.HTTPError as exc:
            return {
                "status": "Provider Failed / Retry Exhausted",
                "error": {"code": "TTS_HTTP_ERROR", "message": type(exc).__name__},
            }

        payload, domain_status, err_msg = parse_envelope_error(response)
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        if response.is_error:
            return {
                "status": domain_status,
                "error": payload.get("error") or {"message": err_msg},
            }
        result: dict[str, Any] = {
            "status": domain_status,
            "audio_media_id": data_dict.get("audio_media_id")
            or data_dict.get("media_id"),
            "audio_duration_sec": data_dict.get("audio_duration_sec")
            or data_dict.get("duration_sec"),
        }
        return result
