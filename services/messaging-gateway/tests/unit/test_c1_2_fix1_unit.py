"""Unit & contract tests for C1.2-fix1: httpx.HTTPError catch & docs alignment.

Covers: C1.2-fix1#02, C1.2-fix1#03, C1.2-fix1#06.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from messaging_gateway.adapters.providers.whatsapp.adapter import WhatsAppAdapter
from messaging_gateway.adapters.providers.whatsapp.media import (
    resolve_whatsapp_media_download,
)

REPO_ROOT = Path(__file__).resolve().parents[4]


class _InvalidURLTransport(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        _ = request
        raise httpx.InvalidURL("malformed provider URL")


@pytest.mark.asyncio
async def test_c1_2_fix1_02_resolve_media_handles_invalid_url() -> None:
    """C1.2-fix1#02: resolve_whatsapp_media_download catches httpx.HTTPError."""
    async with httpx.AsyncClient(transport=_InvalidURLTransport()) as client:
        result = await resolve_whatsapp_media_download(
            client,
            api_base_url="https://graph.facebook.com",
            api_version="v21.0",
            access_token="tok",
            provider_media_id="media_123",
        )
    assert result.ok is False
    assert result.source is None
    assert result.error_code is not None
    assert isinstance(result.retryable, bool)


@pytest.mark.asyncio
async def test_c1_2_fix1_03_mark_read_and_typing_handles_invalid_url() -> None:
    """C1.2-fix1#03: WhatsAppAdapter.mark_read_and_typing catches httpx.HTTPError."""
    async with httpx.AsyncClient(transport=_InvalidURLTransport()) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345",
            access_token="tok",
            http_client=client,
        )
        # Must tolerate httpx.InvalidURL (not a subclass of HTTPError)
        await adapter.mark_read_and_typing("919876543210", "wamid.in.1")


def test_c1_2_fix1_06_docs_and_env_example_document_defaults() -> None:
    """C1.2-fix1#06: §12 documents DEFAULT_CHANNEL='' (D-080) & TIMEOUT_SEC."""
    spec_path = REPO_ROOT / "docs" / "tech" / "services" / "messaging-gateway.md"
    env_path = REPO_ROOT / ".env.example"

    spec_text = spec_path.read_text(encoding="utf-8")
    env_text = env_path.read_text(encoding="utf-8")

    # Find §12 section
    assert "GATEWAY_WHATSAPP__TIMEOUT_SEC" in spec_text, (
        "messaging-gateway.md §12 must document GATEWAY_WHATSAPP__TIMEOUT_SEC"
    )
    assert "9.0" in spec_text, (
        "messaging-gateway.md §12 must document default 9.0 for TIMEOUT_SEC"
    )
    assert "D-080" in spec_text, (
        "messaging-gateway.md §12 must reference D-080 for DEFAULT_CHANNEL default"
    )
    assert '""' in spec_text or "empty" in spec_text.lower(), (
        "messaging-gateway.md §12 must document DEFAULT_CHANNEL default as empty string"
    )

    assert "GATEWAY_WHATSAPP__TIMEOUT_SEC" in env_text, (
        ".env.example must document GATEWAY_WHATSAPP__TIMEOUT_SEC"
    )
    assert "9.0" in env_text, (
        ".env.example must include default 9.0 for GATEWAY_WHATSAPP__TIMEOUT_SEC"
    )
