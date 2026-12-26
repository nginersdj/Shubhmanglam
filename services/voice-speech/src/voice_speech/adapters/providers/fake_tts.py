"""Fake TtsProvider adapter for unit, contract, and integration tests."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from voice_speech.ports.providers import ProviderTtsOutput


@dataclass(frozen=True)
class RecordedTtsCall:
    """Captured invocation of FakeTtsProvider.synthesize."""

    text: str
    language: str
    voice_id: str | None
    speaking_pace: float
    timeout_sec: float


class FakeTtsProvider:
    """Deterministic fake TTS provider recording calls and returning queued outputs."""

    def __init__(
        self,
        provider_id: str = "navana_tts",
        *,
        default_output: ProviderTtsOutput | None = None,
    ) -> None:
        self.provider_id = provider_id
        self._default_output = default_output or ProviderTtsOutput(
            audio_bytes=b"OggS" + b"\x00" * 128,
            mime_type="audio/ogg; codecs=opus",
            audio_duration_sec=1.5,
            estimated_cost_usd_micros=500,
        )
        self._queue: deque[ProviderTtsOutput | Exception] = deque()
        self.calls: list[RecordedTtsCall] = []

    def enqueue(self, item: ProviderTtsOutput | Exception) -> None:
        self._queue.append(item)

    async def synthesize(
        self,
        text: str,
        *,
        language: str,
        voice_id: str | None,
        speaking_pace: float,
        timeout_sec: float,
    ) -> ProviderTtsOutput:
        self.calls.append(
            RecordedTtsCall(
                text=text,
                language=language,
                voice_id=voice_id,
                speaking_pace=speaking_pace,
                timeout_sec=timeout_sec,
            )
        )
        if self._queue:
            item = self._queue.popleft()
            if isinstance(item, Exception):
                raise item
            return item
        return self._default_output
