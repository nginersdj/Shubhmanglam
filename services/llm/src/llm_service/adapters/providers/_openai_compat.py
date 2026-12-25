"""Shared helper for OpenAI-compatible chat completions providers."""

from __future__ import annotations

from typing import Any

import httpx

from llm_service.adapters.providers._http_common import (
    post_provider_json,
    raise_for_provider_status,
)
from llm_service.domain.entities import (
    ExpectedOutputFormat,
    ProviderName,
    ThinkingEffort,
)
from llm_service.ports.providers import (
    ProviderCallRequest,
    ProviderCallResponse,
    ProviderRefusalError,
    ProviderUnavailableError,
)

_THINKING_KEYWORDS = ("thinking", "reasoning_effort", "reasoning")
_STRUCTURED_KEYWORDS = ("response_format", "json_schema", "structured")


class OpenAICompatibleAdapter:
    """Base adapter for OpenAI-compatible non-streaming chat completions APIs."""

    provider_name: ProviderName
    endpoint_url: str
    supports_prompt_reuse: bool = False
    supports_thinking_control: bool = False
    supports_structured_output: bool = True

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse:
        messages: list[dict[str, str]] = [
            {"role": "system", "content": request.instructions}
        ]
        for msg in request.inputs:
            messages.append({"role": msg.role.value, "content": msg.content})

        payload: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "temperature": request.variability,
            "max_tokens": request.max_output_tokens,
            "stream": False,
        }

        if (
            self.supports_structured_output
            and request.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON
            and request.output_schema is not None
        ):
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_response",
                    "schema": request.output_schema,
                },
            }

        if (
            self.supports_thinking_control
            and request.thinking_effort != ThinkingEffort.OFF
        ):
            payload["reasoning_effort"] = request.thinking_effort.value

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        label = self.provider_name.value

        response = await post_provider_json(
            self._http_client,
            provider_label=label,
            url=self.endpoint_url,
            payload=payload,
            headers=headers,
            timeout_sec=timeout_sec,
        )
        raise_for_provider_status(
            response,
            provider_label=label,
            thinking_keywords=_THINKING_KEYWORDS,
            structured_keywords=_STRUCTURED_KEYWORDS,
        )
        return self._parse_response(response)

    def _parse_response(self, response: httpx.Response) -> ProviderCallResponse:
        label = self.provider_name.value
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError(f"{label} returned invalid JSON") from exc

        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ProviderUnavailableError(f"{label} returned empty choices")

        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderUnavailableError(f"{label} returned malformed choice")

        finish_reason = first.get("finish_reason")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ProviderUnavailableError(f"{label} returned malformed message")

        if finish_reason == "content_filter" or message.get("refusal"):
            raise ProviderRefusalError(f"{label} refused generation")

        content = message.get("content")
        text = content if isinstance(content, str) else ""

        usage = body.get("usage") if isinstance(body, dict) else None
        input_tokens = 0
        cached_tokens = 0
        output_tokens = 0
        if isinstance(usage, dict):
            total_prompt_tokens = int(usage.get("prompt_tokens") or 0)
            output_tokens = int(usage.get("completion_tokens") or 0)
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict):
                cached_tokens = int(details.get("cached_tokens") or 0)
            input_tokens = max(0, total_prompt_tokens - cached_tokens)

        return ProviderCallResponse(
            text=text,
            input_tokens=input_tokens,
            cached_input_tokens=cached_tokens,
            output_tokens=output_tokens,
        )
