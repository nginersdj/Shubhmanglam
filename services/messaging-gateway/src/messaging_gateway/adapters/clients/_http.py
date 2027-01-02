"""Shared async HTTP helpers for messaging-gateway internal clients."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx


async def post_json(
    *,
    http_client: httpx.AsyncClient | None,
    url: str,
    json_body: Mapping[str, Any],
    headers: dict[str, str],
    timeout_sec: float,
) -> httpx.Response:
    """POST JSON reusing injected client when present, else short-lived client."""
    if http_client is not None:
        return await http_client.post(url, json=json_body, headers=headers)
    async with httpx.AsyncClient(timeout=timeout_sec) as client:
        return await client.post(url, json=json_body, headers=headers)


def build_internal_headers(
    *,
    internal_api_key: str,
    caller_service: str,
    trace_id: str,
    idempotency_key: str | None = None,
    turn_id: str | None = None,
    json_content: bool = True,
) -> dict[str, str]:
    """Build standard internal service HTTP headers."""
    headers = {
        "X-Internal-Api-Key": internal_api_key,
        "X-Caller-Service": caller_service,
        "X-Trace-Id": trace_id,
    }
    if idempotency_key is not None:
        headers["X-Idempotency-Key"] = idempotency_key
    if turn_id is not None:
        headers["X-Turn-Id"] = turn_id
    if json_content:
        headers["Content-Type"] = "application/json"
    return headers


def unpack_api_envelope(
    resp: httpx.Response, *, fallback_status: str
) -> tuple[str, dict[str, Any], str, str | None]:
    """Parse ApiResponse envelope into (status, data, error_code, error_message)."""
    try:
        body = resp.json() if resp.content else {}
    except ValueError:
        return (
            fallback_status,
            {},
            fallback_status,
            f"invalid_json_http_{resp.status_code}",
        )

    status = str(body.get("status") or fallback_status)
    raw_data = body.get("data")
    raw_err = body.get("error")
    data = raw_data if isinstance(raw_data, dict) else {}
    err = raw_err if isinstance(raw_err, dict) else {}
    error_code = str(err.get("code") or status)
    error_message = str(err.get("message")) if err.get("message") is not None else None
    return status, data, error_code, error_message


async def post_api_envelope(
    *,
    http_client: httpx.AsyncClient | None,
    url: str,
    json_body: Mapping[str, Any],
    headers: dict[str, str],
    timeout_sec: float,
    fallback_status: str,
) -> tuple[str, dict[str, Any], str, str | None]:
    """POST JSON and unpack ApiResponse envelope, mapping transport errors."""
    try:
        resp = await post_json(
            http_client=http_client,
            url=url,
            json_body=json_body,
            headers=headers,
            timeout_sec=timeout_sec,
        )
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        return (
            fallback_status,
            {},
            fallback_status,
            f"transport_error:{type(exc).__name__}",
        )
    return unpack_api_envelope(resp, fallback_status=fallback_status)
