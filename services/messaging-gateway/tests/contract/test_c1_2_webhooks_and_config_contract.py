"""Contract tests for C1.2: parameterized webhooks, settings & unknown channel 404.

Covers: CHG-001#1-#3, CHG-001#9, messaging-gateway#19, CHG-001#same-1.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp import (
    WhatsAppSettings,
    build_whatsapp_adapter,
)
from messaging_gateway.adapters.providers.whatsapp.fake import FakeWhatsAppAdapter
from messaging_gateway.bootstrap import build_container
from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.errors import WebhookChallengeUnsupportedError
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)
from messaging_gateway.main import create_app
from messaging_gateway.settings import GatewaySettings

REPO_ROOT = Path(__file__).resolve().parents[4]

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_c1_2_contract",
    "X-Turn-Id": "trn_c1_2_contract",
}

ADMIN_HEADERS = {
    "X-Admin-Api-Key": "admin-secret",
    "X-Operator-Id": "ops-c1-2",
    "X-Trace-Id": "trc_c1_2_admin",
}


def _sign(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _settings(*, default_channel: str = "whatsapp") -> GatewaySettings:
    return GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
        default_channel=default_channel,
    )


def _assert_error_envelope(payload: dict[str, Any]) -> None:
    assert payload.get("schema_version") == "1.0"
    assert isinstance(payload.get("status"), str)
    assert isinstance(payload.get("trace_id"), str) and payload["trace_id"]
    err = payload.get("error")
    assert isinstance(err, dict)
    assert isinstance(err.get("code"), str)
    assert isinstance(err.get("message"), str)


class _NoChallengeSmsAdapter:
    channel_name: str = "sms"
    session_window_hours: int | None = None

    def normalize_user_id(self, raw_id: str) -> str:
        return raw_id.strip().lower()

    def validate_outbound(self, command: SendMessageCommand) -> None:
        _ = command

    def verify_challenge(self, query_params: Mapping[str, str]) -> str:
        _ = query_params
        raise WebhookChallengeUnsupportedError(self.channel_name)

    def verify_webhook_signature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool:
        _ = (headers, raw_body)
        return True

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        _ = payload
        return []

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaResolveResult:
        return MediaResolveResult(
            ok=True,
            source=MediaSourceInfo(
                source_url=f"https://sms.test/{provider_media_id}",
                auth_header="",
                mime_type="audio/ogg",
            ),
        )

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        _ = (channel_user_id, text)
        return ProviderSendResult(status="Accepted", provider_message_id="sms.1")

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        _ = (channel_user_id, audio_bytes, mime_type)
        return ProviderSendResult(status="Accepted", provider_message_id="sms.2")

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        _ = (channel_user_id, image_bytes, mime_type, caption)
        return ProviderSendResult(status="Accepted", provider_message_id="sms.3")

    async def send_interactive(
        self, channel_user_id: str, interactive: InteractivePayload
    ) -> ProviderSendResult:
        _ = (channel_user_id, interactive)
        return ProviderSendResult(status="Accepted", provider_message_id="sms.4")

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        _ = (channel_user_id, provider_message_id)


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")


@pytest.mark.asyncio
async def test_chg_001_1_2_3_parameterized_webhooks_contract() -> None:
    """CHG-001#1, #2, #3: /v1/webhooks/{channel} handles 200, 404, 405, 403, 401."""
    wa = FakeWhatsAppAdapter(verify_token="verify-ok", app_secret="app-secret")
    sms = _NoChallengeSmsAdapter()
    registry = ChannelAdapterRegistry([wa, sms])
    app = create_app(_settings(), adapter_registry=registry)
    body = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # CHG-001#1: whatsapp GET 200 & POST 200
        get_ok = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-ok",
                "hub.challenge": "ch-999",
            },
        )
        assert get_ok.status_code == 200
        assert get_ok.headers["content-type"].startswith("text/plain")
        assert get_ok.text == "ch-999"

        post_ok = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(body, "app-secret"),
            },
        )
        assert post_ok.status_code == 200
        assert post_ok.json()["status"] == "Success"

        # CHG-001#1: unknown channel GET/POST -> 404 ErrorEnvelope
        get_unk = await client.get("/v1/webhooks/unknown")
        assert get_unk.status_code == 404
        _assert_error_envelope(get_unk.json())

        post_unk = await client.post(
            "/v1/webhooks/unknown",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert post_unk.status_code == 404
        _assert_error_envelope(post_unk.json())

        # CHG-001#2: sms GET challenge unsupported -> 405 Method Not Allowed
        get_sms = await client.get("/v1/webhooks/sms")
        assert get_sms.status_code == 405
        assert get_sms.json()["status"] == "Method Not Allowed"
        _assert_error_envelope(get_sms.json())

        # CHG-001#3: wrong verify token -> 403; bad/missing sig -> 401
        get_bad = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "ch-999",
            },
        )
        assert get_bad.status_code == 403
        _assert_error_envelope(get_bad.json())

        post_bad = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=bad",
            },
        )
        assert post_bad.status_code == 401
        _assert_error_envelope(post_bad.json())

        post_missing = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert post_missing.status_code == 401
        _assert_error_envelope(post_missing.json())


def test_chg_001_9_settings_fail_fast_and_deploy_env_refs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CHG-001#9: GatewaySettings has no whatsapp_*; fail-fast; deploy env vars."""
    # GatewaySettings has default_channel and NO whatsapp_* fields
    field_names = set(GatewaySettings.model_fields.keys())
    assert "default_channel" in field_names
    wa_fields = [f for f in field_names if f.startswith("whatsapp_")]
    assert not wa_fields, (
        f"GatewaySettings must not have whatsapp_* fields: {wa_fields}"
    )

    # build_container() fails fast when DEFAULT_CHANNEL is not registered
    monkeypatch.setenv("GATEWAY_WHATSAPP__MODE", "fake")
    with pytest.raises(ValueError, match="unknown_ch"):
        build_container(_settings(default_channel="unknown_ch"))

    # build_whatsapp_adapter() fails fast when mode=real & required secrets empty
    with pytest.raises(ValueError):
        build_whatsapp_adapter(
            WhatsAppSettings(
                mode="real",
                verify_token="",
                app_secret="",
                phone_number_id="",
                access_token="",
            )
        )

    # Deploy/env files use GATEWAY_WHATSAPP__* and no stale flat WHATSAPP_* vars
    stale_vars = (
        "WHATSAPP_MODE",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_API_BASE_URL",
        "WHATSAPP_API_VERSION",
        "FAKE_WHATSAPP_MEDIA_BASE_URL",
    )
    for rel in (
        ".env.example",
        "docker-compose.yml",
        "tests/e2e/docker-compose.e2e.yml",
        "tests/e2e/conftest.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "GATEWAY_WHATSAPP__" in text, f"{rel} missing GATEWAY_WHATSAPP__*"
        for stale in stale_vars:
            assert stale not in text, f"{rel} still references stale var {stale}"


@pytest.mark.asyncio
async def test_messaging_gateway_19_unknown_channel_404_across_endpoints() -> None:
    """messaging-gateway#19: Unknown channel returns 404 on all 5 endpoints."""
    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    app = create_app(_settings(default_channel="whatsapp"), adapter_registry=registry)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_msg = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-unk-1"},
            json={
                "channel": "nonexistent",
                "channel_user_id": "u1",
                "message_type": "text",
                "text": "hi",
            },
        )
        assert r_msg.status_code == 404
        _assert_error_envelope(r_msg.json())

        r_typ = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "nonexistent", "channel_user_id": "u1"},
        )
        assert r_typ.status_code == 404
        _assert_error_envelope(r_typ.json())

        r_reach = await client.get(
            "/v1/users/nonexistent/u1/reachability",
            headers=INTERNAL_HEADERS,
        )
        assert r_reach.status_code == 404
        _assert_error_envelope(r_reach.json())

        r_blk = await client.post(
            "/v1/admin/blocklist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43210",
                "channel": "nonexistent",
            },
        )
        assert r_blk.status_code == 404
        _assert_error_envelope(r_blk.json())

        r_alw = await client.post(
            "/v1/admin/allowlist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43210",
                "is_tester": True,
                "channel": "nonexistent",
            },
        )
        assert r_alw.status_code == 404
        _assert_error_envelope(r_alw.json())

        # C1.2-fix1#05: omitted channel falls back to DEFAULT_CHANNEL normalizer
        from types import TracebackType

        from messaging_gateway.application.admin_use_cases import (
            ManageAllowlistUseCase,
            ManageBlocklistUseCase,
        )
        from messaging_gateway.domain.entities import AllowlistEntry, BlocklistEntry

        stored_blocklist: dict[str, BlocklistEntry] = {}
        stored_allowlist: dict[str, AllowlistEntry] = {}

        class _FakeBlockRepo:
            async def upsert(
                self, channel_user_id: str, reason: str | None, created_by: str
            ) -> BlocklistEntry:
                entry = BlocklistEntry(
                    id="blk_1",
                    channel_user_id=channel_user_id,
                    reason=reason,
                    created_by=created_by,
                )
                stored_blocklist[channel_user_id] = entry
                return entry

            async def remove(self, channel_user_id: str) -> bool:
                return stored_blocklist.pop(channel_user_id, None) is not None

        class _FakeAllowRepo:
            async def upsert(
                self,
                channel_user_id: str,
                is_tester: bool,
                note: str | None,
                updated_by: str,
            ) -> AllowlistEntry:
                entry = AllowlistEntry(
                    id="alw_1",
                    channel_user_id=channel_user_id,
                    is_tester=is_tester,
                    note=note,
                    updated_by=updated_by,
                )
                stored_allowlist[channel_user_id] = entry
                return entry

            async def remove(self, channel_user_id: str) -> bool:
                return stored_allowlist.pop(channel_user_id, None) is not None

        class _FakeAdminUoW:
            def __init__(self) -> None:
                self.blocklist = _FakeBlockRepo()
                self.allowlist = _FakeAllowRepo()

            async def __aenter__(self) -> _FakeAdminUoW:
                return self

            async def __aexit__(
                self,
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> None:
                _ = (exc_type, exc_val, exc_tb)

            async def commit(self) -> None:
                return None

        app.state.container.manage_blocklist = ManageBlocklistUseCase(
            lambda: _FakeAdminUoW(),  # type: ignore[arg-type,return-value]
            registry,
            default_channel="whatsapp",
        )
        app.state.container.manage_allowlist = ManageAllowlistUseCase(
            lambda: _FakeAdminUoW(),  # type: ignore[arg-type,return-value]
            registry,
            default_channel="whatsapp",
        )

        r_blk_default = await client.post(
            "/v1/admin/blocklist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43210",
            },
        )
        assert r_blk_default.status_code == 200
        assert r_blk_default.json()["status"] == "Success"
        assert "919876543210" in stored_blocklist

        r_alw_default = await client.post(
            "/v1/admin/allowlist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43210",
                "is_tester": True,
            },
        )
        assert r_alw_default.status_code == 200
        assert r_alw_default.json()["status"] == "Success"
        assert "919876543210" in stored_allowlist


@pytest.mark.asyncio
async def test_chg_001_same_1_interactive_validation_422_vs_400_and_200() -> None:
    """CHG-001#same-1: Valid=200, malformed shape=422, 4 buttons=400."""
    from types import TracebackType

    from messaging_gateway.application.send_message_use_case import SendMessageUseCase
    from messaging_gateway.domain.entities import (
        ChannelSessionState,
        OutboundMessage,
    )
    from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG

    class _DummyBlock:
        async def exists(self, channel_user_id: str) -> bool:
            _ = channel_user_id
            return False

    class _DummySession:
        def __init__(self) -> None:
            self.now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)

        async def get(
            self, channel: str, channel_user_id: str
        ) -> ChannelSessionState | None:
            return ChannelSessionState(
                channel=channel,
                channel_user_id=channel_user_id,
                last_inbound_at=self.now,
                last_activity_at=self.now,
            )

        async def upsert(self, state: ChannelSessionState) -> None:
            _ = state

    class _DummyConfig:
        async def get_all(self) -> dict[str, Any]:
            return dict(DEFAULT_SERVICE_CONFIG)

    class _DummyOutbound:
        def __init__(self) -> None:
            self.rows: dict[str, OutboundMessage] = {}

        async def try_reserve_pending(self, record: OutboundMessage) -> bool:
            if record.idempotency_key in self.rows:
                return False
            self.rows[record.idempotency_key] = record
            return True

        async def get_by_idempotency_key(
            self, idempotency_key: str
        ) -> OutboundMessage | None:
            return self.rows.get(idempotency_key)

        async def update_outcome(self, message_id: str, **kwargs: Any) -> None:
            _ = (message_id, kwargs)

    class _DummyUoW:
        def __init__(self, outbound: _DummyOutbound) -> None:
            self.blocklist = _DummyBlock()
            self.sessions = _DummySession()
            self.config = _DummyConfig()
            self.outbound = outbound

        async def __aenter__(self) -> _DummyUoW:
            return self

        async def __aexit__(
            self,
            exc_type: type[BaseException] | None,
            exc_val: BaseException | None,
            exc_tb: TracebackType | None,
        ) -> None:
            _ = (exc_type, exc_val, exc_tb)

        async def commit(self) -> None:
            return None

    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    app = create_app(_settings(), adapter_registry=registry)
    outbound = _DummyOutbound()
    app.state.container.send_message = SendMessageUseCase(
        lambda: _DummyUoW(outbound),  # type: ignore[arg-type,return-value]
        registry,
        app.state.container.media_storage_client,
        app.state.container.alert_sink,
        app.state.container.metrics,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) valid buttons -> 200 Accepted
        ok = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "int-ok-1"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "Choose one",
                    "buttons": [{"id": "b1", "title": "Yes"}],
                },
            },
        )
        assert ok.status_code == 200
        assert ok.json()["status"] == "Accepted"

        # (b) malformed interactive shape (missing buttons) -> 422
        bad_shape = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "int-bad-1"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "interactive",
                "interactive": {"subtype": "buttons", "body_text": "Missing buttons"},
            },
        )
        assert bad_shape.status_code == 422
        _assert_error_envelope(bad_shape.json())

        # (c) 4 buttons (exceeds WhatsApp limit of 3) -> 400 Invalid Input
        too_many = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "int-bad-2"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "Too many",
                    "buttons": [{"id": f"b{i}", "title": f"Opt {i}"} for i in range(4)],
                },
            },
        )
        assert too_many.status_code == 400
        assert too_many.json()["status"] == "Invalid Input"
        _assert_error_envelope(too_many.json())
