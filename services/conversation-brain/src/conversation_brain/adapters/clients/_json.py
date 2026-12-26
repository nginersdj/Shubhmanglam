"""Shared safe JSON response, correlation header, and error parsers for HTTP clients."""

from __future__ import annotations

from typing import Any

import httpx


def safe_json(response: httpx.Response) -> dict[str, Any]:
    """Parse a JSON object body, returning an empty dict on invalid/non-object JSON."""
    try:
        parsed = response.json()
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def parse_envelope_error(
    response: httpx.Response,
) -> tuple[dict[str, Any], str, str]:
    """Extract (payload, domain_status, error_message) from an ApiResponse."""
    payload = safe_json(response)
    domain_status = str(payload.get("status") or f"HTTP {response.status_code}")
    err_obj = payload.get("error")
    err_msg = (
        str(err_obj.get("message"))
        if isinstance(err_obj, dict) and err_obj.get("message")
        else domain_status
    )
    return payload, domain_status, err_msg


def extract_error_code(payload: dict[str, Any], default: str) -> str:
    """Extract error.code from an ApiResponse payload, falling back to default."""
    err_obj = payload.get("error")
    if isinstance(err_obj, dict) and err_obj.get("code"):
        return str(err_obj["code"])
    return default


def build_correlation_headers(
    *,
    trace_id: str | None = None,
    turn_id: str | None = None,
) -> dict[str, str] | None:
    """Build optional X-Trace-Id / X-Turn-Id header dict for outbound calls."""
    headers: dict[str, str] = {}
    if trace_id is not None:
        headers["X-Trace-Id"] = trace_id
    if turn_id is not None:
        headers["X-Turn-Id"] = turn_id
    return headers or None
