"""Shared HTTP multipart STT transcription helper for vendor adapters."""

from __future__ import annotations

from typing import Any

import httpx

from voice_speech.ports.providers import ProviderSttOutput, SttProviderError


async def post_stt_transcribe(
    *,
    base_url: str,
    error_prefix: str,
    vendor_label: str,
    audio_bytes: bytes,
    mime_type: str,
    language_hint: str | None,
    noise_filter: bool,
    timeout_sec: float,
    api_key: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> ProviderSttOutput:
    """POST audio multipart payload to an STT endpoint and parse the response."""
    url = f"{base_url.rstrip('/')}/v1/stt/transcribe"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key is not None else None
    data: dict[str, str] = {"noise_filter": "true" if noise_filter else "false"}
    if language_hint:
        data["language_hint"] = language_hint
    files = {"file": ("audio.ogg", audio_bytes, mime_type)}

    try:
        if client is not None:
            resp = await client.post(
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
            f"{error_prefix}_TRANSPORT_ERROR", type(exc).__name__
        ) from exc

    if resp.status_code != 200:
        raise SttProviderError(
            f"{error_prefix}_HTTP_{resp.status_code}",
            f"{vendor_label} STT failed with HTTP {resp.status_code}",
        )

    try:
        payload: dict[str, Any] = resp.json()
    except ValueError as exc:
        raise SttProviderError(
            f"{error_prefix}_INVALID_JSON",
            f"Invalid JSON from {vendor_label} STT",
        ) from exc

    transcript = payload.get("transcript")
    if not isinstance(transcript, str):
        raise SttProviderError(
            f"{error_prefix}_INVALID_PAYLOAD",
            f"Missing transcript in {vendor_label} STT response",
        )

    detected_language = payload.get("detected_language")
    raw_dur = payload.get("audio_duration_sec")
    audio_duration_sec = float(raw_dur) if isinstance(raw_dur, int | float) else None
    return ProviderSttOutput(
        transcript=transcript,
        detected_language=(
            detected_language if isinstance(detected_language, str) else None
        ),
        audio_duration_sec=audio_duration_sec,
    )
