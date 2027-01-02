"""Golden behaviour baseline contract tests for CHG-004 (messaging-gateway).

Records observable behaviour on the untouched code before C4.2-C4.14 refactoring.
Covers: C4.1-01..C4.1-32, C4.1-34, C4.1-35, C4.1-36, C4.1-37.
(C4.1-33 and C4.1-33b require live Postgres on :5433 and are not in this file.)
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import httpx
import pytest
import structlog
from messaging_gateway.adapters.clients.brain_client import HttpConversationBrainClient
from messaging_gateway.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from messaging_gateway.adapters.clients.voice_speech_client import HttpVoiceSpeechClient
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp import (
    WhatsAppAdapter,
    WhatsAppSettings,
    build_whatsapp_adapter,
)
from messaging_gateway.adapters.providers.whatsapp.fake import FakeWhatsAppAdapter
from messaging_gateway.application.admin_use_cases import (
    GetConfigUseCase,
    GetMetricsUseCase,
    ManageAllowlistUseCase,
    ManageBlocklistUseCase,
    PatchConfigUseCase,
)
from messaging_gateway.application.check_reachability_use_case import (
    CheckReachabilityUseCase,
)
from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import FlushBurstUseCase
from messaging_gateway.application.ingest_webhook_use_case import IngestWebhookUseCase
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.application.send_message_use_case import SendMessageUseCase
from messaging_gateway.application.show_activity_use_case import ShowActivityUseCase
from messaging_gateway.bootstrap import build_container
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    OutboundMessage,
    OutboxEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.messages import (
    InteractiveButtonItem,
    InteractiveButtonsPayload,
    InteractiveCtaUrlPayload,
    InteractiveFlowFormPayload,
    InteractiveListItem,
    InteractiveListPayload,
    MediaResolveResult,
)
from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG
from messaging_gateway.main import create_app
from messaging_gateway.ports.clients import (
    BrainDeliveryResult,
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
    SttResult,
)
from messaging_gateway.worker import tasks as worker_tasks
from shared.config_store import RuntimeConfigStore

from ._golden_helpers import (  # type: ignore[import-not-found]
    ADMIN_HEADERS,
    BASE_NOW,
    INTERNAL_HEADERS,
    GoldenClock,
    GoldenGatewayState,
    GoldenGatewayUnitOfWork,
    InMemorySharedConfigRepo,
    NoChallengeMockAdapter,
    RecordingAlertSink,
    ScriptedBrainClient,
    ScriptedMediaStorageClient,
    ScriptedVoiceSpeechClient,
    assert_golden,
    build_test_settings,
    serialize_alert,
    serialize_buffer,
    serialize_item,
    serialize_outbox,
    serialize_session,
    sign_whatsapp,
    wa_webhook_payload,
)


@pytest.fixture(autouse=True)
def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    monkeypatch.setenv("GATEWAY_WHATSAPP__MODE", "fake")


def _wire_app(
    *,
    state: GoldenGatewayState,
    clock: GoldenClock,
    wa: FakeWhatsAppAdapter | None = None,
    extra_adapters: list[Any] | None = None,
    media_client: Any | None = None,
    voice_client: Any | None = None,
    brain_client: Any | None = None,
    alert_sink: RecordingAlertSink | None = None,
) -> tuple[Any, FakeWhatsAppAdapter, RecordingAlertSink]:
    whatsapp = wa or FakeWhatsAppAdapter(
        verify_token="verify-ok", app_secret="app-secret"
    )
    adapters: list[Any] = [whatsapp, *(extra_adapters or [])]
    registry = ChannelAdapterRegistry(adapters)
    app = create_app(build_test_settings(), adapter_registry=registry)
    alerts = alert_sink or RecordingAlertSink()
    container = app.state.container
    uow_factory = lambda: GoldenGatewayUnitOfWork(state)  # noqa: E731

    async def _cfg() -> dict[str, Any]:
        return dict(state.config)

    container.ingest_webhook = IngestWebhookUseCase(
        uow_factory,
        registry,
        clock=clock,
        config_provider=_cfg,
        metrics=container.metrics,
    )
    container.send_message = SendMessageUseCase(
        uow_factory,
        registry,
        media_client or ScriptedMediaStorageClient(),
        alerts,
        container.metrics,
        clock=clock,
    )
    container.show_activity = ShowActivityUseCase(uow_factory, registry)
    container.check_reachability = CheckReachabilityUseCase(
        uow_factory,
        registry,
        clock=clock,
        config_provider=_cfg,
    )
    container.fetch_voice_media = FetchVoiceMediaUseCase(
        uow_factory,
        registry,
        media_client or ScriptedMediaStorageClient(),
        alerts,
        clock=clock,
        config_provider=_cfg,
    )
    container.flush_burst = FlushBurstUseCase(
        uow_factory,
        registry,
        voice_client or ScriptedVoiceSpeechClient({}),
        alerts,
        clock=clock,
        config_provider=_cfg,
        metrics=container.metrics,
    )
    container.dispatch_outbox = DispatchOutboxUseCase(
        uow_factory,
        brain_client or ScriptedBrainClient([]),
        alerts,
        clock=clock,
    )
    config_store = RuntimeConfigStore(
        InMemorySharedConfigRepo(dict(state.config)),
        DEFAULT_SERVICE_CONFIG,
        ttl_seconds=30.0,
    )
    container.config_store = config_store
    container.get_config = GetConfigUseCase(config_store)
    container.patch_config = PatchConfigUseCase(config_store)
    container.get_metrics = GetMetricsUseCase(uow_factory, container.metrics)
    container.manage_blocklist = ManageBlocklistUseCase(
        uow_factory, registry, default_channel="whatsapp"
    )
    container.manage_allowlist = ManageAllowlistUseCase(
        uow_factory, registry, default_channel="whatsapp"
    )
    return app, whatsapp, alerts


def _seed_open_session(
    state: GoldenGatewayState,
    user_id: str,
    *,
    channel: str = "whatsapp",
    minutes_ago: int = 5,
    msg_id: str | None = "wamid.seed.1",
) -> None:
    ts = BASE_NOW - timedelta(minutes=minutes_ago)
    state.sessions[(channel, user_id)] = ChannelSessionState(
        channel=channel,
        channel_user_id=user_id,
        last_inbound_at=ts,
        last_activity_at=ts,
        last_inbound_provider_msg_id=msg_id,
        updated_at=ts,
    )


async def _post_signed_webhook(
    client: httpx.AsyncClient, payload: Any, *, raw: bytes | None = None
) -> httpx.Response:
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    return await client.post(
        "/v1/webhooks/whatsapp",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sign_whatsapp(body),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_01_04_webhook_get_challenge() -> None:
    """C4.1-01..C4.1-04: GET /v1/webhooks/{channel} 200, 403, 404, 405."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, _, _ = _wire_app(
        state=state, clock=clock, extra_adapters=[NoChallengeMockAdapter()]
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ok = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-ok",
                "hub.challenge": "chal_123",
            },
        )
        bad_token = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "chal_123",
            },
        )
        bad_mode = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "unsubscribe",
                "hub.verify_token": "verify-ok",
                "hub.challenge": "chal_123",
            },
        )
        unknown = await client.get("/v1/webhooks/unknown")
        unsupported = await client.get("/v1/webhooks/sms")

    assert_golden(
        "c4_1_01_04_webhook_get_challenge",
        {
            "ok": {
                "status": ok.status_code,
                "content_type": ok.headers["content-type"],
                "text": ok.text,
            },
            "bad_token": {"status": bad_token.status_code, "body": bad_token.json()},
            "bad_mode": {"status": bad_mode.status_code, "body": bad_mode.json()},
            "unknown": {"status": unknown.status_code, "body": unknown.json()},
            "unsupported": {
                "status": unsupported.status_code,
                "body": unsupported.json(),
            },
            "buffer_count": len(state.buffers),
            "dedup_count": len(state.dedup),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_05_06_webhook_post_auth_and_json_errors() -> None:
    """C4.1-05, C4.1-06: POST unknown/missing/bad HMAC and malformed/non-dict JSON."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, wa, _ = _wire_app(state=state, clock=clock)
    valid_body = json.dumps(wa_webhook_payload(messages=[])).encode("utf-8")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        unk = await client.post(
            "/v1/webhooks/unknown",
            content=valid_body,
            headers={"Content-Type": "application/json"},
        )
        missing_sig = await client.post(
            "/v1/webhooks/whatsapp",
            content=valid_body,
            headers={"Content-Type": "application/json"},
        )
        bad_sig = await client.post(
            "/v1/webhooks/whatsapp",
            content=valid_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
        malformed = await _post_signed_webhook(client, None, raw=b"{bad-json")
        non_dict_list = await _post_signed_webhook(client, [1, 2])
        non_dict_str = await _post_signed_webhook(client, "hi")

    assert_golden(
        "c4_1_05_06_webhook_post_auth_and_json",
        {
            "unknown": {"status": unk.status_code, "body": unk.json()},
            "missing_sig": {
                "status": missing_sig.status_code,
                "body": missing_sig.json(),
            },
            "bad_sig": {"status": bad_sig.status_code, "body": bad_sig.json()},
            "malformed_json": {
                "status": malformed.status_code,
                "body": malformed.json(),
            },
            "non_dict_list": {
                "status": non_dict_list.status_code,
                "body": non_dict_list.json(),
            },
            "non_dict_str": {
                "status": non_dict_str.status_code,
                "body": non_dict_str.json(),
            },
            "metrics": app.state.container.metrics.snapshot(),
            "buffers": len(state.buffers),
            "dedup": len(state.dedup),
            "sent_texts": wa.sent_texts,
        },
    )


@pytest.mark.asyncio
async def test_c4_1_07_10_webhook_inbound_gating() -> None:
    """C4.1-07..C4.1-10: dedup, blocklist>tester, approved_only, global_pause."""
    ts = int(BASE_NOW.timestamp())
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, wa, _ = _wire_app(state=state, clock=clock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # C4.1-07: duplicate wamid
        dup_payload = wa_webhook_payload(
            messages=[
                {
                    "id": "wamid.dup1",
                    "from": "919111111111",
                    "timestamp": str(ts),
                    "type": "text",
                    "text": {"body": "hello duplicate check"},
                }
            ]
        )
        dup_1 = await _post_signed_webhook(client, dup_payload)
        dup_2 = await _post_signed_webhook(client, dup_payload)

        # C4.1-08: blocked + tester with unnormalized phone
        state.blocklist["919876543210"] = BlocklistEntry(
            id="blk_seed",
            channel_user_id="919876543210",
            reason="abuse",
            created_by="ops",
        )
        state.allowlist["919876543210"] = AllowlistEntry(
            id="alw_seed",
            channel_user_id="919876543210",
            is_tester=True,
            updated_by="ops",
        )
        blocked_resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.blk1",
                        "from": "+91 98765-43210",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "should drop"},
                    }
                ]
            ),
        )

        # C4.1-09: approved_only mode
        state.config["access_mode"] = "approved_only"
        state.allowlist["919222222222"] = AllowlistEntry(
            id="alw_ok",
            channel_user_id="919222222222",
            is_tester=False,
            updated_by="ops",
        )
        unlisted_resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.unl1",
                        "from": "919333333333",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "unlisted"},
                    }
                ]
            ),
        )
        listed_resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.alw1",
                        "from": "919222222222",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "allowed user message here"},
                    }
                ]
            ),
        )

        # C4.1-10: global_pause_enabled=True
        state.config["access_mode"] = "everyone"
        state.config["global_pause_enabled"] = True
        state.config["notice_cooldown_sec"] = 300
        state.config["active_session_window_minutes"] = 15

        # (a) inactive user twice within 300s
        pause_1 = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.p1",
                        "from": "919444444444",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "first paused"},
                    }
                ]
            ),
        )
        clock.current = BASE_NOW + timedelta(seconds=60)
        pause_2 = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.p2",
                        "from": "919444444444",
                        "timestamp": str(ts + 60),
                        "type": "text",
                        "text": {"body": "second paused"},
                    }
                ]
            ),
        )

        # (b) active user (last_activity_at 10m ago)
        clock.current = BASE_NOW
        _seed_open_session(state, "919555555555", minutes_ago=10, msg_id="wamid.act0")
        active_resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.act1",
                        "from": "919555555555",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "active session continues normally"},
                    }
                ]
            ),
        )

        # (c) tester with stale/null last_activity_at
        state.allowlist["919666666666"] = AllowlistEntry(
            id="alw_tester",
            channel_user_id="919666666666",
            is_tester=True,
            updated_by="ops",
        )
        state.sessions[("whatsapp", "919666666666")] = ChannelSessionState(
            channel="whatsapp",
            channel_user_id="919666666666",
            last_inbound_at=BASE_NOW - timedelta(hours=5),
            last_activity_at=None,
            updated_at=BASE_NOW - timedelta(hours=5),
        )
        tester_resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "wamid.tst1",
                        "from": "919666666666",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "tester bypasses global pause"},
                    }
                ]
            ),
        )

    assert_golden(
        "c4_1_07_10_webhook_inbound_gating",
        {
            "responses": {
                "dup_1": [dup_1.status_code, dup_1.json()],
                "dup_2": [dup_2.status_code, dup_2.json()],
                "blocked": [blocked_resp.status_code, blocked_resp.json()],
                "unlisted": [unlisted_resp.status_code, unlisted_resp.json()],
                "listed": [listed_resp.status_code, listed_resp.json()],
                "pause_1": [pause_1.status_code, pause_1.json()],
                "pause_2": [pause_2.status_code, pause_2.json()],
                "active": [active_resp.status_code, active_resp.json()],
                "tester": [tester_resp.status_code, tester_resp.json()],
            },
            "dedup_keys": sorted(state.dedup),
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "items": [serialize_item(it) for it in state.items],
            "sessions": {
                f"{k[0]}:{k[1]}": serialize_session(v)
                for k, v in sorted(state.sessions.items())
            },
            "sent_texts": wa.sent_texts,
            "metrics": app.state.container.metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_11_webhook_modalities_limits_keywords() -> None:
    """C4.1-11: sticker/reaction, unsupported media, text limits, keywords, notices."""
    ts = int(BASE_NOW.timestamp())
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, wa, _ = _wire_app(state=state, clock=clock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        msgs = [
            {
                "id": "w.stk",
                "from": "919100000001",
                "timestamp": str(ts),
                "type": "sticker",
            },
            {
                "id": "w.rxn",
                "from": "919100000001",
                "timestamp": str(ts),
                "type": "reaction",
            },
            {
                "id": "w.img",
                "from": "919100000002",
                "timestamp": str(ts),
                "type": "image",
            },
            {
                "id": "w.doc",
                "from": "919100000002",
                "timestamp": str(ts),
                "type": "document",
            },
            {
                "id": "w.vid",
                "from": "919100000002",
                "timestamp": str(ts),
                "type": "video",
            },
            {
                "id": "w.loc",
                "from": "919100000002",
                "timestamp": str(ts),
                "type": "location",
            },
            {
                "id": "w.3001a",
                "from": "919100000003",
                "timestamp": str(ts),
                "type": "text",
                "text": {"body": "a" * 3001},
            },
            {
                "id": "w.3001b",
                "from": "919100000003",
                "timestamp": str(ts + 10),
                "type": "text",
                "text": {"body": "b" * 3001},
            },
            {
                "id": "w.3000",
                "from": "919100000004",
                "timestamp": str(ts),
                "type": "text",
                "text": {"body": "c" * 3000},
            },
            {
                "id": "w.stop",
                "from": "919100000005",
                "timestamp": str(ts),
                "type": "text",
                "text": {"body": "STOP"},
            },
            {
                "id": "w.human",
                "from": "919100000006",
                "timestamp": str(ts),
                "type": "text",
                "text": {"body": "human"},
            },
        ]
        r = await _post_signed_webhook(client, wa_webhook_payload(messages=msgs))

    # Exercise notice send failure and raised exception paths via public execute()
    class _FailNoticeAdapter(FakeWhatsAppAdapter):
        def __init__(self, *, mode: str) -> None:
            super().__init__()
            self._mode = mode

        async def send_text(
            self, channel_user_id: str, text: str
        ) -> ProviderSendResult:
            _ = (channel_user_id, text)
            if self._mode == "raise":
                raise RuntimeError("notice_down")
            return ProviderSendResult(status="Failed", failure_reason="http_500")

    notice_results: list[dict[str, Any]] = []
    for idx, mode in enumerate(("failed", "raise"), start=1):
        s2 = GoldenGatewayState()
        reg = ChannelAdapterRegistry([_FailNoticeAdapter(mode=mode)])

        def _make_uow(
            st: GoldenGatewayState = s2,
        ) -> GoldenGatewayUnitOfWork:
            return GoldenGatewayUnitOfWork(st)

        uc = IngestWebhookUseCase(
            _make_uow,
            reg,
            clock=GoldenClock(),
        )
        out = await uc.execute(
            "whatsapp",
            wa_webhook_payload(
                messages=[
                    {
                        "id": f"w.ntc.{idx}",
                        "from": "919100000099",
                        "timestamp": str(ts),
                        "type": "image",
                    }
                ]
            ),
            trace_id=f"trc_ntc_{idx}",
        )
        notice_results.append({"mode": mode, "result": out, "buffers": len(s2.buffers)})

    assert_golden(
        "c4_1_11_webhook_modalities_limits_keywords",
        {
            "response": [r.status_code, r.json()],
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "items": [
                {
                    **serialize_item(it),
                    "text": (
                        f"<LEN:{len(it.text)}>"
                        if it.text and len(it.text) > 100
                        else it.text
                    ),
                }
                for it in state.items
            ],
            "sent_texts": wa.sent_texts,
            "notice_error_paths": notice_results,
            "metrics": app.state.container.metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_12_webhook_burst_enqueue_and_interactive() -> None:
    """C4.1-12: burst quiet waits, caps, burst_enabled=False, interactive, parsing."""
    ts = int(BASE_NOW.timestamp())
    state = GoldenGatewayState()
    clock = GoldenClock()
    media_client = ScriptedMediaStorageClient()
    voice_client = ScriptedVoiceSpeechClient({})
    app, _, _ = _wire_app(
        state=state,
        clock=clock,
        media_client=media_client,
        voice_client=voice_client,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) normal text (>3 words)
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.norm",
                        "from": "919200000001",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "one two three four words"},
                    }
                ]
            ),
        )
        # (b) short text (1..3 words)
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.short",
                        "from": "919200000002",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "hi there"},
                    }
                ]
            ),
        )
        # (c) mixed text + voice + 2nd voice
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.mix.1",
                        "from": "919200000003",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "listen to these notes please"},
                    },
                    {
                        "id": "b.mix.2",
                        "from": "919200000003",
                        "timestamp": str(ts + 1),
                        "type": "audio",
                        "audio": {"id": "wa_aud_1"},
                    },
                    {
                        "id": "b.mix.3",
                        "from": "919200000003",
                        "timestamp": str(ts + 2),
                        "type": "voice",
                        "voice": {"id": "wa_aud_2"},
                    },
                ]
            ),
        )
        # (d) sole button_reply
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.btn",
                        "from": "919200000004",
                        "timestamp": str(ts),
                        "type": "interactive",
                        "interactive": {
                            "type": "button_reply",
                            "button_reply": {"id": "btn_1", "title": "Yes"},
                        },
                    }
                ]
            ),
        )
        # (e) list_reply & nfm_reply variants appended to open burst
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.int.0",
                        "from": "919200000005",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "starting open burst right now"},
                    },
                    {
                        "id": "b.int.1",
                        "from": "919200000005",
                        "timestamp": str(ts + 1),
                        "type": "interactive",
                        "interactive": {
                            "type": "list_reply",
                            "list_reply": {
                                "id": "row_1",
                                "title": "Career",
                                "description": "Job and growth",
                            },
                        },
                    },
                    {
                        "id": "b.int.2",
                        "from": "919200000005",
                        "timestamp": str(ts + 2),
                        "type": "interactive",
                        "interactive": {
                            "type": "nfm_reply",
                            "nfm_reply": {
                                "name": "birth_form",
                                "body": "Sent details",
                                "response_json": json.dumps(
                                    {"city": "Jaipur", "flow_token": "tok_1"}
                                ),
                            },
                        },
                    },
                    {
                        "id": "b.int.3",
                        "from": "919200000005",
                        "timestamp": str(ts + 3),
                        "type": "interactive",
                        "interactive": {
                            "type": "nfm_reply",
                            "nfm_reply": {
                                "name": "",
                                "body": "",
                                "response_json": {"city": "Pune"},
                            },
                        },
                    },
                    {
                        "id": "b.int.4",
                        "from": "919200000005",
                        "timestamp": str(ts + 4),
                        "type": "interactive",
                        "interactive": {
                            "type": "nfm_reply",
                            "nfm_reply": {
                                "name": "fallback_name",
                                "body": "",
                                "response_json": "not-json",
                            },
                        },
                    },
                ]
            ),
        )
        # (f) 5th item cap (above already hit 5!) and 60s max cap
        clock.current = BASE_NOW
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.cap.1",
                        "from": "919200000006",
                        "timestamp": str(ts),
                        "type": "text",
                        "text": {"body": "first message starts clock"},
                    }
                ]
            ),
        )
        clock.current = BASE_NOW + timedelta(seconds=58)
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.cap.2",
                        "from": "919200000006",
                        "timestamp": str(ts + 58),
                        "type": "text",
                        "text": {"body": "second message near cap"},
                    }
                ]
            ),
        )
        # (g) burst_enabled=False + malformed shapes exercising webhook.py branches
        clock.current = BASE_NOW
        state.config["burst_enabled"] = False
        await _post_signed_webhook(
            client,
            wa_webhook_payload(
                messages=[
                    {
                        "id": "b.off",
                        "from": "919200000007",
                        "timestamp": "not-an-int",
                        "type": "text",
                        "text": {"body": "no burst wait"},
                    },
                    {"id": "b.nofrom", "type": "text", "text": {"body": "skip"}},
                    {
                        "id": "b.nodigit",
                        "from": "abc",
                        "type": "text",
                        "text": {"body": "skip"},
                    },
                    {"id": "b.noaudio", "from": "919200000008", "type": "audio"},
                    {"id": "b.unk", "from": "919200000008", "type": "contacts"},
                    {
                        "id": "b.badint1",
                        "from": "919200000008",
                        "type": "interactive",
                        "interactive": "bad",
                    },
                    {
                        "id": "b.badint2",
                        "from": "919200000008",
                        "type": "interactive",
                        "interactive": {"type": "button_reply", "button_reply": "bad"},
                    },
                    {
                        "id": "b.badint3",
                        "from": "919200000008",
                        "type": "interactive",
                        "interactive": {"type": "list_reply", "list_reply": "bad"},
                    },
                    {
                        "id": "b.badint4",
                        "from": "919200000008",
                        "type": "interactive",
                        "interactive": {"type": "nfm_reply", "nfm_reply": "bad"},
                    },
                    {
                        "id": "b.badint5",
                        "from": "919200000008",
                        "type": "interactive",
                        "interactive": {"type": "other"},
                    },
                    {
                        "id": "b.nfm.list",
                        "from": "919200000009",
                        "timestamp": str(ts),
                        "type": "interactive",
                        "interactive": {
                            "type": "nfm_reply",
                            "nfm_reply": {
                                "name": "",
                                "body": "",
                                "response_json": "[1, 2]",
                            },
                        },
                    },
                    {
                        "id": "b.nfm.empty",
                        "from": "919200000010",
                        "timestamp": str(ts),
                        "type": "interactive",
                        "interactive": {
                            "type": "nfm_reply",
                            "nfm_reply": {"name": "", "body": "", "response_json": ""},
                        },
                    },
                    "not-a-dict-msg",
                ],
                statuses=["not-a-dict-status"],
            ),
        )
        # Non-list entry / changes / value shapes
        await _post_signed_webhook(client, {"entry": "bad"})
        await _post_signed_webhook(client, {"entry": ["bad", {"changes": "bad"}]})
        await _post_signed_webhook(
            client, {"entry": [{"changes": ["bad", {"value": "bad"}]}]}
        )

    assert_golden(
        "c4_1_12_webhook_burst_enqueue",
        {
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "items": [serialize_item(it) for it in state.items],
            "sync_media_calls": media_client.calls,
            "sync_stt_calls": voice_client.calls,
            "metrics": app.state.container.metrics.snapshot(),
        },
    )


def _add_voice_burst(
    state: GoldenGatewayState,
    *,
    burst_id: str,
    item_id: str,
    channel: str = "whatsapp",
    user_id: str,
    provider_msg_id: str,
    provider_media_id: str | None,
    create_buffer: bool = True,
) -> None:
    if create_buffer:
        state.buffers.append(
            BurstBuffer(
                burst_id=burst_id,
                turn_id=f"trn_{burst_id}",
                channel=channel,
                channel_user_id=user_id,
                status="collecting",
                item_count=1,
                voice_count=1,
                first_item_at=BASE_NOW,
                last_item_at=BASE_NOW,
                run_at=BASE_NOW + timedelta(seconds=18),
                trace_id=f"trc_{burst_id}",
                created_at=BASE_NOW,
                updated_at=BASE_NOW,
            )
        )
    state.items.append(
        BurstItem(
            id=item_id,
            burst_id=burst_id,
            item_index=0,
            provider_message_id=provider_msg_id,
            original_modality="voice",
            provider_media_id=provider_media_id,
            media_fetch_status="pending",
            arrived_at=BASE_NOW,
        )
    )


@pytest.mark.asyncio
async def test_c4_1_13_14_voice_media_relay() -> None:
    """C4.1-13, C4.1-14: FetchVoiceMediaUseCase happy path & all failure modes."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    alerts = RecordingAlertSink()

    class _ScriptedResolveWa(FakeWhatsAppAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.resolve_calls: list[str] = []

        async def resolve_media_download(
            self, provider_media_id: str
        ) -> MediaResolveResult:
            self.resolve_calls.append(provider_media_id)
            if provider_media_id == "res_retryable":
                return MediaResolveResult(
                    ok=False, retryable=True, error_code="http_503", source=None
                )
            if provider_media_id == "res_nonretry":
                return MediaResolveResult(
                    ok=False, retryable=False, error_code="http_404", source=None
                )
            return await super().resolve_media_download(provider_media_id)

    wa = _ScriptedResolveWa()
    registry = ChannelAdapterRegistry([wa])
    media_client = ScriptedMediaStorageClient(
        store_results=[
            MediaStoreResult(status="Success", media_id="med_ok_1"),
            MediaStoreResult(
                status="Storage Unavailable",
                error_code="Storage Unavailable",
                error_message="disk_full",
            ),
            RuntimeError("storage_boom"),
            MediaStoreResult(
                status="Storage Unavailable",
                error_code="Storage Unavailable",
                error_message="disk_full_repeat",
            ),
        ]
    )

    _add_voice_burst(
        state,
        burst_id="brs_ok",
        item_id="bit_ok",
        user_id="919300000001",
        provider_msg_id="wamid.v.ok",
        provider_media_id="wa_med_1",
    )
    _add_voice_burst(
        state,
        burst_id="brs_nomed",
        item_id="bit_nomed",
        user_id="919300000002",
        provider_msg_id="wamid.v.nomed",
        provider_media_id=None,
    )
    _add_voice_burst(
        state,
        burst_id="brs_unkch",
        item_id="bit_unkch",
        channel="telegram",
        user_id="tg_1",
        provider_msg_id="tg.v.1",
        provider_media_id="tg_med_1",
    )
    _add_voice_burst(
        state,
        burst_id="brs_r1",
        item_id="bit_r1",
        user_id="919300000003",
        provider_msg_id="wamid.v.r1",
        provider_media_id="res_retryable",
    )
    _add_voice_burst(
        state,
        burst_id="brs_r2",
        item_id="bit_r2",
        user_id="919300000004",
        provider_msg_id="wamid.v.r2",
        provider_media_id="res_nonretry",
    )
    _add_voice_burst(
        state,
        burst_id="brs_stfail",
        item_id="bit_stfail",
        user_id="919300000005",
        provider_msg_id="wamid.v.stfail",
        provider_media_id="wa_med_fail",
    )
    _add_voice_burst(
        state,
        burst_id="brs_stexc",
        item_id="bit_stexc",
        user_id="919300000006",
        provider_msg_id="wamid.v.stexc",
        provider_media_id="wa_med_exc",
    )
    _add_voice_burst(
        state,
        burst_id="brs_repeat",
        item_id="bit_repeat",
        user_id="919300000005",
        provider_msg_id="wamid.v.repeat",
        provider_media_id="wa_med_repeat",
    )
    _add_voice_burst(
        state,
        burst_id="brs_missing",
        item_id="bit_missing",
        user_id="919300000007",
        provider_msg_id="wamid.v.missing",
        provider_media_id="wa_med_missing",
        create_buffer=False,
    )

    uc = FetchVoiceMediaUseCase(
        lambda: GoldenGatewayUnitOfWork(state),
        registry,
        media_client,
        alerts,
        clock=clock,
    )
    count_1 = await worker_tasks.run_fetch_pending_voice(uc)
    count_2 = await worker_tasks.run_fetch_pending_voice(uc)

    assert_golden(
        "c4_1_13_14_voice_media_relay",
        {
            "claimed_count": count_1 + count_2,
            "claimed_batches": [count_1, count_2],
            "resolve_calls": wa.resolve_calls,
            "media_calls": media_client.calls,
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "items": [serialize_item(it) for it in state.items],
            "sent_texts": wa.sent_texts,
            "alerts": [serialize_alert(a) for a in alerts.alerts],
        },
    )


@pytest.mark.asyncio
async def test_c4_1_15_16_burst_flush_happy_paths() -> None:
    """C4.1-15, C4.1-16: text-only flush & mixed parallel multi-voice STT flush."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    alerts = RecordingAlertSink()
    metrics = GatewayMetrics()
    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    voice = ScriptedVoiceSpeechClient(
        {
            "med_a1": SttResult(
                status="Success",
                transcript="mera career kaisa rahega",
                detected_language="hi",
                audio_duration_sec=4.2,
            ),
            "med_a2": SttResult(
                status="Success",
                transcript="shaadi kab hogi",
                detected_language="hi",
                audio_duration_sec=3.1,
            ),
        }
    )

    # C4.1-15: text-only due burst
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_txt",
            turn_id="trn_txt",
            channel="whatsapp",
            channel_user_id="919400000001",
            status="collecting",
            item_count=1,
            voice_count=0,
            first_item_at=BASE_NOW - timedelta(seconds=10),
            last_item_at=BASE_NOW - timedelta(seconds=10),
            run_at=BASE_NOW,
            trace_id="trc_txt",
            created_at=BASE_NOW - timedelta(seconds=10),
            updated_at=BASE_NOW - timedelta(seconds=10),
        )
    )
    state.items.append(
        BurstItem(
            id="bit_txt_0",
            burst_id="brs_txt",
            item_index=0,
            provider_message_id="w.t.0",
            original_modality="text",
            text="Namaste pandit ji",
            media_fetch_status="stored",
            arrived_at=BASE_NOW - timedelta(seconds=10),
        )
    )

    # C4.1-16: mixed text + 2 voice + interactive
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_mix",
            turn_id="trn_mix",
            channel="whatsapp",
            channel_user_id="919400000002",
            status="collecting",
            item_count=4,
            voice_count=2,
            first_item_at=BASE_NOW - timedelta(seconds=40),
            last_item_at=BASE_NOW - timedelta(seconds=34),
            run_at=BASE_NOW,
            trace_id="trc_mix",
            created_at=BASE_NOW - timedelta(seconds=40),
            updated_at=BASE_NOW - timedelta(seconds=34),
        )
    )
    state.items.extend(
        [
            BurstItem(
                id="bit_m_0",
                burst_id="brs_mix",
                item_index=0,
                provider_message_id="w.m.0",
                original_modality="text",
                text="Intro line",
                media_fetch_status="stored",
                arrived_at=BASE_NOW - timedelta(seconds=40),
            ),
            BurstItem(
                id="bit_m_1",
                burst_id="brs_mix",
                item_index=1,
                provider_message_id="w.m.1",
                original_modality="voice",
                audio_media_id="med_a1",
                media_fetch_status="stored",
                arrived_at=BASE_NOW - timedelta(seconds=38),
            ),
            BurstItem(
                id="bit_m_2",
                burst_id="brs_mix",
                item_index=2,
                provider_message_id="w.m.2",
                original_modality="voice",
                audio_media_id="med_a2",
                media_fetch_status="stored",
                arrived_at=BASE_NOW - timedelta(seconds=36),
            ),
            BurstItem(
                id="bit_m_3",
                burst_id="brs_mix",
                item_index=3,
                provider_message_id="w.m.3",
                original_modality="interactive",
                text="Career",
                interactive_reply_json={
                    "reply_type": "button_reply",
                    "id": "btn_career",
                    "title": "Career",
                },
                media_fetch_status="stored",
                arrived_at=BASE_NOW - timedelta(seconds=34),
            ),
        ]
    )

    uc = FlushBurstUseCase(
        lambda: GoldenGatewayUnitOfWork(state),
        registry,
        voice,
        alerts,
        clock=clock,
        metrics=metrics,
    )
    flushed = await worker_tasks.run_flush_due_bursts(uc)

    assert_golden(
        "c4_1_15_16_burst_flush_happy",
        {
            "flushed": flushed,
            "voice_calls": sorted(voice.calls, key=lambda c: c["part_index"]),
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "items": [serialize_item(it) for it in state.items],
            "outbox": [serialize_outbox(e) for e in state.outbox],
            "alerts": [serialize_alert(a) for a in alerts.alerts],
            "metrics": metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_17_19_burst_flush_failures_and_stuck_sweep() -> None:
    """C4.1-17..C4.1-19: failed media, STT failure variants, unknown ch, stuck sweep."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    alerts = RecordingAlertSink()
    metrics = GatewayMetrics()
    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    voice = ScriptedVoiceSpeechClient(
        {
            "med_clarify": SttResult(
                status="Needs Clarification",
                error_code="Needs Clarification",
                error_message="too_noisy",
            ),
            "med_fail": SttResult(
                status="Provider Failed / Retry Exhausted",
                error_code="Provider Failed / Retry Exhausted",
                error_message="provider_500",
            ),
            "med_budget": SttResult(
                status="Budget Exceeded",
                error_code="Budget Exceeded",
                error_message="cap_hit",
            ),
            "med_disabled": SttResult(
                status="Service Disabled",
                error_code="Service Disabled",
                error_message="off",
            ),
            "med_exc": RuntimeError("stt_socket_drop"),
        }
    )

    def _add_due_burst(
        bid: str,
        user: str,
        *,
        channel: str = "whatsapp",
        items: list[BurstItem],
    ) -> None:
        state.buffers.append(
            BurstBuffer(
                burst_id=bid,
                turn_id=f"trn_{bid}",
                channel=channel,
                channel_user_id=user,
                status="collecting",
                item_count=len(items),
                voice_count=sum(1 for i in items if i.original_modality == "voice"),
                first_item_at=BASE_NOW - timedelta(seconds=20),
                last_item_at=BASE_NOW - timedelta(seconds=20),
                run_at=BASE_NOW,
                trace_id=f"trc_{bid}",
                created_at=BASE_NOW - timedelta(seconds=20),
                updated_at=BASE_NOW - timedelta(seconds=20),
            )
        )
        state.items.extend(items)

    # C4.1-17: failed media fetch + text item (no partial burst)
    _add_due_burst(
        "brs_mfail",
        "919500000001",
        items=[
            BurstItem(
                id="bit_mf0",
                burst_id="brs_mfail",
                item_index=0,
                provider_message_id="w.mf0",
                original_modality="text",
                text="context",
                media_fetch_status="stored",
                arrived_at=BASE_NOW,
            ),
            BurstItem(
                id="bit_mf1",
                burst_id="brs_mfail",
                item_index=1,
                provider_message_id="w.mf1",
                original_modality="voice",
                media_fetch_status="failed",
                arrived_at=BASE_NOW,
            ),
        ],
    )
    # Repeat failed media fetch on same user to cover cooldown suppression
    _add_due_burst(
        "brs_mfail2",
        "919500000001",
        items=[
            BurstItem(
                id="bit_mf2",
                burst_id="brs_mfail2",
                item_index=0,
                provider_message_id="w.mf2",
                original_modality="voice",
                media_fetch_status="failed",
                arrived_at=BASE_NOW,
            )
        ],
    )
    # C4.1-18 variants
    for bid, uid, mid, ch in [
        ("brs_clarify", "919500000002", "med_clarify", "whatsapp"),
        ("brs_pfail", "919500000003", "med_fail", "whatsapp"),
        ("brs_budget", "919500000004", "med_budget", "whatsapp"),
        ("brs_disabled", "919500000005", "med_disabled", "whatsapp"),
        ("brs_exc", "919500000006", "med_exc", "whatsapp"),
        ("brs_nomed", "919500000007", None, "whatsapp"),
        ("brs_unkch", "unk_1", "med_fail", "telegram"),
    ]:
        _add_due_burst(
            bid,
            uid,
            channel=ch,
            items=[
                BurstItem(
                    id=f"bit_{bid}",
                    burst_id=bid,
                    item_index=0,
                    provider_message_id=f"w.{bid}",
                    original_modality="voice",
                    audio_media_id=mid,
                    media_fetch_status="stored",
                    arrived_at=BASE_NOW,
                )
            ],
        )

    uc = FlushBurstUseCase(
        lambda: GoldenGatewayUnitOfWork(state),
        registry,
        voice,
        alerts,
        clock=clock,
        metrics=metrics,
    )
    flushed = await uc.execute_once(batch_size=20)

    # C4.1-19: stuck transcribing bursts (>360s vs <360s)
    state.buffers.extend(
        [
            BurstBuffer(
                burst_id="brs_stuck_old",
                turn_id="trn_stuck_old",
                channel="whatsapp",
                channel_user_id="919500000010",
                status="transcribing",
                item_count=1,
                voice_count=1,
                first_item_at=BASE_NOW - timedelta(seconds=400),
                last_item_at=BASE_NOW - timedelta(seconds=400),
                run_at=BASE_NOW - timedelta(seconds=380),
                stt_started_at=BASE_NOW - timedelta(seconds=361),
                trace_id="trc_stuck_old",
                created_at=BASE_NOW - timedelta(seconds=400),
                updated_at=BASE_NOW - timedelta(seconds=361),
            ),
            BurstBuffer(
                burst_id="brs_stuck_new",
                turn_id="trn_stuck_new",
                channel="whatsapp",
                channel_user_id="919500000011",
                status="transcribing",
                item_count=1,
                voice_count=1,
                first_item_at=BASE_NOW - timedelta(seconds=100),
                last_item_at=BASE_NOW - timedelta(seconds=100),
                run_at=BASE_NOW - timedelta(seconds=80),
                stt_started_at=BASE_NOW - timedelta(seconds=100),
                trace_id="trc_stuck_new",
                created_at=BASE_NOW - timedelta(seconds=100),
                updated_at=BASE_NOW - timedelta(seconds=100),
            ),
            BurstBuffer(
                burst_id="brs_stuck_cool",
                turn_id="trn_stuck_cool",
                channel="whatsapp",
                channel_user_id="919500000010",
                status="transcribing",
                item_count=1,
                voice_count=1,
                first_item_at=BASE_NOW - timedelta(seconds=400),
                last_item_at=BASE_NOW - timedelta(seconds=400),
                run_at=BASE_NOW - timedelta(seconds=380),
                stt_started_at=BASE_NOW - timedelta(seconds=361),
                trace_id="trc_stuck_cool",
                created_at=BASE_NOW - timedelta(seconds=400),
                updated_at=BASE_NOW - timedelta(seconds=361),
            ),
        ]
    )
    swept = await worker_tasks.run_sweep_stuck_voice(uc)

    assert_golden(
        "c4_1_17_19_burst_flush_failures",
        {
            "flushed": flushed,
            "swept": swept,
            "buffers": [serialize_buffer(b) for b in state.buffers],
            "outbox": [serialize_outbox(e) for e in state.outbox],
            "sent_texts": wa.sent_texts,
            "alerts": [serialize_alert(a) for a in alerts.alerts],
            "metrics": metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_20_21_delivery_status_webhooks() -> None:
    """C4.1-20, C4.1-21: monotonic delivery status receipts & ignored transitions."""
    ts = int(BASE_NOW.timestamp())
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, _, _ = _wire_app(state=state, clock=clock)

    def _seed_msg(key: str, mid: str, pmid: str, status: str) -> None:
        state.outbound[key] = OutboundMessage(
            message_id=mid,
            idempotency_key=key,
            turn_id=f"trn_{mid}",
            channel="whatsapp",
            channel_user_id="919600000001",
            message_type="text",
            status=status,
            provider_message_id=pmid,
            trace_id=f"trc_{mid}",
            created_at=BASE_NOW - timedelta(minutes=5),
            updated_at=BASE_NOW - timedelta(minutes=5),
        )

    _seed_msg("k1", "msg_adv", "wamid.adv", "Accepted")
    _seed_msg("k2", "msg_fail_err", "wamid.fail1", "Accepted")
    _seed_msg("k3", "msg_fail_del", "wamid.fail2", "Delivered")
    _seed_msg("k4", "msg_dup", "wamid.dup", "Delivered")
    _seed_msg("k5", "msg_read", "wamid.read", "Read")
    _seed_msg("k6", "msg_bad", "wamid.bad", "InvalidLegacy")
    _seed_msg("k7", "msg_unc", "wamid.unc", "Uncertain")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await _post_signed_webhook(
            client,
            wa_webhook_payload(
                statuses=[
                    {
                        "id": "wamid.adv",
                        "status": "delivered",
                        "timestamp": str(ts + 1),
                    },
                    {"id": "wamid.adv", "status": "read", "timestamp": str(ts + 2)},
                    {
                        "id": "wamid.fail1",
                        "status": "failed",
                        "timestamp": str(ts + 3),
                        "errors": [{"code": 131047, "title": "Re-engagement"}],
                    },
                    {"id": "wamid.fail2", "status": "failed", "timestamp": str(ts + 4)},
                    {
                        "id": "wamid.dup",
                        "status": "delivered",
                        "timestamp": str(ts + 5),
                    },
                    {"id": "wamid.dup", "status": "sent", "timestamp": str(ts + 6)},
                    {
                        "id": "wamid.read",
                        "status": "delivered",
                        "timestamp": str(ts + 7),
                    },
                    {"id": "wamid.read", "status": "failed", "timestamp": str(ts + 8)},
                    {
                        "id": "wamid.unknown",
                        "status": "delivered",
                        "timestamp": str(ts + 9),
                    },
                    {
                        "id": "wamid.bad",
                        "status": "delivered",
                        "timestamp": str(ts + 10),
                    },
                    {
                        "id": "wamid.unc",
                        "status": "delivered",
                        "timestamp": str(ts + 11),
                    },
                    {"id": "wamid.adv", "status": "bogus", "timestamp": str(ts + 12)},
                    {
                        "id": "wamid.fail1",
                        "status": "failed",
                        "timestamp": "not-an-int",
                    },
                ]
            ),
        )

    assert_golden(
        "c4_1_20_21_delivery_status_webhooks",
        {
            "response": [resp.status_code, resp.json()],
            "outbound": {
                k: {
                    "message_id": r.message_id,
                    "status": r.status,
                    "failure_reason": r.failure_reason,
                }
                for k, r in sorted(state.outbound.items())
            },
            "outbox": [serialize_outbox(e) for e in state.outbox],
        },
    )


@pytest.mark.asyncio
async def test_c4_1_22_23_outbox_dispatch() -> None:
    """C4.1-22, C4.1-23: outbox 200, retries, permanent 4xx, max_attempts, execute()."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    alerts = RecordingAlertSink()

    def _ev(eid: str, path: str, etype: str, attempts: int = 0) -> OutboxEvent:
        return OutboxEvent(
            event_id=eid,
            event_type=etype,
            target_path=path,
            payload_json={"event_id": eid, "event_type": etype},
            trace_id=f"trc_{eid}",
            turn_id=f"trn_{eid}",
            status="pending",
            attempts=attempts,
            run_at=BASE_NOW,
            created_at=BASE_NOW,
        )

    state.outbox.extend(
        [
            _ev("evt_200", "/v1/turns", "user.turn.received"),
            _ev("evt_500", "/v1/callbacks/delivery-status", "message.delivery.updated"),
            _ev("evt_429", "/v1/turns", "user.turn.received"),
            _ev("evt_exc", "/v1/turns", "user.turn.received"),
            _ev("evt_400", "/v1/turns", "user.turn.received"),
            _ev("evt_404", "/v1/callbacks/delivery-status", "message.delivery.updated"),
            _ev("evt_max", "/v1/turns", "user.turn.received", attempts=9),
        ]
    )

    brain = ScriptedBrainClient(
        [
            BrainDeliveryResult(status_code=200, ok=True),
            BrainDeliveryResult(
                status_code=500,
                ok=False,
                permanent_error=False,
                error_message="http_500",
            ),
            BrainDeliveryResult(
                status_code=429,
                ok=False,
                permanent_error=False,
                error_message="http_429",
            ),
            BrainDeliveryResult(
                status_code=0,
                ok=False,
                permanent_error=False,
                error_message="transport_error:ConnectError",
            ),
            BrainDeliveryResult(
                status_code=400,
                ok=False,
                permanent_error=True,
                error_message="http_400",
            ),
            BrainDeliveryResult(
                status_code=404,
                ok=False,
                permanent_error=True,
                error_message="http_404",
            ),
            BrainDeliveryResult(
                status_code=500,
                ok=False,
                permanent_error=False,
                error_message="http_500",
            ),
        ]
    )
    uc = DispatchOutboxUseCase(
        lambda: GoldenGatewayUnitOfWork(state),
        brain,
        alerts,
        clock=clock,
    )
    first = await worker_tasks.run_dispatch_outbox(uc)

    # C4.1-23: execute() alias parity
    state_alias = GoldenGatewayState()
    state_alias.outbox.append(_ev("evt_alias", "/v1/turns", "user.turn.received"))
    brain_alias = ScriptedBrainClient([BrainDeliveryResult(status_code=200, ok=True)])
    uc_alias = DispatchOutboxUseCase(
        lambda: GoldenGatewayUnitOfWork(state_alias),
        brain_alias,
        RecordingAlertSink(),
        clock=clock,
    )
    alias_count = await uc_alias.execute()

    assert_golden(
        "c4_1_22_23_outbox_dispatch",
        {
            "first_count": first,
            "brain_calls": brain.calls,
            "outbox": [serialize_outbox(e) for e in state.outbox],
            "alerts": [serialize_alert(a) for a in alerts.alerts],
            "alias_count": alias_count,
            "alias_calls": brain_alias.calls,
            "alias_outbox": [serialize_outbox(e) for e in state_alias.outbox],
        },
    )


@pytest.mark.asyncio
async def test_c4_1_24_outbound_send_happy_paths() -> None:
    """C4.1-24: text(4096), voice, image(1024), buttons, list, cta_url, flow_form."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    _seed_open_session(state, "919700000001")
    media = ScriptedMediaStorageClient()
    app, wa, alerts = _wire_app(state=state, clock=clock, media_client=media)

    requests = [
        (
            "k_text",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "text",
                "text": "x" * 4096,
            },
        ),
        (
            "k_voice",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "voice",
                "media_id": "med_v1",
                "fallback_text": "fallback",
            },
        ),
        (
            "k_image",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "image",
                "media_id": "med_i1",
                "caption": "c" * 1024,
            },
        ),
        (
            "k_buttons",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "header_text": "Header",
                    "body_text": "Pick",
                    "footer_text": "Footer",
                    "buttons": [
                        {"id": "b1", "title": "One"},
                        {"id": "b2", "title": "Two"},
                        {"id": "b3", "title": "Three"},
                    ],
                },
            },
        ),
        (
            "k_list",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "list",
                    "body_text": "Choose topic",
                    "list_button_text": "Open",
                    "list_items": [
                        {
                            "id": f"r{i}",
                            "title": f"Row {i}",
                            "description": "Desc" if i == 0 else None,
                        }
                        for i in range(10)
                    ],
                },
            },
        ),
        (
            "k_cta",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "cta_url",
                    "body_text": "Pay securely",
                    "cta_display_text": "Open link",
                    "cta_url": "https://example.com/pay",
                },
            },
        ),
        (
            "k_flow",
            {
                "channel": "whatsapp",
                "channel_user_id": "919700000001",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "flow_form",
                    "body_text": "Share birth details",
                    "flow_id": "flow_123",
                    "flow_cta": "Start",
                    "flow_token": "ftok_1",
                    "flow_screen": "BIRTH",
                    "flow_data": {"city": "Jaipur"},
                },
            },
        ),
    ]

    responses: dict[str, Any] = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for idem, payload in requests:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": idem},
                json=payload,
            )
            responses[idem] = {"status": r.status_code, "body": r.json()}

    assert_golden(
        "c4_1_24_outbound_send_happy",
        {
            "responses": responses,
            "media_calls": media.calls,
            "sent_texts_lengths": [(u, len(t)) for u, t in wa.sent_texts],
            "sent_voices": [(u, len(b), m) for u, b, m in wa.sent_voices],
            "sent_images": [
                (u, len(b), m, len(c) if c else 0) for u, b, m, c in wa.sent_images
            ],
            "sent_interactive_subtypes": [
                (u, p.subtype) for u, p in wa.sent_interactives
            ],
            "outbound_statuses": {
                k: r.status for k, r in sorted(state.outbound.items())
            },
            "session": serialize_session(state.sessions[("whatsapp", "919700000001")]),
            "alerts": [serialize_alert(a) for a in alerts.alerts],
            "metrics": app.state.container.metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_25_outbound_validation_limits() -> None:
    """C4.1-25: 404 unknown channel, 400 WhatsApp limits, 422 malformed DTO."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    app, wa, _ = _wire_app(state=state, clock=clock)

    cases: list[tuple[str, dict[str, Any]]] = [
        (
            "unknown_channel",
            {
                "channel": "unknown",
                "channel_user_id": "u1",
                "message_type": "text",
                "text": "hi",
            },
        ),
        (
            "empty_text",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "text",
                "text": "   ",
            },
        ),
        (
            "text_4097",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "text",
                "text": "x" * 4097,
            },
        ),
        (
            "voice_no_media",
            {"channel": "whatsapp", "channel_user_id": "9198", "message_type": "voice"},
        ),
        (
            "voice_fallback_4097",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "voice",
                "media_id": "m1",
                "fallback_text": "x" * 4097,
            },
        ),
        (
            "image_no_media",
            {"channel": "whatsapp", "channel_user_id": "9198", "message_type": "image"},
        ),
        (
            "image_caption_1025",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "image",
                "media_id": "m1",
                "caption": "c" * 1025,
            },
        ),
        (
            "interactive_missing",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
            },
        ),
        (
            "interactive_empty_body",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "   ",
                    "buttons": [{"id": "b1", "title": "Yes"}],
                },
            },
        ),
        (
            "buttons_4",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "Pick",
                    "buttons": [{"id": f"b{i}", "title": f"T{i}"} for i in range(4)],
                },
            },
        ),
        (
            "button_bad_id",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "Pick",
                    "buttons": [{"id": "   ", "title": "Ok"}],
                },
            },
        ),
        (
            "button_long_title",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "buttons",
                    "body_text": "Pick",
                    "buttons": [{"id": "b1", "title": "x" * 21}],
                },
            },
        ),
        (
            "list_bad_button_text",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "list",
                    "body_text": "Pick",
                    "list_button_text": "x" * 21,
                    "list_items": [{"id": "r1", "title": "Row"}],
                },
            },
        ),
        (
            "list_11_items",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "list",
                    "body_text": "Pick",
                    "list_button_text": "Open",
                    "list_items": [
                        {"id": f"r{i}", "title": f"R{i}"} for i in range(11)
                    ],
                },
            },
        ),
        (
            "list_bad_item_id",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "list",
                    "body_text": "Pick",
                    "list_button_text": "Open",
                    "list_items": [{"id": " ", "title": "R1"}],
                },
            },
        ),
        (
            "list_long_item_title",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "list",
                    "body_text": "Pick",
                    "list_button_text": "Open",
                    "list_items": [{"id": "r1", "title": "t" * 25}],
                },
            },
        ),
        (
            "cta_long_display",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "cta_url",
                    "body_text": "Go",
                    "cta_display_text": "d" * 21,
                    "cta_url": "https://example.com",
                },
            },
        ),
        (
            "cta_non_https",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "cta_url",
                    "body_text": "Go",
                    "cta_display_text": "Pay",
                    "cta_url": "http://example.com",
                },
            },
        ),
        (
            "flow_empty_id",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "flow_form",
                    "body_text": "Form",
                    "flow_id": " ",
                    "flow_cta": "Open",
                },
            },
        ),
        (
            "flow_empty_cta",
            {
                "channel": "whatsapp",
                "channel_user_id": "9198",
                "message_type": "interactive",
                "interactive": {
                    "subtype": "flow_form",
                    "body_text": "Form",
                    "flow_id": "f1",
                    "flow_cta": " ",
                },
            },
        ),
        (
            "malformed_dto_422",
            {"channel": "whatsapp", "channel_user_id": "9198", "message_type": "fax"},
        ),
    ]

    results: dict[str, Any] = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for name, body in cases:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": f"val_{name}"},
                json=body,
            )
            results[name] = {"status": r.status_code, "body": r.json()}

    assert_golden(
        "c4_1_25_outbound_validation_limits",
        {"results": results, "provider_send_count": wa.send_counter},
    )


@pytest.mark.asyncio
async def test_c4_1_26_outbound_gating_and_idempotency() -> None:
    """C4.1-26: replay (w/ & w/o response_json), 409 Pending, blocked, closed."""
    state = GoldenGatewayState(config={"global_pause_enabled": True})
    clock = GoldenClock()
    app, wa, _ = _wire_app(state=state, clock=clock)

    state.outbound["idem_settled_json"] = OutboundMessage(
        message_id="msg_prev_1",
        idempotency_key="idem_settled_json",
        turn_id="trn_prev_1",
        channel="whatsapp",
        channel_user_id="919800000001",
        message_type="text",
        status="Accepted",
        provider_message_id="wamid.prev.1",
        trace_id="trc_prev_1",
        response_json={
            "schema_version": "1.0",
            "status": "Accepted",
            "data": {
                "message_id": "msg_prev_1",
                "provider_message_id": "wamid.prev.1",
                "used_text_fallback": False,
            },
            "error": None,
            "trace_id": "trc_prev_1",
        },
    )
    state.outbound["idem_settled_nojson"] = OutboundMessage(
        message_id="msg_prev_2",
        idempotency_key="idem_settled_nojson",
        turn_id="trn_prev_2",
        channel="whatsapp",
        channel_user_id="919800000001",
        message_type="text",
        status="Failed",
        failure_reason="http_400",
        trace_id="trc_prev_2",
        response_json=None,
    )
    state.outbound["idem_pending"] = OutboundMessage(
        message_id="msg_pend",
        idempotency_key="idem_pending",
        turn_id="trn_pend",
        channel="whatsapp",
        channel_user_id="919800000001",
        message_type="text",
        status="Pending",
        trace_id="trc_pend",
    )
    state.blocklist["919800000002"] = BlocklistEntry(
        id="blk_out", channel_user_id="919800000002", reason="spam", created_by="ops"
    )
    _seed_open_session(state, "919800000003", minutes_ago=25 * 60)
    _seed_open_session(state, "919800000004", minutes_ago=10)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        replay_json = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_settled_json"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000001",
                "message_type": "text",
                "text": "x",
            },
        )
        replay_nojson = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_settled_nojson"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000001",
                "message_type": "text",
                "text": "x",
            },
        )
        pending = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_pending"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000001",
                "message_type": "text",
                "text": "x",
            },
        )
        blocked = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_blocked"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "+91 98000-00002",
                "message_type": "text",
                "text": "x",
            },
        )
        closed_exp = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_closed_exp"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000003",
                "message_type": "text",
                "text": "x",
            },
        )
        closed_abs = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_closed_abs"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000099",
                "message_type": "text",
                "text": "x",
            },
        )
        paused_ok = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_paused_ok"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000004",
                "message_type": "text",
                "text": "hi",
            },
        )

    assert_golden(
        "c4_1_26_outbound_gating_and_idempotency",
        {
            "replay_json": [replay_json.status_code, replay_json.json()],
            "replay_nojson": [replay_nojson.status_code, replay_nojson.json()],
            "pending": [pending.status_code, pending.json()],
            "blocked": [blocked.status_code, blocked.json()],
            "closed_exp": [closed_exp.status_code, closed_exp.json()],
            "closed_abs": [closed_abs.status_code, closed_abs.json()],
            "paused_ok": [paused_ok.status_code, paused_ok.json()],
            "sent_texts": wa.sent_texts,
            "metrics": app.state.container.metrics.snapshot(),
        },
    )


@pytest.mark.asyncio
async def test_c4_1_27_28_outbound_media_failures_and_uncertain() -> None:
    """C4.1-27, C4.1-28: temp-link, download retry, fallback, Uncertain, alert error."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    _seed_open_session(state, "919900000001")
    before_session = serialize_session(state.sessions[("whatsapp", "919900000001")])

    # C4.1-27(a),(b): scripted temp-link statuses & network error via real client
    alerts = RecordingAlertSink()
    media = ScriptedMediaStorageClient(
        temp_results=[
            MediaTempLinkResult(
                status="Service Disabled", error_code="Service Disabled"
            ),
            MediaTempLinkResult(
                status="Storage Unavailable", error_code="Storage Unavailable"
            ),
            MediaTempLinkResult(status="Not Found", error_code="Not Found"),
            MediaTempLinkResult(
                status="Expired / Deleted", error_code="Expired / Deleted"
            ),
            MediaTempLinkResult(
                status="Success", download_url="http://ms/dl/1", file_type="audio/ogg"
            ),
            MediaTempLinkResult(
                status="Success", download_url="http://ms/dl/2", file_type="audio/ogg"
            ),
        ],
        download_results=[
            MediaDownloadResult(
                ok=False, error_code="Storage Unavailable", error_message="http_503"
            ),
            MediaDownloadResult(
                ok=False, error_code="Storage Unavailable", error_message="http_503"
            ),
        ],
    )
    app, wa, _ = _wire_app(
        state=state, clock=clock, media_client=media, alert_sink=alerts
    )

    outcomes: dict[str, Any] = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for idem, payload in [
            (
                "m_dis",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "voice",
                    "media_id": "m1",
                    "fallback_text": "fb_dis",
                },
            ),
            (
                "m_unavail",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "image",
                    "media_id": "m2",
                },
            ),
            (
                "m_notfound",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "voice",
                    "media_id": "m3",
                },
            ),
            (
                "m_expired",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "voice",
                    "media_id": "m4",
                    "fallback_text": "fb_exp",
                },
            ),
            (
                "m_dl_fb",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "voice",
                    "media_id": "m5",
                    "fallback_text": "fb_dl",
                },
            ),
            (
                "m_dl_nofb",
                {
                    "channel": "whatsapp",
                    "channel_user_id": "919900000001",
                    "message_type": "image",
                    "media_id": "m6",
                },
            ),
        ]:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": idem},
                json=payload,
            )
            outcomes[idem] = [r.status_code, r.json()]

    # C4.1-27(c)/(d): real HttpMediaStorageClient download retry #2 ok vs failing both
    dl_attempts: list[int] = [0, 0]

    def _retry_transport(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/temp-link"):
            mid = request.url.path.split("/")[-2]
            if mid == "neterr":
                raise httpx.ConnectError("temp_link_down")
            return httpx.Response(
                200,
                json={
                    "status": "Success",
                    "data": {
                        "download_url": f"http://ms/dl/{mid}",
                        "file_type": "audio/ogg",
                    },
                },
            )
        if request.url.path.endswith("/dl/retry_ok"):
            dl_attempts[0] += 1
            if dl_attempts[0] == 1:
                return httpx.Response(503)
            return httpx.Response(
                200,
                content=b"ogg-bytes",
                headers={"Content-Type": "audio/ogg; codecs=opus"},
            )
        dl_attempts[1] += 1
        return httpx.Response(502)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_retry_transport)
    ) as mc_http:
        real_media = HttpMediaStorageClient(
            base_url="http://ms",
            internal_api_key="internal-secret",
            http_client=mc_http,
        )
        s2 = GoldenGatewayState()
        _seed_open_session(s2, "919900000002")
        a2 = RecordingAlertSink()
        app2, _, _ = _wire_app(
            state=s2, clock=clock, media_client=real_media, alert_sink=a2
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://test"
        ) as c2:
            r_net = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "ms_net"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919900000002",
                    "message_type": "voice",
                    "media_id": "neterr",
                },
            )
            r_ok = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "ms_rok"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919900000002",
                    "message_type": "voice",
                    "media_id": "retry_ok",
                },
            )
            r_fail = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "ms_rfail"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919900000002",
                    "message_type": "voice",
                    "media_id": "retry_fail",
                },
            )

    # C4.1-28: provider Failed (voice fallback/none, text) & Uncertain + alert error
    class _FailAndUncertainWa(FakeWhatsAppAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.voice_attempts = 0
            self.text_attempts = 0

        async def send_voice(
            self, channel_user_id: str, audio_bytes: bytes, mime_type: str
        ) -> ProviderSendResult:
            self.voice_attempts += 1
            return ProviderSendResult(status="Failed", failure_reason="http_400")

        async def send_text(
            self, channel_user_id: str, text: str
        ) -> ProviderSendResult:
            self.text_attempts += 1
            if text == "raise_timeout":
                raise TimeoutError("socket_timeout")
            if text == "plain_fail":
                return ProviderSendResult(status="Failed", failure_reason="http_400")
            return await super().send_text(channel_user_id, text)

    s3 = GoldenGatewayState()
    _seed_open_session(s3, "919900000003", minutes_ago=10)
    wa3 = _FailAndUncertainWa()
    a3 = RecordingAlertSink()
    app3, _, _ = _wire_app(state=s3, clock=clock, wa=wa3, alert_sink=a3)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app3), base_url="http://test"
    ) as c3:
        p_vfb = await c3.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "p_vfb"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919900000003",
                "message_type": "voice",
                "media_id": "mv1",
                "fallback_text": "fb_prov",
            },
        )
        p_vnofb = await c3.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "p_vnofb"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919900000003",
                "message_type": "voice",
                "media_id": "mv2",
            },
        )
        p_tfail = await c3.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "p_tfail"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919900000003",
                "message_type": "text",
                "text": "plain_fail",
            },
        )
        session_before_unc = serialize_session(
            s3.sessions[("whatsapp", "919900000003")]
        )
        p_unc = await c3.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "p_unc"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919900000003",
                "message_type": "text",
                "text": "raise_timeout",
            },
        )

    # Alert sink raising exception must be swallowed cleanly
    s4 = GoldenGatewayState()
    _seed_open_session(s4, "919900000004")
    app4, _, _ = _wire_app(
        state=s4,
        clock=clock,
        wa=_FailAndUncertainWa(),
        alert_sink=RecordingAlertSink(error=RuntimeError("alert_sink_down")),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app4), base_url="http://test"
    ) as c4:
        p_alert_err = await c4.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "p_alert_err"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919900000004",
                "message_type": "text",
                "text": "raise_timeout",
            },
        )

    assert_golden(
        "c4_1_27_28_outbound_media_failures",
        {
            "temp_and_dl_outcomes": outcomes,
            "temp_and_dl_alerts": [serialize_alert(a) for a in alerts.alerts],
            "temp_and_dl_sent_texts": wa.sent_texts,
            "temp_and_dl_metrics": app.state.container.metrics.snapshot(),
            "before_session": before_session,
            "real_media_retry": {
                "dl_attempts": dl_attempts,
                "neterr": [r_net.status_code, r_net.json()],
                "retry_ok": [r_ok.status_code, r_ok.json()],
                "retry_fail": [r_fail.status_code, r_fail.json()],
                "alerts": [serialize_alert(a) for a in a2.alerts],
            },
            "provider_fail_and_uncertain": {
                "voice_attempts": wa3.voice_attempts,
                "text_attempts": wa3.text_attempts,
                "vfb": [p_vfb.status_code, p_vfb.json()],
                "vnofb": [p_vnofb.status_code, p_vnofb.json()],
                "tfail": [p_tfail.status_code, p_tfail.json()],
                "uncertain": [p_unc.status_code, p_unc.json()],
                "session_before_unc": session_before_unc,
                "session_after_unc": serialize_session(
                    s3.sessions[("whatsapp", "919900000003")]
                ),
                "alerts": [serialize_alert(a) for a in a3.alerts],
                "metrics": app3.state.container.metrics.snapshot(),
                "alert_err_swallowed": [p_alert_err.status_code, p_alert_err.json()],
            },
        },
    )


@pytest.mark.asyncio
async def test_c4_1_29_31_health_reachability_typing() -> None:
    """C4.1-29..C4.1-31: healthz/readyz, reachability priority, typing."""
    state = GoldenGatewayState(config={"access_mode": "approved_only"})
    clock = GoldenClock()
    sms = NoChallengeMockAdapter()
    sms_fail = NoChallengeMockAdapter(typing_error=RuntimeError("typing_boom"))
    app, wa, _ = _wire_app(state=state, clock=clock, extra_adapters=[sms])

    state.blocklist["919000000001"] = BlocklistEntry(
        id="b1", channel_user_id="919000000001", reason="r", created_by="ops"
    )
    state.allowlist["919000000001"] = AllowlistEntry(
        id="a1", channel_user_id="919000000001", is_tester=True, updated_by="ops"
    )
    _seed_open_session(state, "919000000001", minutes_ago=1)
    state.allowlist["919000000003"] = AllowlistEntry(
        id="a3", channel_user_id="919000000003", is_tester=False, updated_by="ops"
    )
    _seed_open_session(state, "919000000003", minutes_ago=25 * 60, msg_id=None)
    state.allowlist["919000000004"] = AllowlistEntry(
        id="a4", channel_user_id="919000000004", is_tester=False, updated_by="ops"
    )
    _seed_open_session(state, "919000000004", minutes_ago=30, msg_id="wamid.tp.1")
    state.allowlist["alice"] = AllowlistEntry(
        id="a5", channel_user_id="alice", is_tester=False, updated_by="ops"
    )

    ready_mode: list[Any] = [True]

    orig_container = app.state.container

    class _ReadyProxy:
        async def check_ready(self) -> bool:
            val = ready_mode[0]
            if isinstance(val, Exception):
                raise val
            return bool(val)

        def __getattr__(self, name: str) -> Any:
            return getattr(orig_container, name)

    app.state.container = _ReadyProxy()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        hz = await client.get("/healthz")
        rz_ok = await client.get("/readyz")
        ready_mode[0] = False
        rz_false = await client.get("/readyz")
        ready_mode[0] = RuntimeError("db_down")
        rz_exc = await client.get("/readyz")

        reach_blocked = await client.get(
            "/v1/users/whatsapp/+91%2090000-00001/reachability",
            headers=INTERNAL_HEADERS,
        )
        reach_disallowed = await client.get(
            "/v1/users/whatsapp/919000000002/reachability",
            headers=INTERNAL_HEADERS,
        )
        reach_closed = await client.get(
            "/v1/users/whatsapp/919000000003/reachability",
            headers=INTERNAL_HEADERS,
        )
        reach_open = await client.get(
            "/v1/users/whatsapp/919000000004/reachability",
            headers=INTERNAL_HEADERS,
        )
        reach_sms = await client.get(
            "/v1/users/sms/Alice/reachability",
            headers=INTERNAL_HEADERS,
        )
        reach_unk = await client.get(
            "/v1/users/unknown/u1/reachability",
            headers=INTERNAL_HEADERS,
        )

        typ_ok = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "whatsapp", "channel_user_id": "919000000004"},
        )
        typ_nomsg = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "whatsapp", "channel_user_id": "919000000003"},
        )
        typ_unk = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "unknown", "channel_user_id": "u1"},
        )

    app_fail, _, _ = _wire_app(state=state, clock=clock, extra_adapters=[sms_fail])
    _seed_open_session(state, "bob", channel="sms", msg_id="sms.in.9")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_fail), base_url="http://test"
    ) as c_fail:
        typ_exc = await c_fail.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "sms", "channel_user_id": "bob"},
        )

    assert_golden(
        "c4_1_29_31_health_reachability_typing",
        {
            "healthz": [hz.status_code, hz.json()],
            "readyz_ok": [rz_ok.status_code, rz_ok.json()],
            "readyz_false": [rz_false.status_code, rz_false.json()],
            "readyz_exc": [rz_exc.status_code, rz_exc.json()],
            "reachability": {
                "blocked": [reach_blocked.status_code, reach_blocked.json()],
                "disallowed": [reach_disallowed.status_code, reach_disallowed.json()],
                "closed": [reach_closed.status_code, reach_closed.json()],
                "open": [reach_open.status_code, reach_open.json()],
                "sms_no_window": [reach_sms.status_code, reach_sms.json()],
                "unknown": [reach_unk.status_code, reach_unk.json()],
            },
            "typing": {
                "ok": [typ_ok.status_code, typ_ok.json()],
                "no_msg": [typ_nomsg.status_code, typ_nomsg.json()],
                "exc": [typ_exc.status_code, typ_exc.json()],
                "unknown": [typ_unk.status_code, typ_unk.json()],
                "wa_typing_calls": wa.typing_calls,
            },
        },
    )


@pytest.mark.asyncio
async def test_c4_1_32_admin_endpoints_and_auth() -> None:
    """C4.1-32: config GET/PATCH, blocklist/allowlist add/remove, metrics, 401/403."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    state.outbox.extend(
        [
            OutboxEvent(
                event_id="e1",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={},
                trace_id="t1",
                status="pending",
                run_at=BASE_NOW,
                created_at=BASE_NOW,
            ),
            OutboxEvent(
                event_id="e2",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={},
                trace_id="t2",
                status="dead_letter",
                run_at=BASE_NOW,
                created_at=BASE_NOW,
            ),
        ]
    )
    app, _, _ = _wire_app(state=state, clock=clock)
    app.state.container.metrics.inc("inbound_received", 3)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        get_cfg = await client.get("/v1/admin/config", headers=ADMIN_HEADERS)
        patch_ok = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={
                "access_mode": "approved_only",
                "global_pause_enabled": True,
                "stuck_voice_timeout_sec": 240,
                "burst_max_items": 7,
                "notice_global_pause": "  Paused now.  ",
            },
        )
        bad_patches: dict[str, Any] = {}
        for name, body in [
            ("empty", {}),
            ("unknown_key", {"nope": 1}),
            ("bad_access_mode", {"access_mode": "vip"}),
            ("bad_stuck_low", {"stuck_voice_timeout_sec": 180}),
            ("bad_stuck_bool", {"stuck_voice_timeout_sec": True}),
            ("bad_bool", {"burst_enabled": "yes"}),
            ("bad_int_min", {"burst_max_items": 0}),
            ("bad_int_bool", {"burst_max_items": False}),
            ("bad_str_empty", {"notice_global_pause": "   "}),
        ]:
            r = await client.patch("/v1/admin/config", headers=ADMIN_HEADERS, json=body)
            bad_patches[name] = [r.status_code, r.json()]

        blk_add_def = await client.post(
            "/v1/admin/blocklist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43210",
                "reason": "spam",
            },
        )
        blk_rem_exp = await client.post(
            "/v1/admin/blocklist",
            headers=ADMIN_HEADERS,
            json={
                "action": "remove",
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
            },
        )
        blk_unk = await client.post(
            "/v1/admin/blocklist",
            headers=ADMIN_HEADERS,
            json={"action": "add", "channel": "unknown", "channel_user_id": "u1"},
        )
        alw_add_def = await client.post(
            "/v1/admin/allowlist",
            headers=ADMIN_HEADERS,
            json={
                "action": "add",
                "channel_user_id": "+91 98765-43211",
                "is_tester": True,
                "note": "qa",
            },
        )
        alw_rem_exp = await client.post(
            "/v1/admin/allowlist",
            headers=ADMIN_HEADERS,
            json={
                "action": "remove",
                "channel": "whatsapp",
                "channel_user_id": "919876543211",
            },
        )
        alw_unk = await client.post(
            "/v1/admin/allowlist",
            headers=ADMIN_HEADERS,
            json={"action": "add", "channel": "unknown", "channel_user_id": "u1"},
        )
        metrics_ok = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)
        auth_401 = await client.get("/v1/admin/config", headers={"X-Operator-Id": "op"})
        auth_403 = await client.get(
            "/v1/admin/config", headers={"X-Admin-Api-Key": "admin-secret"}
        )

    assert_golden(
        "c4_1_32_admin_endpoints",
        {
            "get_cfg": [get_cfg.status_code, get_cfg.json()],
            "patch_ok": [patch_ok.status_code, patch_ok.json()],
            "bad_patches": bad_patches,
            "blk_add_def": [blk_add_def.status_code, blk_add_def.json()],
            "blk_rem_exp": [blk_rem_exp.status_code, blk_rem_exp.json()],
            "blk_unk": [blk_unk.status_code, blk_unk.json()],
            "alw_add_def": [alw_add_def.status_code, alw_add_def.json()],
            "alw_rem_exp": [alw_rem_exp.status_code, alw_rem_exp.json()],
            "alw_unk": [alw_unk.status_code, alw_unk.json()],
            "metrics_ok": [metrics_ok.status_code, metrics_ok.json()],
            "auth_401": [auth_401.status_code, auth_401.json()],
            "auth_403": [auth_403.status_code, auth_403.json()],
        },
    )


@pytest.mark.asyncio
async def test_c4_1_34_whatsapp_adapter_mock_transport() -> None:
    """C4.1-34: WhatsAppAdapter public methods over httpx.MockTransport."""
    recorded: list[dict[str, Any]] = []
    mode_queue: dict[str, list[Any]] = {
        "resolve": [
            httpx.Response(
                200, json={"url": "https://cdn.wa/audio/1", "mime_type": "audio/ogg"}
            ),
            httpx.Response(404),
            httpx.Response(429),
            httpx.Response(500),
            httpx.ReadTimeout("timeout"),
            httpx.InvalidURL("bad url"),
            httpx.Response(200, content=b"{bad"),
            httpx.Response(200, json={}),
        ],
        "upload": [
            httpx.Response(200, json={"id": "wa_up_1"}),
            httpx.Response(200, json={"id": "wa_up_2"}),
            httpx.Response(200, json={"id": "wa_up_3"}),
            httpx.Response(400),
            httpx.Response(500),
            httpx.Response(200, content=b"{bad"),
            httpx.ConnectError("upload_down"),
        ],
        "messages": [
            httpx.Response(200, json={"messages": [{"id": "wamid.t1"}]}),
            httpx.Response(200, content=b"{bad"),
            httpx.Response(200, json={"messages": [{}]}),
            httpx.Response(400),
            httpx.ReadTimeout("send_timeout"),
            httpx.Response(200, json={"messages": [{"id": "wamid.v1"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.i1"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.i2"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.ib"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.il"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.ic"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.if"}]}),
            httpx.Response(200, json={"messages": [{"id": "wamid.if2"}]}),
            httpx.Response(200, json={}),
            httpx.Response(500),
            httpx.ConnectError("typing_down"),
        ],
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        is_upload = request.url.path.endswith("/media")
        is_msg = request.url.path.endswith("/messages")
        key = "upload" if is_upload else ("messages" if is_msg else "resolve")
        req_info: dict[str, Any] = {
            "method": request.method,
            "url": str(request.url),
            "auth": request.headers.get("Authorization"),
        }
        if is_msg:
            req_info["json"] = json.loads(request.content.decode("utf-8"))
        elif is_upload:
            req_info["content_type_prefix"] = request.headers.get(
                "Content-Type", ""
            ).split(";")[0]
        recorded.append(req_info)
        nxt = mode_queue[key].pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        assert isinstance(nxt, httpx.Response)
        return nxt

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_handler)
    ) as http_client:
        adapter = WhatsAppAdapter(
            verify_token="vt",
            app_secret="sec",
            phone_number_id="12345",
            access_token="tok_secret",
            api_base_url="https://graph.test",
            api_version="v21.0",
            http_client=http_client,
        )
        resolves = [await adapter.resolve_media_download(f"m_{i}") for i in range(8)]
        send_text_results = [
            await adapter.send_text("9198", "hi"),
            await adapter.send_text("9198", "bad_2xx"),
            await adapter.send_text("9198", "no_id_2xx"),
            await adapter.send_text("9198", "http_400"),
            await adapter.send_text("9198", "timeout"),
        ]
        voice_ok = await adapter.send_voice("9198", b"audio", "audio/ogg")
        img_ok = await adapter.send_image("9198", b"img", "image/png", "cap")
        img_nocap = await adapter.send_image("9198", b"img", "image/jpeg", None)
        upload_fails = [
            await adapter.send_voice("9198", b"a", "audio/ogg"),
            await adapter.send_voice("9198", b"a", "audio/ogg"),
            await adapter.send_voice("9198", b"a", "audio/ogg"),
            await adapter.send_voice("9198", b"a", "audio/ogg"),
        ]
        interactives = [
            await adapter.send_interactive(
                "9198",
                InteractiveButtonsPayload(
                    subtype="buttons",
                    body_text="B",
                    buttons=[InteractiveButtonItem(id="b1", title="Yes")],
                ),
            ),
            await adapter.send_interactive(
                "9198",
                InteractiveListPayload(
                    subtype="list",
                    body_text="L",
                    list_button_text="Open",
                    list_items=[
                        InteractiveListItem(id="r1", title="Row", description="D")
                    ],
                ),
            ),
            await adapter.send_interactive(
                "9198",
                InteractiveCtaUrlPayload(
                    subtype="cta_url",
                    body_text="C",
                    cta_display_text="Go",
                    cta_url="https://example.com",
                ),
            ),
            await adapter.send_interactive(
                "9198",
                InteractiveFlowFormPayload(
                    subtype="flow_form",
                    body_text="F",
                    flow_id="f1",
                    flow_cta="Start",
                    flow_token="ft",
                    flow_screen="S1",
                    flow_data={"k": "v"},
                ),
            ),
            await adapter.send_interactive(
                "9198",
                InteractiveFlowFormPayload(
                    subtype="flow_form",
                    body_text="Fmin",
                    flow_id="f2",
                    flow_cta="Go",
                ),
            ),
        ]
        await adapter.mark_read_and_typing("9198", "wamid.1")
        await adapter.mark_read_and_typing("9198", "wamid.2")
        await adapter.mark_read_and_typing("9198", "wamid.3")

    def _ser_resolve(res: MediaResolveResult) -> dict[str, Any]:
        return {
            "ok": res.ok,
            "retryable": res.retryable,
            "error_code": res.error_code,
            "source": (
                {
                    "url": res.source.source_url,
                    "auth": res.source.auth_header,
                    "mime": res.source.mime_type,
                }
                if res.source
                else None
            ),
        }

    def _ser_send(res: ProviderSendResult) -> dict[str, Any]:
        return {
            "status": res.status,
            "provider_message_id": res.provider_message_id,
            "failure_reason": res.failure_reason,
        }

    assert_golden(
        "c4_1_34_whatsapp_adapter",
        {
            "requests": recorded,
            "resolves": [_ser_resolve(r) for r in resolves],
            "send_texts": [_ser_send(r) for r in send_text_results],
            "voice_ok": _ser_send(voice_ok),
            "img_ok": _ser_send(img_ok),
            "img_nocap": _ser_send(img_nocap),
            "upload_fails": [_ser_send(r) for r in upload_fails],
            "interactives": [_ser_send(r) for r in interactives],
        },
    )


@pytest.mark.asyncio
async def test_c4_1_36_http_clients_and_edge_branches() -> None:
    """C4.1-36: internal HTTP clients via MockTransport + misc public edge branches."""
    q: list[Any] = [
        # brain_client: 200 (no turn_id), 429, 400, ConnectError
        httpx.Response(200),
        httpx.Response(429),
        httpx.Response(400),
        httpx.ConnectError("brain_down"),
        # voice_speech_client: 200 (with language_hint), invalid JSON, ConnectError
        httpx.Response(
            200,
            json={
                "status": "Success",
                "data": {
                    "transcript": "hi",
                    "detected_language": "en",
                    "audio_duration_sec": 1.5,
                },
            },
        ),
        httpx.Response(502, content=b"not-json"),
        httpx.ConnectError("stt_down"),
        # media_storage_client: store ok/err, temp ok/err, dl 200/404/timeout x2
        httpx.Response(200, json={"status": "Success", "data": {"media_id": "med_1"}}),
        httpx.ConnectError("ms_store_down"),
        httpx.Response(
            200,
            json={
                "status": "Success",
                "data": {"download_url": "http://ms/d", "file_type": "audio/ogg"},
            },
        ),
        httpx.Response(
            404,
            json={
                "status": "Not Found",
                "error": {"code": "NOT_FOUND", "message": "gone"},
            },
        ),
        httpx.Response(200, content=b"abc", headers={"Content-Type": "audio/ogg"}),
        httpx.Response(404),
        httpx.ReadTimeout("t1"),
        httpx.ReadTimeout("t2"),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        _ = request
        nxt = q.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        assert isinstance(nxt, httpx.Response)
        return nxt

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as hc:
        brain = HttpConversationBrainClient(
            base_url="http://brain", internal_api_key="ik", http_client=hc
        )
        voice = HttpVoiceSpeechClient(
            base_url="http://voice", internal_api_key="ik", http_client=hc
        )
        media = HttpMediaStorageClient(
            base_url="http://ms", internal_api_key="ik", http_client=hc
        )
        b_res = [
            await brain.deliver_signal(
                target_path="v1/turns",
                payload_json={"a": 1},
                event_id="e1",
                trace_id="t1",
            ),
            await brain.deliver_signal(
                target_path="/v1/turns",
                payload_json={"a": 2},
                event_id="e2",
                trace_id="t2",
                turn_id="tr2",
            ),
            await brain.deliver_signal(
                target_path="/v1/turns",
                payload_json={"a": 3},
                event_id="e3",
                trace_id="t3",
            ),
            await brain.deliver_signal(
                target_path="/v1/turns",
                payload_json={"a": 4},
                event_id="e4",
                trace_id="t4",
            ),
        ]
        v_res = [
            await voice.transcribe(
                audio_media_id="m1",
                turn_id="t1",
                part_index=0,
                trace_id="tr1",
                language_hint="hi",
            ),
            await voice.transcribe(
                audio_media_id="m2", turn_id="t2", part_index=0, trace_id="tr2"
            ),
            await voice.transcribe(
                audio_media_id="m3", turn_id="t3", part_index=0, trace_id="tr3"
            ),
        ]
        m_store_ok = await media.store_media_from_url(
            category="user_voice_notes",
            source_url="https://cdn/1",
            source_auth_header="Bearer x",
            file_type="audio/ogg",
            idempotency_key="ik1",
            trace_id="tr1",
        )
        m_store_err = await media.store_media_from_url(
            category="user_voice_notes",
            source_url="https://cdn/2",
            source_auth_header=None,
            file_type="audio/ogg",
            idempotency_key="ik2",
            trace_id="tr2",
        )
        m_temp_ok = await media.get_temp_link(media_id="med_1", trace_id="tr1")
        m_temp_err = await media.get_temp_link(media_id="med_404", trace_id="tr2")
        m_dl_ok = await media.download_temp_bytes(
            download_url="http://ms/d", trace_id="tr1"
        )
        m_dl_404 = await media.download_temp_bytes(
            download_url="http://ms/d404", trace_id="tr2"
        )
        m_dl_timeout = await media.download_temp_bytes(
            download_url="http://ms/dt", trace_id="tr3"
        )

    # Edge branches: invalid adapter mode, unknown metric key, empty registry
    empty_reg_channels = ChannelAdapterRegistry().list_channels()
    metrics = GatewayMetrics()
    metrics.inc("does_not_exist", 5)
    bad_mode_err = ""
    try:
        build_whatsapp_adapter(WhatsAppSettings(mode="bogus"))
    except ValueError as exc:
        bad_mode_err = str(exc)

    assert_golden(
        "c4_1_36_http_clients_and_edges",
        {
            "brain": [
                {
                    "status_code": r.status_code,
                    "ok": r.ok,
                    "permanent_error": r.permanent_error,
                    "error_message": r.error_message,
                }
                for r in b_res
            ],
            "voice": [
                {
                    "status": r.status,
                    "transcript": r.transcript,
                    "detected_language": r.detected_language,
                    "audio_duration_sec": r.audio_duration_sec,
                    "error_code": r.error_code,
                    "error_message": r.error_message,
                }
                for r in v_res
            ],
            "media": {
                "store_ok": [m_store_ok.status, m_store_ok.media_id],
                "store_err": [m_store_err.status, m_store_err.error_message],
                "temp_ok": [
                    m_temp_ok.status,
                    m_temp_ok.download_url,
                    m_temp_ok.file_type,
                ],
                "temp_err": [
                    m_temp_err.status,
                    m_temp_err.error_code,
                    m_temp_err.error_message,
                ],
                "dl_ok": [m_dl_ok.ok, m_dl_ok.data, m_dl_ok.content_type],
                "dl_404": [m_dl_404.ok, m_dl_404.error_code, m_dl_404.error_message],
                "dl_timeout": [
                    m_dl_timeout.ok,
                    m_dl_timeout.error_code,
                    m_dl_timeout.error_message,
                ],
            },
            "empty_reg_channels": empty_reg_channels,
            "unknown_metric_snapshot": metrics.snapshot(),
            "bad_mode_err": bad_mode_err,
        },
    )


@pytest.mark.asyncio
async def test_c4_1_37_stays_same_openapi_pii_bootstrap() -> None:
    """C4.1-37: OpenAPI schema, PII absent from structlog, bootstrap fail-fast."""
    state = GoldenGatewayState()
    clock = GoldenClock()
    _seed_open_session(state, "919876543210")
    app, _, _ = _wire_app(state=state, clock=clock)
    openapi = app.openapi()
    openapi_summary = {
        "title": openapi["info"]["title"],
        "paths": {
            path: {
                method: sorted(op.get("responses", {}).keys())
                for method, op in sorted(ops.items())
            }
            for path, ops in sorted(openapi["paths"].items())
        },
    }

    secret_text = "SENSITIVE_BIRTH_NOTE_XYZ_12345"
    secret_token = "EAAG_SECRET_ACCESS_TOKEN_999"
    with structlog.testing.capture_logs() as captured:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            await _post_signed_webhook(
                client,
                wa_webhook_payload(
                    messages=[
                        {
                            "id": "wamid.pii.1",
                            "from": "919876543210",
                            "timestamp": str(int(BASE_NOW.timestamp())),
                            "type": "text",
                            "text": {"body": secret_text},
                        }
                    ]
                ),
            )
            await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "pii_out_1"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "text",
                    "text": f"{secret_text} {secret_token}",
                },
            )

    raw_logs = json.dumps(captured, default=str)
    pii_absent = (
        secret_text not in raw_logs
        and secret_token not in raw_logs
        and "919876543210" not in raw_logs
    )

    unknown_default_err = ""
    try:
        build_container(build_test_settings(default_channel="nonexistent"))
    except ValueError as exc:
        unknown_default_err = str(exc)

    real_empty_err = ""
    try:
        build_whatsapp_adapter(
            WhatsAppSettings(
                mode="real",
                verify_token="",
                app_secret="",
                phone_number_id="",
                access_token="",
            )
        )
    except ValueError as exc:
        real_empty_err = str(exc)

    assert_golden(
        "c4_1_37_stays_same",
        {
            "openapi": openapi_summary,
            "pii_absent_from_logs": pii_absent,
            "log_events": [entry.get("event") for entry in captured],
            "unknown_default_err": unknown_default_err,
            "real_empty_err": real_empty_err,
        },
    )
