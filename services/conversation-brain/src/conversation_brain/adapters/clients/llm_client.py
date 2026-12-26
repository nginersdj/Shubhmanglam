"""HTTP client adapter for the internal llm service."""

from __future__ import annotations

from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import parse_envelope_error
from conversation_brain.domain.errors import BrainError


class HttpLlmClient:
    """Async httpx client calling llm POST /v1/generate."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http = http_client

    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "task_type": task_type,
            "instructions": instructions,
            "inputs": inputs,
            "expected_output_format": expected_output_format,
        }
        if output_schema is not None:
            body["output_schema"] = output_schema

        try:
            response = await self._http.post("/v1/generate", json=body)
        except httpx.HTTPError as exc:
            raise BrainError(
                http_status=503,
                domain_status="LLM Unavailable",
                message=f"llm request failed: {type(exc).__name__}",
                code="LLM_UNAVAILABLE",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code != 200:
            raise BrainError(
                http_status=response.status_code,
                domain_status=domain_status,
                message=err_msg,
                code="LLM_ERROR",
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return {
            "status": domain_status,
            "text": str(data_dict.get("text") or ""),
            "structured_output": data_dict.get("structured_output"),
        }
