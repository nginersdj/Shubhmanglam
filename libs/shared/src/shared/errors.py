"""Shared DomainError hierarchy and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from shared.envelope import ApiResponse, ErrorDetail
from shared.ids import generate_id
from shared.logging import get_logger, get_trace_id


class DomainError(Exception):
    """Base domain/operational error mapped to HTTP status + ApiResponse."""

    def __init__(
        self,
        http_status: int,
        domain_status: str,
        message: str,
        details: dict[str, Any] | None = None,
        *,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.domain_status = domain_status
        self.message = message
        self.details = details
        self.code = code or domain_status


def _resolve_trace_id(request: Request) -> str:
    header_trace_id = request.headers.get("X-Trace-Id")
    if header_trace_id:
        return header_trace_id
    ctx_trace_id = get_trace_id()
    if ctx_trace_id:
        return ctx_trace_id
    return generate_id("trc_")


async def _handle_domain_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    trace_id = _resolve_trace_id(request)
    envelope = ApiResponse[None](
        status=exc.domain_status,
        data=None,
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            details=exc.details,
        ),
        trace_id=trace_id,
    )
    return JSONResponse(
        status_code=exc.http_status,
        content=envelope.model_dump(mode="json"),
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    trace_id = _resolve_trace_id(request)
    status_label = "Not Found" if exc.status_code == 404 else "HTTP Error"
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    envelope = ApiResponse[None](
        status=status_label,
        data=None,
        error=ErrorDetail(
            code=f"HTTP_{exc.status_code}",
            message=message,
        ),
        trace_id=trace_id,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope.model_dump(mode="json"),
        headers=dict(exc.headers) if exc.headers else None,
    )


def _encode_bytes(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")


def make_validation_error_handler(
    status: str = "Invalid Input",
) -> Any:
    """Create a 422 RequestValidationError handler with D-032 input stripping."""

    async def _handler(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        trace_id = _resolve_trace_id(request)
        sanitized_errors = [
            {k: v for k, v in err.items() if k != "input"}
            if isinstance(err, dict)
            else err
            for err in exc.errors()
        ]
        encoded_errors = jsonable_encoder(
            sanitized_errors,
            custom_encoder={
                BaseException: str,
                bytes: _encode_bytes,
            },
        )
        envelope = ApiResponse[None](
            status=status,
            data=None,
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request validation failed",
                details={"errors": encoded_errors},
            ),
            trace_id=trace_id,
        )
        return JSONResponse(
            status_code=422,
            content=envelope.model_dump(mode="json"),
        )

    return _handler


_handle_validation_error = make_validation_error_handler("Invalid Input")


async def _handle_unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    trace_id = _resolve_trace_id(request)
    get_logger("shared.errors").exception(
        "unhandled_exception",
        path=str(request.url.path),
        trace_id=trace_id,
        exc_info=exc,
    )
    envelope = ApiResponse[None](
        status="Internal Error",
        data=None,
        error=ErrorDetail(
            code="INTERNAL_ERROR",
            message="An unexpected internal error occurred",
        ),
        trace_id=trace_id,
    )
    return JSONResponse(
        status_code=500,
        content=envelope.model_dump(mode="json"),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global DomainError, HTTP, validation, and fallback handlers."""
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(Exception, _handle_unhandled_error)
