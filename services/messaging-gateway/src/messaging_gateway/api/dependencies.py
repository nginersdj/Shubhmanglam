"""Shared FastAPI route dependencies and helpers for messaging-gateway."""

from __future__ import annotations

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
