"""Unit tests for FakeWhatsAppAdapter local media URL resolution (Task 5.1-fix1)."""

from __future__ import annotations

import pytest
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)

pytestmark = pytest.mark.asyncio


async def test_e2e_fix1_1_fake_whatsapp_resolves_configured_media_base_url() -> None:
    """e2e#fix1-1: normal media IDs use fake_media_base_url; error IDs stay bad."""
    adapter = FakeWhatsAppAdapter(fake_media_base_url="http://media-fixture:8089/")

    ok_info = await adapter.resolve_media_download("media_ok_123")
    assert ok_info.ok is True
    assert ok_info.source is not None
    assert ok_info.source.source_url == "http://media-fixture:8089/media_ok_123"
    assert ok_info.source.mime_type == "audio/ogg"

    err_info = await adapter.resolve_media_download("force_media_fetch_error_invalid")
    assert err_info.ok is False
    assert err_info.source is None


async def test_e2e_fix1_1_fake_whatsapp_defaults_to_unreachable_url() -> None:
    """e2e#fix1-1: without fake_media_base_url, keeps legacy default URL."""
    adapter = FakeWhatsAppAdapter()
    info = await adapter.resolve_media_download("media_abc")
    assert info.ok is True
    assert info.source is not None
    assert info.source.source_url == "https://fake.whatsapp.test/media/media_abc"
