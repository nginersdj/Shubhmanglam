"""Deterministic fake STT provider for unit/contract/integration tests."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass

from voice_speech.ports.providers import ProviderSttOutput


@dataclass(frozen=True)
class RecordedSttCall:
    audio_bytes: bytes
    mime_type: str
    language_hint: str | None
    noise_filter: bool
    timeout_sec: float


class FakeSttProvider:
    """Controllable fake STT provider with call recording and optional delay."""

    def __init__(
        self,
        provider_id: str = "navana_stt",
        *,
        default_output: ProviderSttOutput | None = None,
        delay_sec: float = 0.0,
    ) -> None:
        self.provider_id = provider_id
        self.default_output = default_output or ProviderSttOutput(
            transcript="Meri shaadi kab hogi",
            detected_language="hinglish",
            audio_duration_sec=8.0,
            estimated_cost_usd_micros=1333,
        )
        self.delay_sec = delay_sec
        self._queue: deque[ProviderSttOutput | Exception] = deque()
        self.calls: list[RecordedSttCall] = []

    def enqueue(self, item: ProviderSttOutput | Exception) -> None:
        self._queue.append(item)

    async def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str | None,
        noise_filter: bool,
        timeout_sec: float,
    ) -> ProviderSttOutput:
        self.calls.append(
            RecordedSttCall(
                audio_bytes=audio_bytes,
                mime_type=mime_type,
                language_hint=language_hint,
                noise_filter=noise_filter,
                timeout_sec=timeout_sec,
            )
        )
        if self.delay_sec > 0:
            await asyncio.sleep(self.delay_sec)
        if self._queue:
            nxt = self._queue.popleft()
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return self.default_output
