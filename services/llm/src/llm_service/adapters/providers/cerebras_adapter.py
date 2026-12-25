"""Cerebras OpenAI-compatible API adapter."""

from __future__ import annotations

from llm_service.adapters.providers._openai_compat import OpenAICompatibleAdapter
from llm_service.domain.entities import ProviderName


class CerebrasAdapter(OpenAICompatibleAdapter):
    """Cerebras non-streaming chat completions adapter."""

    provider_name: ProviderName = ProviderName.CEREBRAS
    endpoint_url: str = "https://api.cerebras.ai/v1/chat/completions"
    supports_prompt_reuse: bool = False
    supports_thinking_control: bool = False
    supports_structured_output: bool = True
