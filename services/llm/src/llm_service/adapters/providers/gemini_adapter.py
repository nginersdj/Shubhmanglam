"""Google Gemini generateContent API adapter."""

from __future__ import annotations

from typing import Any

import httpx

from llm_service.adapters.providers._http_common import (
    post_provider_json,
    raise_for_provider_status,
)
from llm_service.domain.entities import (
    ExpectedOutputFormat,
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

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_REFUSAL_FINISH_REASONS = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}
)
_THINKING_KEYWORDS = ("thinking",)
_STRUCTURED_KEYWORDS = ("schema", "responsemimetype")


class GeminiAdapter:
    """Google Gemini non-streaming generateContent adapter."""

    provider_name: ProviderName = ProviderName.GEMINI
    supports_prompt_reuse: bool = False
    supports_thinking_control: bool = True
    supports_structured_output: bool = True

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse:
        contents: list[dict[str, Any]] = []
        for msg in request.inputs:
            role = "model" if msg.role == MessageRole.ASSISTANT else "user"
            contents.append({"role": role, "parts": [{"text": msg.content}]})

        generation_config: dict[str, Any] = {
            "temperature": request.variability,
            "maxOutputTokens": request.max_output_tokens,
        }
        if (
            request.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON
            and request.output_schema is not None
        ):
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = request.output_schema

        if request.thinking_effort != ThinkingEffort.OFF:
            budget = 1024 if request.thinking_effort == ThinkingEffort.LOW else 2048
            generation_config["thinkingConfig"] = {"thinkingBudget": budget}

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.instructions}]},
            "contents": contents,
            "generationConfig": generation_config,
        }
        url = f"{GEMINI_API_BASE}/{request.model}:generateContent"
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }

        response = await post_provider_json(
            self._http_client,
            provider_label="gemini",
            url=url,
            payload=payload,
            headers=headers,
            timeout_sec=timeout_sec,
        )
        raise_for_provider_status(
            response,
            provider_label="gemini",
            thinking_keywords=_THINKING_KEYWORDS,
            structured_keywords=_STRUCTURED_KEYWORDS,
        )
        return self._parse_response(response)

    @staticmethod
    def _parse_response(response: httpx.Response) -> ProviderCallResponse:
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError("gemini returned invalid JSON") from exc

        if not isinstance(body, dict):
            raise ProviderUnavailableError("gemini returned malformed payload")

        prompt_feedback = body.get("promptFeedback")
        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
            raise ProviderRefusalError("gemini refused generation")

        candidates = body.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ProviderUnavailableError("gemini returned empty candidates")

        first = candidates[0]
        if not isinstance(first, dict):
            raise ProviderUnavailableError("gemini returned malformed candidate")

        finish_reason = first.get("finishReason")
        if finish_reason in _REFUSAL_FINISH_REASONS:
            raise ProviderRefusalError("gemini refused generation")

        text_parts: list[str] = []
        content = first.get("content")
        if isinstance(content, dict):
            parts = content.get("parts")
            if isinstance(parts, list):
                for part in parts:
                    if isinstance(part, dict):
                        part_text = part.get("text")
                        if isinstance(part_text, str):
                            text_parts.append(part_text)

        usage = body.get("usageMetadata")
        input_tokens = 0
        cached_input_tokens = 0
        output_tokens = 0
        if isinstance(usage, dict):
            total_prompt_tokens = int(usage.get("promptTokenCount") or 0)
            cached_input_tokens = int(usage.get("cachedContentTokenCount") or 0)
            input_tokens = max(0, total_prompt_tokens - cached_input_tokens)
            output_tokens = int(usage.get("candidatesTokenCount") or 0)

        return ProviderCallResponse(
            text="".join(text_parts),
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
        )
