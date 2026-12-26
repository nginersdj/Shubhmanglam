"""HTTP adapter for llm service POST /v1/generate (script_rewrite)."""

from __future__ import annotations

from typing import Any

import httpx

from voice_speech.ports.clients import LlmRewriteResult


class HttpLlmClient:
    """Async httpx client for llm service script_rewrite."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        caller_service: str = "voice-speech",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._caller_service = caller_service
        self._client = client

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
        """Send script_rewrite request to llm service."""
        capped_timeout = max(1, min(45, timeout_sec))
        http_timeout = float(min(50, capped_timeout + 5))
        url = f"{self._base_url}/v1/generate"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
        }
        if turn_id:
            headers["X-Turn-Id"] = turn_id

        body: dict[str, Any] = {
            "task_type": "script_rewrite",
            "execution_mode": "Live",
            "instructions": instructions,
            "inputs": [{"role": "user", "content": source_text}],
            "expected_output_format": "plain_text",
            "max_output_length": max_output_length,
            "custom_time_limit_sec": capped_timeout,
            "allow_response_caching": True,
            "source_tag": "voice-speech",
        }

        try:
            if self._client is not None:
                response = await self._client.post(
                    url, headers=headers, json=body, timeout=http_timeout
                )
            else:
                async with httpx.AsyncClient(timeout=http_timeout) as client:
                    response = await client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            return LlmRewriteResult(
                status="All Providers Failed",
                text=None,
                error_message=f"llm transport error: {type(exc).__name__}",
            )

        try:
            payload: dict[str, Any] = response.json()
        except ValueError:
            return LlmRewriteResult(
                status="All Providers Failed",
                text=None,
                error_message=f"invalid JSON from llm (HTTP {response.status_code})",
            )

        status = payload.get("status")
        status_str = (
            status if isinstance(status, str) and status else "All Providers Failed"
        )
        if response.status_code != 200 or status_str != "Success":
            err = payload.get("error")
            err_msg = (
                err.get("message")
                if isinstance(err, dict) and isinstance(err.get("message"), str)
                else f"llm returned HTTP {response.status_code}"
            )
            return LlmRewriteResult(status=status_str, text=None, error_message=err_msg)

        data = payload.get("data")
        if not isinstance(data, dict):
            return LlmRewriteResult(
                status="Formatting Error",
                text=None,
                error_message="Missing data object in llm response",
            )

        result_text = data.get("result_text")
        if not isinstance(result_text, str):
            result_text = data.get("text")
        if not isinstance(result_text, str) or not result_text.strip():
            return LlmRewriteResult(
                status="Formatting Error",
                text=None,
                error_message="Missing result_text in llm response",
            )
        return LlmRewriteResult(status="Success", text=result_text)
