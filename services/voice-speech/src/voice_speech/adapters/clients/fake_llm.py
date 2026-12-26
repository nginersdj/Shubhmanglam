"""Fake LlmClient adapter for unit and contract tests."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass

from voice_speech.ports.clients import LlmRewriteResult


@dataclass(frozen=True)
class RecordedLlmCall:
    """Captured invocation of FakeLlmClient.rewrite_script."""

    instructions: str
    source_text: str
    trace_id: str
    turn_id: str | None
    timeout_sec: int
    max_output_length: int


class FakeLlmClient:
    """Scriptable fake LlmClient recording calls and tracking concurrency."""

    def __init__(self, default_text: str | None = None) -> None:
        self._default_text = default_text
        self._queue: deque[LlmRewriteResult | Exception] = deque()
        self.calls: list[RecordedLlmCall] = []
        self.in_flight: int = 0
        self.max_in_flight: int = 0
        self.delay_sec: float = 0.0

    def enqueue(self, item: LlmRewriteResult | Exception) -> None:
        self._queue.append(item)

    async def rewrite_script(
        self,
        *,
        instructions: str,
        source_text: str,
        trace_id: str,
        turn_id: str | None = None,
        timeout_sec: int = 45,
        max_output_length: int = 2500,
    ) -> LlmRewriteResult:
        self.calls.append(
            RecordedLlmCall(
                instructions=instructions,
                source_text=source_text,
                trace_id=trace_id,
                turn_id=turn_id,
                timeout_sec=timeout_sec,
                max_output_length=max_output_length,
            )
        )
        self.in_flight += 1
        if self.in_flight > self.max_in_flight:
            self.max_in_flight = self.in_flight
        try:
            if self.delay_sec > 0:
                await asyncio.sleep(self.delay_sec)
            if self._queue:
                item = self._queue.popleft()
                if isinstance(item, Exception):
                    raise item
                return item
            default_or_source = (
                self._default_text if self._default_text is not None else source_text
            )
            return LlmRewriteResult(status="Success", text=default_or_source)
        finally:
            self.in_flight -= 1
