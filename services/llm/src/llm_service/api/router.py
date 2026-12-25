"""Core generation HTTP router (POST /v1/generate)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id
from shared.logging import bind_log_context

from llm_service.api.schemas import GenerateData, GenerateRequest
from llm_service.application.dto import GenerateCommand
from llm_service.bootstrap import LlmContainer
from llm_service.domain.entities import ChatMessage, LlmStatus

router = APIRouter()


def resolve_trace_id(header_trace_id: str | None) -> str:
    """Use caller-supplied X-Trace-Id or mint a new trc_ UUIDv7."""
    if header_trace_id and header_trace_id.strip():
        return header_trace_id.strip()
    return generate_id("trc_")


@router.post("/v1/generate", response_model=ApiResponse[GenerateData])
async def generate(
    payload: GenerateRequest,
    request: Request,
    caller_service: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[GenerateData]:
    """Generate plain text or validated structured JSON by task_type."""
    trace_id = resolve_trace_id(x_trace_id)
    turn_id = x_turn_id.strip() if x_turn_id and x_turn_id.strip() else None
    with bind_log_context(
        trace_id=trace_id,
        turn_id=turn_id,
        caller_service=caller_service,
    ):
        container: LlmContainer = request.app.state.container
        command = GenerateCommand(
            task_type=payload.task_type,
            execution_mode=payload.execution_mode,
            instructions=payload.instructions,
            inputs=tuple(
                ChatMessage(role=msg.role, content=msg.content)
                for msg in payload.inputs
            ),
            expected_output_format=payload.expected_output_format,
            output_schema=payload.output_schema,
            variability=payload.variability,
            max_output_length=payload.max_output_length,
            custom_time_limit_sec=payload.custom_time_limit_sec,
            allow_response_caching=payload.allow_response_caching,
            source_tag=payload.source_tag,
            caller_service=caller_service,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        result = await container.generate_use_case.execute(command)
        return ApiResponse[GenerateData](
            status=LlmStatus.SUCCESS,
            data=GenerateData(
                result_text=result.result_text,
                result_json=result.result_json,
                from_cache=result.from_cache,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                estimated_cost_usd_micros=result.estimated_cost_usd_micros,
                latency_ms=result.latency_ms,
            ),
            error=None,
            trace_id=trace_id,
        )
