"""Shared HTTP TTS synthesis helper for vendor adapters."""

from __future__ import annotations

from typing import Any

import httpx

from voice_speech.ports.providers import ProviderTtsOutput, TtsProviderError


async def post_tts_synthesize(
    *,
    base_url: str,
    error_prefix: str,
    vendor_label: str,
    text: str,
    language: str,
    voice_id: str | None,
    speaking_pace: float,
    timeout_sec: float,
    api_key: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> ProviderTtsOutput:
    """POST synthesis payload to a TTS endpoint and parse audio bytes."""
    url = f"{base_url.rstrip('/')}/v1/tts/synthesize"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key is not None else None
    body: dict[str, Any] = {
        "text": text,
        "language": language,
        "speaking_pace": speaking_pace,
    }
    if voice_id:
        body["voice_id"] = voice_id

    try:
        if client is not None:
            resp = await client.post(
                url,
                headers=headers,
                json=body,
                timeout=timeout_sec,
            )
        else:
            async with httpx.AsyncClient(timeout=timeout_sec) as owned_client:
                resp = await owned_client.post(
                    url,
                    headers=headers,
                    json=body,
                )
    except httpx.HTTPError as exc:
        raise TtsProviderError(
            f"{error_prefix}_TRANSPORT_ERROR", type(exc).__name__
        ) from exc

    if resp.status_code != 200:
        raise TtsProviderError(
            f"{error_prefix}_HTTP_{resp.status_code}",
            f"{vendor_label} TTS failed with HTTP {resp.status_code}",
        )

    audio_bytes = resp.content
    if not audio_bytes:
        raise TtsProviderError(
            f"{error_prefix}_EMPTY_AUDIO",
            f"{vendor_label} TTS returned empty audio",
        )

    mime_type = resp.headers.get("content-type", "audio/wav").split(";")[0].strip()
    if not mime_type:
        mime_type = "audio/wav"
    return ProviderTtsOutput(
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        audio_duration_sec=None,
        estimated_cost_usd_micros=0,
    )
