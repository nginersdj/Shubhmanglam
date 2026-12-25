"""Anthropic Messages API adapter with prompt reuse cache_control."""

from __future__ import annotations

from typing import Any

import httpx

from llm_service.adapters.providers._http_common import (
    post_provider_json,
    raise_for_provider_status,
)
from llm_service.domain.entities import (
    MessageRole,
    ProviderName,
    ThinkingEffort,
)
from llm_service.ports.providers import (
    ProviderCallRequest,
    ProviderCallResponse,
    ProviderRefusalError,
    ProviderUnavailableError,
)

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
PROMPT_CACHE_MIN_CHARS = 1024
_THINKING_KEYWORDS = ("thinking", "reasoning")
_STRUCTURED_KEYWORDS = ("response_format", "schema")


class AnthropicAdapter:
    """Anthropic Messages API non-streaming adapter."""

    provider_name: ProviderName = ProviderName.ANTHROPIC
    supports_prompt_reuse: bool = True
    supports_thinking_control: bool = True
    supports_structured_output: bool = False

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse:
        system_payload: str | list[dict[str, Any]]
        if len(request.instructions) >= PROMPT_CACHE_MIN_CHARS:
            system_payload = [
                {
                    "type": "text",
                    "text": request.instructions,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        else:
            system_payload = request.instructions

        messages: list[dict[str, str]] = []
        for msg in request.inputs:
            role = "user" if msg.role == MessageRole.SYSTEM else msg.role.value
            messages.append({"role": role, "content": msg.content})

        payload: dict[str, Any] = {
            "model": request.model,
            "system": system_payload,
            "messages": messages,
            "max_tokens": request.max_output_tokens,
            "temperature": request.variability,
            "stream": False,
        }

        if request.thinking_effort != ThinkingEffort.OFF:
            budget_tokens = (
                1024 if request.thinking_effort == ThinkingEffort.LOW else 2048
            )
            payload["thinking"] = {
                "type": "enabled",
                "budget_tokens": budget_tokens,
            }

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        response = await post_provider_json(
            self._http_client,
            provider_label="anthropic",
            url=ANTHROPIC_MESSAGES_URL,
            payload=payload,
            headers=headers,
            timeout_sec=timeout_sec,
        )
        raise_for_provider_status(
            response,
            provider_label="anthropic",
            thinking_keywords=_THINKING_KEYWORDS,
            structured_keywords=_STRUCTURED_KEYWORDS,
        )
        return self._parse_response(response)

    @staticmethod
    def _parse_response(response: httpx.Response) -> ProviderCallResponse:
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError("anthropic returned invalid JSON") from exc

        if not isinstance(body, dict):
            raise ProviderUnavailableError("anthropic returned malformed payload")

        if body.get("stop_reason") == "refusal":
            raise ProviderRefusalError("anthropic refused generation")

        text_parts: list[str] = []
        content = body.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    block_text = block.get("text")
                    if isinstance(block_text, str):
                        text_parts.append(block_text)

        usage = body.get("usage")
        input_tokens = 0
        cached_input_tokens = 0
        output_tokens = 0
        if isinstance(usage, dict):
            input_tokens = int(usage.get("input_tokens") or 0)
            cached_input_tokens = int(usage.get("cache_read_input_tokens") or 0)
            output_tokens = int(usage.get("output_tokens") or 0)

        return ProviderCallResponse(
            text="".join(text_parts),
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
        )
