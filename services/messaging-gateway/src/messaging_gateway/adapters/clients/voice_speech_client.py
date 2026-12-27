"""HTTP client for voice-speech (:8002)."""

from __future__ import annotations

import httpx

from messaging_gateway.adapters.clients._http import (
    post_json,
    unpack_api_envelope,
)
from messaging_gateway.ports.clients import SttResult


class HttpVoiceSpeechClient:
    """Async httpx client implementing VoiceSpeechClient."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        caller_service: str = "messaging-gateway",
        timeout_sec: float = 190.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._caller_service = caller_service
        self._timeout_sec = timeout_sec
        self._http_client = http_client

    async def transcribe(
        self,
        *,
        audio_media_id: str,
        turn_id: str,
        part_index: int,
        trace_id: str,
        language_hint: str | None = None,
    ) -> SttResult:
        url = f"{self._base_url}/v1/stt"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
            "X-Turn-Id": turn_id,
            "Content-Type": "application/json",
        }
        payload: dict[str, str | int | None] = {
            "audio_media_id": audio_media_id,
            "turn_id": turn_id,
            "part_index": part_index,
        }
        if language_hint is not None:
            payload["language_hint"] = language_hint

        try:
            resp = await post_json(
                http_client=self._http_client,
                url=url,
                json_body=payload,
                headers=headers,
                timeout_sec=self._timeout_sec,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return SttResult(
                status="Provider Failed / Retry Exhausted",
                error_code="Provider Failed / Retry Exhausted",
                error_message=f"transport_error:{type(exc).__name__}",
            )

        status, data, error_code, error_message = unpack_api_envelope(
            resp, fallback_status="Provider Failed / Retry Exhausted"
        )
        if status == "Success":
            raw_dur = data.get("audio_duration_sec")
            duration = float(raw_dur) if raw_dur is not None else None
            lang = data.get("detected_language")
            return SttResult(
                status="Success",
                transcript=str(data.get("transcript", "")),
                detected_language=str(lang) if lang is not None else None,
                audio_duration_sec=duration,
            )
        return SttResult(
            status=status,
            error_code=error_code,
            error_message=error_message,
        )
