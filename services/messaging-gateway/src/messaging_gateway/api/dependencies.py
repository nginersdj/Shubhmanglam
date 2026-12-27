"""Shared FastAPI route dependencies and helpers for messaging-gateway."""

from __future__ import annotations

import hmac

from fastapi import Header, Request
from shared.errors import DomainError
from shared.ids import generate_id
from shared.logging import get_trace_id


def resolve_trace_id(request: Request) -> str:
    """Resolve trace ID from header, structlog contextvar, or mint a new trc_* ID."""
    header_trace_id = request.headers.get("X-Trace-Id")
    if header_trace_id:
        return header_trace_id
    ctx_trace_id = get_trace_id()
    if ctx_trace_id:
        return ctx_trace_id
    return generate_id("trc_")


def _constant_time_eq(provided: str | None, expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


async def require_internal_auth(
    request: Request,
    x_internal_api_key: str | None = Header(default=None, alias="X-Internal-Api-Key"),
    x_caller_service: str | None = Header(default=None, alias="X-Caller-Service"),
) -> str:
    """Validate internal API key (401) then X-Caller-Service header (422)."""
    expected = request.app.state.container.settings.internal_api_key
    if not _constant_time_eq(x_internal_api_key, expected):
        raise DomainError(
            http_status=401,
            domain_status="Unauthorized",
            message="Invalid or missing internal API key",
            code="UNAUTHORIZED",
        )
    if not x_caller_service or not x_caller_service.strip():
        raise DomainError(
            http_status=422,
            domain_status="Validation Error",
            message="Missing X-Caller-Service header",
            code="VALIDATION_ERROR",
        )
    return x_caller_service.strip()


async def require_idempotency_key(
    x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
) -> str:
    """Validate mandatory X-Idempotency-Key header (422)."""
    if not x_idempotency_key or not x_idempotency_key.strip():
        raise DomainError(
            http_status=422,
            domain_status="Validation Error",
            message="Missing X-Idempotency-Key header",
            code="VALIDATION_ERROR",
        )
    return x_idempotency_key.strip()


async def require_admin_auth(
    request: Request,
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
) -> str:
    """Validate admin API key (401) then X-Operator-Id header (422)."""
    expected = request.app.state.container.settings.admin_api_key
    if not _constant_time_eq(x_admin_api_key, expected):
        raise DomainError(
            http_status=401,
            domain_status="Unauthorized",
            message="Invalid or missing admin API key",
            code="UNAUTHORIZED",
        )
    if not x_operator_id or not x_operator_id.strip():
        raise DomainError(
            http_status=422,
            domain_status="Validation Error",
            message="Missing X-Operator-Id header",
            code="VALIDATION_ERROR",
        )
    return x_operator_id.strip()
