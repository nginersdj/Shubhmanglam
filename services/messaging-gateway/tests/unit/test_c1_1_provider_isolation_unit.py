"""Unit tests for C1.1: domain DTOs, ChannelAdapterRegistry & whatsapp subpackage."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.providers.registry import (
    ChannelAdapterRegistry,
    DuplicateChannelError,
    UnknownChannelError,
)
from messaging_gateway.adapters.providers.whatsapp import (
    FakeWhatsAppAdapter,
    WhatsAppAdapter,
    WhatsAppSettings,
    build_whatsapp_adapter,
)
from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
)
from messaging_gateway.domain.errors import InvalidGatewayInputError
from messaging_gateway.domain.messages import (
    InteractiveButtonItem,
    InteractiveButtonsPayload,
    InteractiveCtaUrlPayload,
    InteractiveFlowFormPayload,
    InteractiveListItem,
    InteractiveListPayload,
    MediaResolveResult,
    SendMessageCommand,
)
from pydantic import ValidationError
from shared.errors import DomainError


def _sign_whatsapp_body(secret: str, raw_body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


# ---------------------------------------------------------------------------
# CHG-001#8a & CHG-001#8b — Typed domain interactive payloads & commands
# ---------------------------------------------------------------------------


def test_chg_001_8a_valid_interactive_subtypes_and_send_command() -> None:
    """CHG-001#8a: All 4 interactive subtypes validate and discriminate on subtype."""
    buttons_cmd = SendMessageCommand.model_validate(
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "interactive",
            "interactive": {
                "subtype": "buttons",
                "body_text": "Pick one",
                "header_text": "Options",
                "footer_text": "ShubhManglam",
                "buttons": [{"id": "b1", "title": "Yes"}, {"id": "b2", "title": "No"}],
            },
        }
    )
    assert isinstance(buttons_cmd.interactive, InteractiveButtonsPayload)
    assert len(buttons_cmd.interactive.buttons) == 2

    list_cmd = SendMessageCommand.model_validate(
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "interactive",
            "interactive": {
                "subtype": "list",
                "body_text": "Choose a topic",
                "list_button_text": "View",
                "list_items": [
                    {"id": "l1", "title": "Career", "description": "Job guidance"}
                ],
            },
        }
    )
    assert isinstance(list_cmd.interactive, InteractiveListPayload)
    assert list_cmd.interactive.list_items[0].description == "Job guidance"

    cta_cmd = SendMessageCommand.model_validate(
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "interactive",
            "interactive": {
                "subtype": "cta_url",
                "body_text": "Pay now",
                "cta_display_text": "Open Link",
                "cta_url": "https://pay.example.com/123",
            },
        }
    )
    assert isinstance(cta_cmd.interactive, InteractiveCtaUrlPayload)
    assert cta_cmd.interactive.cta_url == "https://pay.example.com/123"

    flow_cmd = SendMessageCommand.model_validate(
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "interactive",
            "interactive": {
                "subtype": "flow_form",
                "body_text": "Enter birth details",
                "flow_id": "flow_123",
                "flow_cta": "Start",
                "flow_token": "tok_abc",
                "flow_screen": "BIRTH",
                "flow_data": {"locale": "hi"},
            },
        }
    )
    assert isinstance(flow_cmd.interactive, InteractiveFlowFormPayload)
    assert flow_cmd.interactive.flow_id == "flow_123"
    assert flow_cmd.interactive.flow_data == {"locale": "hi"}


@pytest.mark.parametrize(
    "bad_interactive",
    [
        {"subtype": "unknown_kind", "body_text": "Hi"},
        {"subtype": "buttons", "body_text": "Hi"},
        {"subtype": "buttons", "body_text": "Hi", "buttons": []},
        {
            "subtype": "list",
            "body_text": "Hi",
            "list_button_text": "Go",
            "list_items": [],
        },
        {"subtype": "cta_url", "body_text": "Hi", "cta_display_text": "Open"},
        {"subtype": "flow_form", "body_text": "Hi", "flow_id": "f1"},
        {"subtype": "buttons", "body_text": "Hi", "buttons": "not-a-list"},
    ],
)
def test_chg_001_8b_malformed_interactive_shapes_raise_validation_error(
    bad_interactive: dict[str, Any],
) -> None:
    """CHG-001#8b: Malformed interactive shapes raise Pydantic ValidationError (422)."""
    with pytest.raises(ValidationError):
        SendMessageCommand.model_validate(
            {
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "interactive",
                "interactive": bad_interactive,
            }
        )


# ---------------------------------------------------------------------------
# CHG-001#8c — WhatsAppAdapter.validate_outbound provider limits
# ---------------------------------------------------------------------------


def test_chg_001_8c_whatsapp_validate_outbound_limits() -> None:
    """CHG-001#8c: Provider limit violations raise InvalidGatewayInputError (400)."""
    adapter = WhatsAppAdapter(phone_number_id="12345", access_token="tok")

    # Valid commands do not raise
    adapter.validate_outbound(
        SendMessageCommand(
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            text="Namaste",
        )
    )

    # >3 buttons
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveButtonsPayload(
                    subtype="buttons",
                    body_text="Too many",
                    buttons=[
                        InteractiveButtonItem(id=f"b{i}", title=f"Opt {i}")
                        for i in range(4)
                    ],
                ),
            )
        )

    # >10 list items
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveListPayload(
                    subtype="list",
                    body_text="Too many items",
                    list_button_text="Open",
                    list_items=[
                        InteractiveListItem(id=f"l{i}", title=f"Item {i}")
                        for i in range(11)
                    ],
                ),
            )
        )

    # non-HTTPS cta_url
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveCtaUrlPayload(
                    subtype="cta_url",
                    body_text="Insecure link",
                    cta_display_text="Open",
                    cta_url="http://example.com/pay",
                ),
            )
        )

    # text > 4096 chars
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="text",
                text="a" * 4097,
            )
        )

    # caption > 1024 chars
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="image",
                media_id="med_01",
                caption="c" * 1025,
            )
        )

    # missing required fields per message_type
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="text",
            )
        )
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="voice",
            )
        )
    with pytest.raises(InvalidGatewayInputError):
        adapter.validate_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
            )
        )


# ---------------------------------------------------------------------------
# CHG-001#6a, 6b, 6c, 6d — Media resolution & send failure semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chg_001_6a_resolve_media_download_returns_structured_errors() -> None:
    """CHG-001#6a: timeout/5xx -> retryable=True; 4xx/missing url -> retryable=False."""

    async def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(timeout_handler)
    ) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        res = await adapter.resolve_media_download("media_1")
        assert isinstance(res, MediaResolveResult)
        assert res.ok is False
        assert res.retryable is True
        assert res.error_code
        assert res.source is None

    async def server_err_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "unavailable"}})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(server_err_handler)
    ) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        res = await adapter.resolve_media_download("media_2")
        assert res.ok is False
        assert res.retryable is True
        assert res.source is None

    async def client_err_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "not found"}})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(client_err_handler)
    ) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        res = await adapter.resolve_media_download("media_3")
        assert res.ok is False
        assert res.retryable is False
        assert res.source is None

    async def missing_url_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"mime_type": "audio/ogg"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(missing_url_handler)
    ) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        res = await adapter.resolve_media_download("media_4")
        assert res.ok is False
        assert res.retryable is False
        assert res.source is None


@pytest.mark.asyncio
async def test_chg_001_6b_resolve_media_download_success() -> None:
    """CHG-001#6b: Valid metadata returns MediaResolveResult(ok=True, source=...)."""

    async def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "url": "https://lookaside.fbsbx.com/file/abc",
                "mime_type": "audio/ogg",
                "sha256": "deadbeef",
                "file_size": 1024,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        res = await adapter.resolve_media_download("media_ok")
        assert res.ok is True
        assert res.retryable is False
        assert res.error_code is None
        assert isinstance(res.source, MediaSourceInfo)
        assert res.source.source_url == "https://lookaside.fbsbx.com/file/abc"
        assert res.source.mime_type == "audio/ogg"
        assert res.source.auth_header == "Bearer tok"


@pytest.mark.asyncio
async def test_chg_001_6c_upload_failure_returns_failed_not_uncertain() -> None:
    """CHG-001#6c: Media upload failure returns Failed (never Uncertain)."""

    async def upload_timeout(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            raise httpx.ReadTimeout("upload timed out")
        return httpx.Response(200, json={"messages": [{"id": "wamid.ok"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(upload_timeout)
    ) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        voice_res = await adapter.send_voice("919876543210", b"ogg", "audio/ogg")
        assert voice_res.status == "Failed"
        img_res = await adapter.send_image("919876543210", b"png", "image/png", "cap")
        assert img_res.status == "Failed"

    async def upload_500(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(500, json={"error": {"message": "boom"}})
        return httpx.Response(200, json={"messages": [{"id": "wamid.ok"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upload_500)) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        voice_res = await adapter.send_voice("919876543210", b"ogg", "audio/ogg")
        assert voice_res.status == "Failed"


@pytest.mark.asyncio
async def test_chg_001_6d_message_post_timeout_returns_uncertain() -> None:
    """CHG-001#6d: Post-upload message send timeout returns Uncertain (D-014)."""

    async def post_timeout(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "wa_med_123"})
        raise httpx.ReadTimeout("send timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(post_timeout)) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        text_res = await adapter.send_text("919876543210", "hello")
        assert text_res.status == "Uncertain"

        voice_res = await adapter.send_voice("919876543210", b"ogg", "audio/ogg")
        assert voice_res.status == "Uncertain"

        img_res = await adapter.send_image("919876543210", b"png", "image/png", "cap")
        assert img_res.status == "Uncertain"

        interactive_res = await adapter.send_interactive(
            "919876543210",
            InteractiveButtonsPayload(
                subtype="buttons",
                body_text="Choose",
                buttons=[InteractiveButtonItem(id="b1", title="One")],
            ),
        )
        assert interactive_res.status == "Uncertain"


# ---------------------------------------------------------------------------
# CHG-001#7 — Best-effort mark_read_and_typing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chg_001_7_mark_read_and_typing_tolerates_errors() -> None:
    """CHG-001#7: HTTP 500 or network error during typing indicator does not raise."""

    async def err_500(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "fail"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_500)) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        await adapter.mark_read_and_typing("919876543210", "wamid.1")

    async def net_err(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection dropped")

    async with httpx.AsyncClient(transport=httpx.MockTransport(net_err)) as client:
        adapter = WhatsAppAdapter(
            phone_number_id="12345", access_token="tok", http_client=client
        )
        await adapter.mark_read_and_typing("919876543210", "wamid.2")


# ---------------------------------------------------------------------------
# C1.1#reg — ChannelAdapterRegistry
# ---------------------------------------------------------------------------


def test_c1_1_reg_channel_adapter_registry() -> None:
    """C1.1#reg: register, list, get by channel; errors on duplicate and unknown."""
    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])

    assert registry.list_channels() == ["whatsapp"]
    assert registry.get("whatsapp") is wa

    with pytest.raises(UnknownChannelError) as exc_info:
        registry.get("telegram")
    assert exc_info.value.http_status == 404

    with pytest.raises(DuplicateChannelError):
        registry.register(FakeWhatsAppAdapter())


# ---------------------------------------------------------------------------
# C1.1#wa-auth — Challenge verification & HMAC-SHA256 signature verification
# ---------------------------------------------------------------------------


def test_c1_1_wa_auth_challenge_and_signature() -> None:
    """C1.1#wa-auth: verify_challenge (200/403) and verify_webhook_signature."""
    adapter = WhatsAppAdapter(verify_token="secret-tok", app_secret="app-sec")

    challenge = adapter.verify_challenge(
        {
            "hub.mode": "subscribe",
            "hub.verify_token": "secret-tok",
            "hub.challenge": "123456",
        }
    )
    assert challenge == "123456"

    with pytest.raises(DomainError) as bad_tok:
        adapter.verify_challenge(
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong-tok",
                "hub.challenge": "123456",
            }
        )
    assert bad_tok.value.http_status == 403

    with pytest.raises(DomainError) as missing_mode:
        adapter.verify_challenge(
            {"hub.verify_token": "secret-tok", "hub.challenge": "123456"}
        )
    assert missing_mode.value.http_status == 403

    body = json.dumps({"entry": []}).encode("utf-8")
    valid_sig = _sign_whatsapp_body("app-sec", body)
    assert (
        adapter.verify_webhook_signature({"X-Hub-Signature-256": valid_sig}, body)
        is True
    )
    assert (
        adapter.verify_webhook_signature({"X-Hub-Signature-256": "sha256=bad"}, body)
        is False
    )
    assert adapter.verify_webhook_signature({}, body) is False


# ---------------------------------------------------------------------------
# C1.1#wa-norm — User ID normalization & session window
# ---------------------------------------------------------------------------


def test_c1_1_wa_norm_user_id_and_window() -> None:
    """C1.1#wa-norm: Digits-only E.164 without '+' and 24h session window."""
    adapter = WhatsAppAdapter()
    assert adapter.session_window_hours == 24
    assert adapter.normalize_user_id("+91 98765-43210") == "919876543210"
    assert adapter.normalize_user_id("(91) 9876543210") == "919876543210"
    assert adapter.normalize_user_id("919876543210") == "919876543210"


# ---------------------------------------------------------------------------
# C1.1#wa-parse — Webhook parsing & flow_reply normalization
# ---------------------------------------------------------------------------


def test_c1_1_wa_parse_webhook_events_and_flow_reply() -> None:
    """C1.1#wa-parse: Parses text, voice, button/list/nfm_reply, and delivery events."""
    adapter = WhatsAppAdapter()
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "id": "wamid.txt",
                                    "from": "+91 98765-43210",
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "Hello"},
                                },
                                {
                                    "id": "wamid.aud",
                                    "from": "919876543210",
                                    "timestamp": "1700000001",
                                    "type": "audio",
                                    "audio": {
                                        "id": "media_99",
                                        "mime_type": "audio/ogg",
                                    },
                                },
                                {
                                    "id": "wamid.btn",
                                    "from": "919876543210",
                                    "timestamp": "1700000002",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "button_reply",
                                        "button_reply": {"id": "b1", "title": "Yes"},
                                    },
                                },
                                {
                                    "id": "wamid.lst",
                                    "from": "919876543210",
                                    "timestamp": "1700000003",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "list_reply",
                                        "list_reply": {
                                            "id": "l1",
                                            "title": "Career",
                                            "description": "Work",
                                        },
                                    },
                                },
                                {
                                    "id": "wamid.flw",
                                    "from": "919876543210",
                                    "timestamp": "1700000004",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "nfm_reply",
                                        "nfm_reply": {
                                            "body": "Submitted",
                                            "response_json": json.dumps(
                                                {
                                                    "flow_token": "ft_1",
                                                    "dob": "1995-01-01",
                                                }
                                            ),
                                        },
                                    },
                                },
                            ],
                            "statuses": [
                                {
                                    "id": "wamid.out1",
                                    "status": "delivered",
                                    "timestamp": "1700000010",
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }

    events = adapter.parse_webhook(payload)
    inbound = [e for e in events if isinstance(e, NormalizedInboundEvent)]
    deliveries = [e for e in events if isinstance(e, NormalizedDeliveryEvent)]

    assert len(inbound) == 5
    assert len(deliveries) == 1

    txt, aud, btn, lst, flw = inbound
    assert txt.modality == "text"
    assert txt.text == "Hello"
    assert txt.channel_user_id == "919876543210"

    assert aud.modality == "voice"
    assert aud.provider_media_id == "media_99"

    assert btn.modality == "interactive"
    assert btn.interactive_reply == {
        "reply_type": "button_reply",
        "id": "b1",
        "title": "Yes",
    }

    assert lst.modality == "interactive"
    assert lst.interactive_reply == {
        "reply_type": "list_reply",
        "id": "l1",
        "title": "Career",
        "description": "Work",
    }

    assert flw.modality == "interactive"
    assert flw.interactive_reply is not None
    assert flw.interactive_reply["reply_type"] == "flow_response"
    assert flw.interactive_reply["flow_token"] == "ft_1"
    assert flw.interactive_reply["response_json"]["dob"] == "1995-01-01"

    assert deliveries[0].provider_message_id == "wamid.out1"
    assert deliveries[0].status == "Delivered"


# ---------------------------------------------------------------------------
# C1.1#wa-settings — WhatsAppSettings & build_whatsapp_adapter
# ---------------------------------------------------------------------------


def test_c1_1_wa_settings_and_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    """C1.1#wa-settings: Loads GATEWAY_WHATSAPP__* and builds fake or real adapter."""
    monkeypatch.setenv("GATEWAY_WHATSAPP__MODE", "fake")
    monkeypatch.setenv("GATEWAY_WHATSAPP__VERIFY_TOKEN", "vt_1")
    monkeypatch.setenv("GATEWAY_WHATSAPP__APP_SECRET", "as_1")
    monkeypatch.setenv(
        "GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL", "http://media-fixture:8089"
    )

    cfg = WhatsAppSettings()
    assert cfg.mode == "fake"
    assert cfg.verify_token == "vt_1"
    assert cfg.app_secret == "as_1"
    assert cfg.fake_media_base_url == "http://media-fixture:8089"

    fake_adapter = build_whatsapp_adapter(cfg)
    assert isinstance(fake_adapter, FakeWhatsAppAdapter)

    monkeypatch.setenv("GATEWAY_WHATSAPP__MODE", "real")
    monkeypatch.setenv("GATEWAY_WHATSAPP__PHONE_NUMBER_ID", "1234567890")
    monkeypatch.setenv("GATEWAY_WHATSAPP__ACCESS_TOKEN", "eaab_test_token")
    real_cfg = WhatsAppSettings()
    real_adapter = build_whatsapp_adapter(real_cfg)
    assert isinstance(real_adapter, WhatsAppAdapter)


# ---------------------------------------------------------------------------
# C1.1#wa-fake — FakeWhatsAppAdapter MediaResolveResult
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c1_1_wa_fake_resolve_media_download() -> None:
    """C1.1#wa-fake: normal ID uses fake_media_base_url; error ID returns ok=False."""
    adapter = FakeWhatsAppAdapter(fake_media_base_url="http://media-fixture:8089/")

    ok_res = await adapter.resolve_media_download("media_ok_123")
    assert isinstance(ok_res, MediaResolveResult)
    assert ok_res.ok is True
    assert ok_res.source is not None
    assert ok_res.source.source_url == "http://media-fixture:8089/media_ok_123"
    assert ok_res.source.mime_type == "audio/ogg"

    err_res = await adapter.resolve_media_download("force_media_fetch_error_invalid")
    assert isinstance(err_res, MediaResolveResult)
    assert err_res.ok is False
    assert err_res.source is None
