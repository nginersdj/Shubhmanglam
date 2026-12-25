"""External LLM provider adapter protocol, DTOs, and sanitized exceptions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Protocol, cast

from llm_service.domain.entities import (
    ChatMessage,
    ExpectedOutputFormat,
    ProviderName,
    ThinkingEffort,
)

SUPPORTED_PROVIDERS: frozenset[ProviderName] = frozenset(
    {
        ProviderName.ANTHROPIC,
        ProviderName.OPENAI,
        ProviderName.GEMINI,
        ProviderName.GROQ,
        ProviderName.CEREBRAS,
    }
)


class ProviderError(Exception):
    """Base sanitized provider error (never leaks raw vendor body or keys)."""


class ProviderAuthError(ProviderError):
    """Provider returned HTTP 401/403."""


class ProviderRateLimitError(ProviderError):
    """Provider returned HTTP 429."""


class ProviderUnavailableError(ProviderError):
    """Provider returned HTTP 5xx or network error."""


class ProviderTimeoutError(ProviderError):
    """Provider request timed out."""


class ProviderRefusalError(ProviderError):
    """Provider safety filter refused generation."""


class ProviderUnsupportedOptionError(ProviderError):
    """Provider rejected structured output or thinking_effort option."""

    def __init__(
        self,
        message: str = "Provider rejected optional parameter",
        *,
        unsupported_option: str | None = None,
    ) -> None:
        super().__init__(message)
        self.unsupported_option = unsupported_option


@dataclass(frozen=True, slots=True)
class ProviderCallRequest:
    """Normalized request passed to an LlmProviderAdapter."""

    model: str
    instructions: str
    inputs: tuple[ChatMessage, ...]
    expected_output_format: ExpectedOutputFormat
    output_schema: dict[str, Any] | None
    variability: float
    max_output_tokens: int
    thinking_effort: ThinkingEffort = ThinkingEffort.OFF


@dataclass(frozen=True, slots=True)
class ProviderCallResponse:
    """Normalized response returned by an LlmProviderAdapter."""

    text: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


class LlmProviderAdapter(Protocol):
    """Protocol implemented by the 5 external provider adapters & fake adapter."""

    provider_name: ProviderName
    supports_prompt_reuse: bool
    supports_thinking_control: bool
    supports_structured_output: bool

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse: ...


class ProviderRegistry:
    """Registry holding only the 5 approved v1 external providers."""

    def __init__(self, adapters: Mapping[ProviderName, LlmProviderAdapter]) -> None:
        unknown = set(adapters.keys()) - SUPPORTED_PROVIDERS
        if unknown:
            raise ValueError(f"Unsupported providers in registry: {unknown!r}")
        self._adapters = dict(adapters)

    def get(self, provider: ProviderName | str) -> LlmProviderAdapter:
        key = ProviderName(provider) if isinstance(provider, str) else provider
        if key not in self._adapters:
            raise KeyError(f"Provider not registered: {key.value!r}")
        return self._adapters[key]

    def registered_providers(self) -> frozenset[ProviderName]:
        return frozenset(self._adapters.keys())


def build_default_provider_registry(
    *,
    mode: str = "real",
) -> ProviderRegistry:
    """Build the default 5-provider registry via dynamic adapter loading."""
    if mode == "fake":
        fake_mod = import_module("llm_service.adapters.providers.fake_provider")
        fake_cls: Any = fake_mod.FakeProviderAdapter

        return ProviderRegistry(
            {
                ProviderName.ANTHROPIC: cast(
                    LlmProviderAdapter,
                    fake_cls(ProviderName.ANTHROPIC, supports_prompt_reuse=True),
                ),
                ProviderName.OPENAI: cast(
                    LlmProviderAdapter, fake_cls(ProviderName.OPENAI)
                ),
                ProviderName.GEMINI: cast(
                    LlmProviderAdapter, fake_cls(ProviderName.GEMINI)
                ),
                ProviderName.GROQ: cast(
                    LlmProviderAdapter,
                    fake_cls(ProviderName.GROQ, supports_thinking_control=False),
                ),
                ProviderName.CEREBRAS: cast(
                    LlmProviderAdapter,
                    fake_cls(ProviderName.CEREBRAS, supports_thinking_control=False),
                ),
            }
        )

    if mode != "real":
        raise ValueError(f"Unsupported LLM_PROVIDER_MODE: {mode!r}")

    adapter_specs: tuple[tuple[ProviderName, str, str], ...] = (
        (
            ProviderName.ANTHROPIC,
            "llm_service.adapters.providers.anthropic_adapter",
            "AnthropicAdapter",
        ),
        (
            ProviderName.OPENAI,
            "llm_service.adapters.providers.openai_adapter",
            "OpenAIAdapter",
        ),
        (
            ProviderName.GEMINI,
            "llm_service.adapters.providers.gemini_adapter",
            "GeminiAdapter",
        ),
        (
            ProviderName.GROQ,
            "llm_service.adapters.providers.groq_adapter",
            "GroqAdapter",
        ),
        (
            ProviderName.CEREBRAS,
            "llm_service.adapters.providers.cerebras_adapter",
            "CerebrasAdapter",
        ),
    )
    adapters: dict[ProviderName, LlmProviderAdapter] = {}
    for provider_name, module_path, cls_name in adapter_specs:
        mod = import_module(module_path)
        adapter_cls: Any = getattr(mod, cls_name)
        adapters[provider_name] = cast(LlmProviderAdapter, adapter_cls())
    return ProviderRegistry(adapters)
