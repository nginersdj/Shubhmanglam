"""HTTP client adapter for the internal llm service."""

from __future__ import annotations

import json
from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import (
    build_correlation_headers,
    extract_error_code,
    parse_envelope_error,
)
from conversation_brain.domain.errors import LlmError


def _normalize_inputs(
    inputs: list[dict[str, str]] | dict[str, Any],
) -> list[dict[str, str]]:
    if isinstance(inputs, list):
        return inputs
    if "history" in inputs and isinstance(inputs["history"], str):
        return [{"role": "user", "content": inputs["history"]}]
    return [{"role": "user", "content": json.dumps(inputs, sort_keys=True)}]


class HttpLlmClient:
    """Async httpx client calling llm POST /v1/generate."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http = http_client

    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: list[dict[str, str]] | dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "task_type": task_type,
            "instructions": instructions,
            "inputs": _normalize_inputs(inputs),
            "expected_output_format": expected_output_format,
        }
        if output_schema is not None:
            body["output_schema"] = output_schema

        try:
            response = await self._http.post(
                "/v1/generate",
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
                json=body,
            )
        except httpx.HTTPError as exc:
            raise LlmError(
                f"llm request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="All Providers Failed",
                code="LLM_UNAVAILABLE",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code != 200:
            raise LlmError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "LLM_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        result_text = data_dict.get("result_text")
        if result_text is None and "text" in data_dict:
            result_text = data_dict.get("text")
        result_json = data_dict.get("result_json")
        if result_json is None and "structured_output" in data_dict:
            result_json = data_dict.get("structured_output")
        return {
            "status": domain_status,
            "result_text": str(result_text) if result_text is not None else None,
            "result_json": result_json,
            "text": str(result_text or ""),
            "structured_output": result_json,
            "from_cache": bool(data_dict.get("from_cache", False)),
            "estimated_cost_usd_micros": data_dict.get("estimated_cost_usd_micros", 0),
            "latency_ms": data_dict.get("latency_ms", 0),
        }
