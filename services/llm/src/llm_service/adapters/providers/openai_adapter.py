"""OpenAI Chat Completions API adapter."""

from __future__ import annotations

from llm_service.adapters.providers._openai_compat import OpenAICompatibleAdapter
from llm_service.domain.entities import ProviderName


class OpenAIAdapter(OpenAICompatibleAdapter):
    """OpenAI non-streaming chat completions adapter."""

    provider_name: ProviderName = ProviderName.OPENAI
    endpoint_url: str = "https://api.openai.com/v1/chat/completions"
    supports_prompt_reuse: bool = False
    supports_thinking_control: bool = True
    supports_structured_output: bool = True
