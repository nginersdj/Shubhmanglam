"""Shared FastAPI route dependencies and helpers for messaging-gateway."""

from __future__ import annotations

from fastapi import Request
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
