"""Navana TTS provider adapter (POST https://tts.navana.ai/tts/bytes)."""

from __future__ import annotations

import io
import wave
from typing import Any

import httpx

from voice_speech.ports.providers import ProviderTtsOutput, TtsProviderError

_LANG_MAP: dict[str, str] = {
    "hindi": "hi",
    "hinglish": "hi",
    "english": "en",
    "hi": "hi",
    "en": "en",
    "bn": "bn",
    "gu": "gu",
    "kn": "kn",
    "ml": "ml",
    "mr": "mr",
    "or": "or",
    "ta": "ta",
    "te": "te",
}


def _map_navana_lang(language: str) -> str:
    return _LANG_MAP.get(language.strip().lower(), "hi")


def _wrap_pcm16_as_wav(pcm_bytes: bytes, sample_rate: int) -> bytes:
    """Wrap raw headerless mono PCM16 bytes in a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return buf.getvalue()


class NavanaTtsProvider:
    """HTTP adapter for Navana TTS /tts/bytes API."""

    provider_id: str = "navana_tts"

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
        url = f"{self._base_url}/tts/bytes"
        headers = {"X-API-Key": self._api_key}
        body: dict[str, Any] = {
            "text": text,
            "lang": _map_navana_lang(language),
            "output_format": "16000:pcm16",
            "speed": speaking_pace,
        }
        if voice_id:
            body["voice"] = voice_id

        try:
            if self._client is not None:
                resp = await self._client.post(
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
                "NAVANA_TRANSPORT_ERROR", type(exc).__name__
            ) from exc

        if resp.status_code != 200:
            raise TtsProviderError(
                f"NAVANA_HTTP_{resp.status_code}",
                f"Navana TTS failed with HTTP {resp.status_code}",
            )

        raw_bytes = resp.content
        if not raw_bytes:
            raise TtsProviderError(
                "NAVANA_EMPTY_AUDIO",
                "Navana TTS returned empty audio",
            )

        encoding = resp.headers.get("x-encoding", "pcm16").strip().lower()
        sample_rate_raw = resp.headers.get("x-sample-rate", "16000").strip()
        try:
            sample_rate = int(sample_rate_raw)
        except ValueError:
            sample_rate = 16000

        if encoding == "pcm16":
            audio_bytes = _wrap_pcm16_as_wav(raw_bytes, sample_rate)
            mime_type = "audio/wav"
        else:
            audio_bytes = raw_bytes
            mime_type = (
                resp.headers.get("content-type", "application/octet-stream")
                .split(";")[0]
                .strip()
            )

        dur_ms_raw = resp.headers.get("x-audio-duration-ms")
        audio_duration_sec: float | None = None
        if dur_ms_raw is not None:
            try:
                audio_duration_sec = float(dur_ms_raw) / 1000.0
            except ValueError:
                audio_duration_sec = None

        return ProviderTtsOutput(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            audio_duration_sec=audio_duration_sec,
            estimated_cost_usd_micros=0,
        )
