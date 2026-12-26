"""Shared safe JSON response & envelope error parsers for HTTP clients."""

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
