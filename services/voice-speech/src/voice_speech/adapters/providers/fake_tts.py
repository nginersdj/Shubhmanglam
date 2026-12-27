"""Fake TtsProvider adapter for unit, contract, and integration tests."""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass

from voice_speech.ports.providers import ProviderTtsOutput

# Minimal valid 1s mono OGG/Opus clip (passes ffmpeg/ffprobe CRC checks in fake mode).
_VALID_FAKE_OGG_OPUS_BYTES = base64.b64decode(
    "T2dnUwACAAAAAAAAAACAaCQGAAAAAKxd7RIBE09wdXNIZWFkAQE4AYA+AAAAAABPZ2dT"
    "AAAAAAAAAAAAAIBoJAYBAAAAPAmkugE+T3B1c1RhZ3MNAAAATGF2ZjYwLjE2LjEwMAEA"
    "AAAdAAAAZW5jb2Rlcj1MYXZjNjAuMzEuMTAyIGxpYm9wdXNPZ2dTAACAuwAAAAAAAIBo"
    "JAYCAAAANpEZ6TIICQgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgI"
    "CAgICAgICAgICEgL5ME27MWASAfJcifhROpQSAfJecjJV8BIB8l5yMlXwEgHyXnIyVfA"
    "SAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJ"
    "ecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJ"
    "V8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BI"
    "B8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5"
    "yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlX"
    "wEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfASAfJecjJV8BIB8l5yMlXwEgH"
    "yXnIyVfASAfJecjJV8BIB8l5yMlXwEgHyXnIyVfAT2dnUwAEuLwAAAAAAACAaCQGAwAA"
    "ANboPssBCEgHyXnIyVfA"
)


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
            audio_bytes=_VALID_FAKE_OGG_OPUS_BYTES,
            mime_type="audio/ogg; codecs=opus",
            audio_duration_sec=1.0,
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
