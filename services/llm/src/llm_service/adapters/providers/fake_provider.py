"""Deterministic fake provider adapter for unit, contract, and integration tests."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from llm_service.domain.entities import ProviderName
from llm_service.ports.providers import ProviderCallRequest, ProviderCallResponse


@dataclass(frozen=True, slots=True)
class RecordedProviderCall:
    """Recorded invocation against FakeProviderAdapter."""

    provider_name: ProviderName
    request: ProviderCallRequest
    api_key: str
    timeout_sec: float


class FakeProviderAdapter:
    """Deterministic programmable test double implementing LlmProviderAdapter."""

    def __init__(
        self,
        provider_name: ProviderName,
        *,
        default_response: ProviderCallResponse | None = None,
        supports_prompt_reuse: bool = False,
        supports_thinking_control: bool = True,
        supports_structured_output: bool = True,
    ) -> None:
        self.provider_name = provider_name
        self.supports_prompt_reuse = supports_prompt_reuse
        self.supports_thinking_control = supports_thinking_control
        self.supports_structured_output = supports_structured_output
        self._default_response = default_response or ProviderCallResponse(
            text="Namaste! Aapka din shubh ho.",
            input_tokens=120,
            cached_input_tokens=0,
            output_tokens=40,
        )
        self._queue: deque[ProviderCallResponse | Exception] = deque()
        self.calls: list[RecordedProviderCall] = []

    def enqueue(self, *outcomes: ProviderCallResponse | Exception) -> None:
        """Queue deterministic responses or exceptions for subsequent calls."""
        self._queue.extend(outcomes)

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse:
        self.calls.append(
            RecordedProviderCall(
                provider_name=self.provider_name,
                request=request,
                api_key=api_key,
                timeout_sec=timeout_sec,
            )
        )
        if self._queue:
            outcome = self._queue.popleft()
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return self._default_response
