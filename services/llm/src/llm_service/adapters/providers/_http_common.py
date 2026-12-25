"""Shared HTTP POST and sanitized error mapping helpers for provider adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from llm_service.ports.providers import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnsupportedOptionError,
)


async def post_provider_json(
    http_client: httpx.AsyncClient | None,
    *,
    provider_label: str,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout_sec: float,
) -> httpx.Response:
    """POST JSON payload to a provider endpoint with sanitized error wrapping."""
    try:
        if http_client is not None:
            return await http_client.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout_sec,
            )
        async with httpx.AsyncClient() as client:
            return await client.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout_sec,
            )
    except httpx.TimeoutException as exc:
        raise ProviderTimeoutError(f"{provider_label} request timed out") from exc
    except httpx.HTTPError as exc:
        raise ProviderUnavailableError(f"{provider_label} network error") from exc


def detect_unsupported_option(
    response: httpx.Response,
    *,
    thinking_keywords: Sequence[str],
    structured_keywords: Sequence[str],
) -> str | None:
    """Inspect a provider HTTP 400 body for unsupported optional parameters."""
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    err = body.get("error")
    msg = ""
    if isinstance(err, dict):
        msg = str(err.get("message", "")).lower()
    elif isinstance(err, str):
        msg = err.lower()
    if any(k in msg for k in thinking_keywords):
        return "thinking_effort"
    if any(k in msg for k in structured_keywords):
        return "structured_output"
    if "not supported" in msg or "unsupported" in msg:
        return "unknown"
    return None


def raise_for_provider_status(
    response: httpx.Response,
    *,
    provider_label: str,
    thinking_keywords: Sequence[str],
    structured_keywords: Sequence[str],
) -> None:
    """Map provider HTTP status codes to sanitized internal exceptions."""
    code = response.status_code
    if 200 <= code < 300:
        return
    if code in (401, 403):
        raise ProviderAuthError(f"{provider_label} authentication failed")
    if code == 429:
        raise ProviderRateLimitError(f"{provider_label} rate limit exceeded")
    if code == 400:
        unsupported = detect_unsupported_option(
            response,
            thinking_keywords=thinking_keywords,
            structured_keywords=structured_keywords,
        )
        if unsupported is not None:
            raise ProviderUnsupportedOptionError(
                f"{provider_label} rejected optional parameter",
                unsupported_option=unsupported,
            )
        raise ProviderUnavailableError(f"{provider_label} rejected request (HTTP 400)")
    raise ProviderUnavailableError(
        f"{provider_label} service unavailable (HTTP {code})"
    )
