"""HTTP adapter calling POST /v1/generate on the llm service."""

from __future__ import annotations

from typing import Protocol

import httpx
from pydantic import ValidationError
from shared.http_client import SharedHttpClient
from shared.ids import generate_id

from eval_cli.schemas import (
    EvalCaseInput,
    EvalCaseResult,
    GenerateEnvelopeResponse,
    GenerateErrorDetail,
    GenerateRequestPayload,
)


class LlmEvalClient(Protocol):
    """Port for executing a single offline evaluation request."""

    async def evaluate(self, case: EvalCaseInput) -> EvalCaseResult: ...

    async def aclose(self) -> None: ...


class HttpLlmEvalClient:
    """Single-attempt SharedHttpClient wrapper for POST /v1/generate."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        timeout_seconds: float = 130.0,
        transport: httpx.AsyncBaseTransport | None = None,
        caller_service: str = "eval-cli",
    ) -> None:
        self._internal_api_key = internal_api_key
        self._client = SharedHttpClient(
            caller_service=caller_service,
            internal_api_key=internal_api_key,
            base_url=base_url.rstrip("/"),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )

    def _redact(self, text: str) -> str:
        if self._internal_api_key and self._internal_api_key in text:
            return text.replace(self._internal_api_key, "[REDACTED]")
        return text

    async def evaluate(self, case: EvalCaseInput) -> EvalCaseResult:
        """Send exactly one POST /v1/generate request (no blind retry per D-014)."""
        trace_id = generate_id("trc_")
        payload = GenerateRequestPayload.from_case(case).model_dump(
            mode="json", exclude_none=True
        )

        try:
            response = await self._client.post(
                "/v1/generate",
                headers={"X-Trace-Id": trace_id},
                json=payload,
            )
        except httpx.TimeoutException:
            return EvalCaseResult(
                case_id=case.case_id,
                status="Timeout Error",
                http_status=None,
                trace_id=trace_id,
                error=GenerateErrorDetail(
                    code="REQUEST_TIMEOUT",
                    message="Request to LLM service timed out.",
                ),
            )
        except httpx.HTTPError as exc:
            return EvalCaseResult(
                case_id=case.case_id,
                status="Transport Error",
                http_status=None,
                trace_id=trace_id,
                error=GenerateErrorDetail(
                    code="TRANSPORT_ERROR",
                    message=(
                        f"HTTP transport error ({type(exc).__name__}) "
                        "communicating with LLM service."
                    ),
                ),
            )

        try:
            raw_body = response.json()
            envelope = GenerateEnvelopeResponse.model_validate(raw_body)
        except (ValueError, ValidationError):
            return EvalCaseResult(
                case_id=case.case_id,
                status="Invalid Response",
                http_status=response.status_code,
                trace_id=trace_id,
                error=GenerateErrorDetail(
                    code="INVALID_RESPONSE",
                    message=(
                        "LLM service returned a malformed or non-JSON response "
                        f"(HTTP {response.status_code})."
                    ),
                ),
            )

        resolved_trace_id = self._redact(envelope.trace_id or trace_id)
        if (
            response.status_code == 200
            and envelope.status == "Success"
            and envelope.data is not None
        ):
            data = envelope.data
            return EvalCaseResult(
                case_id=case.case_id,
                status=envelope.status,
                http_status=response.status_code,
                result_text=data.result_text,
                result_json=data.result_json,
                from_cache=data.from_cache,
                input_tokens=data.input_tokens,
                output_tokens=data.output_tokens,
                estimated_cost_usd_micros=data.estimated_cost_usd_micros,
                latency_ms=data.latency_ms,
                trace_id=resolved_trace_id,
                error=None,
            )

        error_detail = envelope.error or GenerateErrorDetail(
            code=f"HTTP_{response.status_code}",
            message=(
                f"LLM service returned HTTP {response.status_code} "
                f"with status '{envelope.status}'."
            ),
        )
        sanitized_error = GenerateErrorDetail(
            code=self._redact(error_detail.code),
            message=self._redact(error_detail.message),
            details=error_detail.details,
        )
        return EvalCaseResult(
            case_id=case.case_id,
            status=self._redact(envelope.status),
            http_status=response.status_code,
            trace_id=resolved_trace_id,
            error=sanitized_error,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> HttpLlmEvalClient:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._client.__aexit__(*args)
