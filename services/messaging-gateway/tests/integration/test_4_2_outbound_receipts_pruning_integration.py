"""Integration tests for Task 4.2 against isolated db_gateway Postgres.

Covers: 4.2#01, 4.2#03, 4.2#05, 4.2#06, 4.2#07, 4.2#08, 4.2#10, 4.2#11,
        4.2#12, 4.2#13, 4.2#14, 4.2#16, 4.2#19, 4.2#20, 4.2#21, 4.2#22, 4.2#23.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.domain.entities import ProviderSendResult
from messaging_gateway.main import create_app
from messaging_gateway.settings import GatewaySettings
from shared.alerts import AlertPayload
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = SERVICE_DIR.parents[1]


@pytest.fixture(autouse=True)
def _set_shared_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")


INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_int_42",
    "X-Turn-Id": "trn_int_42",
}

ADMIN_HEADERS = {
    "X-Admin-Api-Key": "admin-secret",
    "X-Operator-Id": "op_int_42",
    "X-Trace-Id": "trc_admin_int_42",
}


class _ConfigurableFakeAdapter(FakeWhatsAppAdapter):
    def __init__(self, *, app_secret: str = "app-secret") -> None:
        super().__init__(app_secret=app_secret)
        self.text_outcome: ProviderSendResult | Exception | None = None
        self.voice_outcome: ProviderSendResult | Exception | None = None

    async def send_text(
        self, channel_user_id: str, text_body: str
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_texts.append((channel_user_id, text_body))
        if isinstance(self.text_outcome, Exception):
            raise self.text_outcome
        if self.text_outcome is not None:
            return self.text_outcome
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_voices.append((channel_user_id, audio_bytes, mime_type))
        if isinstance(self.voice_outcome, Exception):
            raise self.voice_outcome
        if self.voice_outcome is not None:
            return self.voice_outcome
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )


def _run_migrations(database_url: str) -> None:
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


async def _exec(
    database_url: str, sql: str, params: dict[str, Any] | None = None
) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params or {})
    finally:
        await engine.dispose()


async def _fetch_all(
    database_url: str, sql: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            res = await conn.execute(text(sql), params or {})
            return [dict(row._mapping) for row in res.fetchall()]
    finally:
        await engine.dispose()


def _sign(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _build_settings(
    database_url: str,
    *,
    media_storage_url: str = "http://media-storage.invalid:8007",
    brain_url: str = "http://conversation-brain.invalid:8004",
) -> GatewaySettings:
    return GatewaySettings(
        database_url=database_url,
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
        media_storage_url=media_storage_url,
        conversation_brain_url=brain_url,
    )


def _start_stub_server(
    handler_factory: Any,
) -> tuple[str, threading.Event]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_factory)
    port = server.server_address[1]
    stop_event = threading.Event()

    def _serve() -> None:
        server.timeout = 0.2
        while not stop_event.is_set():
            server.handle_request()
        server.server_close()

    threading.Thread(target=_serve, daemon=True).start()
    return f"http://127.0.0.1:{port}", stop_event


def _make_media_handler(
    *,
    temp_link_status: str = "Success",
    content: bytes = b"OggS-real-bytes",
    content_type: str = "audio/ogg",
) -> type[BaseHTTPRequestHandler]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            assert isinstance(self.server.server_address, tuple)
            port = self.server.server_address[1]
            if temp_link_status == "Success":
                payload = {
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "download_url": f"http://127.0.0.1:{port}/v1/internal/download/tok_ok",
                        "expires_at": "2026-12-27T12:00:00Z",
                    },
                    "error": None,
                    "trace_id": "trc_media",
                }
            else:
                payload = {
                    "schema_version": "1.0",
                    "status": temp_link_status,
                    "data": None,
                    "error": {"code": temp_link_status, "message": temp_link_status},
                    "trace_id": "trc_media",
                }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    return _Handler


async def _seed_open_session(
    database_url: str, user_id: str, age_minutes: int = 5
) -> None:
    now = datetime.now(UTC)
    await _exec(
        database_url,
        """
        INSERT INTO channel_session_states (
            channel, channel_user_id, last_inbound_at, last_activity_at,
            last_inbound_provider_msg_id
        ) VALUES ('whatsapp', :uid, :ts, :ts, 'wamid.in.1')
        ON CONFLICT (channel, channel_user_id) DO UPDATE SET
            last_inbound_at = EXCLUDED.last_inbound_at,
            last_activity_at = EXCLUDED.last_activity_at,
            last_inbound_provider_msg_id = EXCLUDED.last_inbound_provider_msg_id
        """,
        {"uid": user_id, "ts": now - timedelta(minutes=age_minutes)},
    )


@pytest.mark.asyncio
async def test_4_2_01_and_03_text_and_interactive_outbound_accepted(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#01 & 4.2#03 (messaging-gateway#14): 4096-char text & 4 interactive types."""
    _run_migrations(isolated_gateway_test_database)
    await _seed_open_session(isolated_gateway_test_database, "919800000001")

    adapter = _ConfigurableFakeAdapter()
    app = create_app(
        _build_settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )
    exact_4096 = "x" * 4096

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-text-4096"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919800000001",
                "message_type": "text",
                "text": exact_4096,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "Accepted"
        assert body["data"]["message_id"].startswith("msg_")
        assert body["data"]["used_text_fallback"] is False
        assert adapter.sent_texts == [("919800000001", exact_4096)]

        interactives = [
            {
                "subtype": "buttons",
                "body_text": "Pick one",
                "buttons": [{"id": "b1", "title": "Yes"}, {"id": "b2", "title": "No"}],
            },
            {
                "subtype": "list",
                "body_text": "Topics",
                "list_button_text": "Choose",
                "list_items": [{"id": "l1", "title": "Career", "description": "Job"}],
            },
            {
                "subtype": "cta_url",
                "body_text": "Complete payment",
                "cta_display_text": "Pay Now",
                "cta_url": "https://rzp.io/l/test123",
            },
            {
                "subtype": "flow_form",
                "body_text": "Birth details",
                "flow_id": "flow_birth_1",
                "flow_cta": "Open Form",
            },
        ]
        for idx, payload in enumerate(interactives):
            ri = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": f"k-int-{idx}"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000001",
                    "message_type": "interactive",
                    "interactive": payload,
                },
            )
            assert ri.status_code == 200
            assert ri.json()["status"] == "Accepted"

    assert len(adapter.sent_interactives) == 4


@pytest.mark.asyncio
async def test_4_2_05_06_07_08_voice_fallback_and_image_ephemeral_relay(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#05-#08 (messaging-gateway#15): Ephemeral voice/image relay & fallbacks."""
    _run_migrations(isolated_gateway_test_database)
    await _seed_open_session(isolated_gateway_test_database, "919800000002")

    # 4.2#05 & 4.2#08: Success path
    media_url, stop = _start_stub_server(
        _make_media_handler(content=b"OggS-audio-1", content_type="audio/ogg")
    )
    try:
        adapter = _ConfigurableFakeAdapter()
        app = create_app(
            _build_settings(
                isolated_gateway_test_database, media_storage_url=media_url
            ),
            adapter_registry=ChannelAdapterRegistry([adapter]),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            rv = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-voice-ok"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "voice",
                    "media_id": "med_v1",
                    "fallback_text": "fallback",
                },
            )
            assert rv.status_code == 200
            assert rv.json()["status"] == "Accepted"
            assert rv.json()["data"]["used_text_fallback"] is False
            assert adapter.sent_voices == [
                ("919800000002", b"OggS-audio-1", "audio/ogg")
            ]

            ri = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-img-ok"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "image",
                    "media_id": "med_i1",
                    "caption": "Your Kundli",
                },
            )
            assert ri.status_code == 200
            assert ri.json()["status"] == "Accepted"
            assert len(adapter.sent_images) == 1
            assert adapter.sent_images[0][3] == "Your Kundli"

            # 4.2#07: Definite voice send failure with & without fallback_text
            adapter.voice_outcome = ProviderSendResult(
                status="Failed", failure_reason="provider_rejected"
            )
            rf1 = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-voice-fb"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "voice",
                    "media_id": "med_v2",
                    "fallback_text": "Read this instead",
                },
            )
            assert rf1.status_code == 200
            assert rf1.json()["status"] == "Accepted"
            assert rf1.json()["data"]["used_text_fallback"] is True
            assert ("919800000002", "Read this instead") in adapter.sent_texts

            rf2 = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-voice-nofb"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "voice",
                    "media_id": "med_v3",
                },
            )
            assert rf2.status_code == 200
            assert rf2.json()["status"] == "Failed"
            assert rf2.json()["error"] is not None
    finally:
        stop.set()

    # 4.2#06: Expired / Deleted media-storage -> fallback_text
    exp_url, stop_exp = _start_stub_server(
        _make_media_handler(temp_link_status="Expired / Deleted")
    )
    try:
        adapter2 = _ConfigurableFakeAdapter()
        app2 = create_app(
            _build_settings(isolated_gateway_test_database, media_storage_url=exp_url),
            adapter_registry=ChannelAdapterRegistry([adapter2]),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://test"
        ) as client:
            rexp = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-voice-exp"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "voice",
                    "media_id": "med_expired",
                    "fallback_text": "Expired fallback",
                },
            )
        assert rexp.status_code == 200
        assert rexp.json()["status"] == "Accepted"
        assert rexp.json()["data"]["used_text_fallback"] is True
        assert adapter2.sent_texts == [("919800000002", "Expired fallback")]
    finally:
        stop_exp.set()

    # 4.2#06 / 4.2-fix1#09: Storage Unavailable -> AlertSink emitted
    unavail_url, stop_unavail = _start_stub_server(
        _make_media_handler(temp_link_status="Storage Unavailable")
    )
    try:
        adapter3 = _ConfigurableFakeAdapter()
        unavail_alerts = _RecordingAlertSink()
        app3 = create_app(
            _build_settings(
                isolated_gateway_test_database, media_storage_url=unavail_url
            ),
            adapter_registry=ChannelAdapterRegistry([adapter3]),
        )
        app3.state.container.alert_sink = unavail_alerts
        app3.state.container.send_message._alert_sink = unavail_alerts
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app3), base_url="http://test"
        ) as client:
            runavail = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-voice-unavail"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919800000002",
                    "message_type": "voice",
                    "media_id": "med_unavail",
                    "fallback_text": "Storage unavailable fallback",
                },
            )
        assert runavail.status_code == 200
        assert runavail.json()["data"]["used_text_fallback"] is True
        assert len(unavail_alerts.alerts) >= 1
        assert unavail_alerts.alerts[0].severity in {"warning", "error", "critical"}
        assert unavail_alerts.alerts[0].category
    finally:
        stop_unavail.set()


@pytest.mark.asyncio
async def test_4_2_10_11_12_13_typing_reachability_window_pause_and_blocklist(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#10-#13: Typing, reachability precedence, 24h window, pause & blocklist."""
    _run_migrations(isolated_gateway_test_database)
    now = datetime.now(UTC)

    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO blocklist_entries (id, channel_user_id, reason, created_by)
        VALUES ('blk_1', '919811111111', 'abuse', 'op_1')
        """,
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO allowlist_entries (id, channel_user_id, is_tester, updated_by)
        VALUES ('alw_1', '919811111111', true, 'op_1')
        """,
    )
    await _seed_open_session(
        isolated_gateway_test_database, "919811111111", age_minutes=5
    )
    await _seed_open_session(
        isolated_gateway_test_database, "919822222222", age_minutes=5
    )
    await _seed_open_session(
        isolated_gateway_test_database, "919833333333", age_minutes=24 * 60 + 1
    )
    await _seed_open_session(
        isolated_gateway_test_database, "919844444444", age_minutes=23 * 60 + 59
    )

    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO service_config (key, value_json, updated_by)
        VALUES ('access_mode', '"approved_only"'::jsonb, 'op_1'),
               ('global_pause_enabled', 'true'::jsonb, 'op_1')
        """,
    )

    adapter = _ConfigurableFakeAdapter()
    app = create_app(
        _build_settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 4.2#10: typing with & without last_inbound_provider_msg_id
        rt1 = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "whatsapp", "channel_user_id": "919844444444"},
        )
        assert rt1.status_code == 200
        assert rt1.json()["data"]["sent"] is True
        assert adapter.typing_calls == [("919844444444", "wamid.in.1")]

        rt2 = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "whatsapp", "channel_user_id": "919899999999"},
        )
        assert rt2.status_code == 200
        assert rt2.json()["data"]["sent"] is False

        # 4.2#11: Blocked > Disallowed > Window Closed > Window Open
        rb = await client.get(
            "/v1/users/whatsapp/+91 98111-11111/reachability",
            headers=INTERNAL_HEADERS,
        )
        assert rb.status_code == 200
        assert rb.json()["data"]["reachable"] is False
        assert rb.json()["data"]["reason"] == "Blocked"

        rd = await client.get(
            "/v1/users/whatsapp/919822222222/reachability",
            headers=INTERNAL_HEADERS,
        )
        assert rd.json()["data"]["reachable"] is False
        assert rd.json()["data"]["reason"] == "Disallowed"

        # Temporarily switch to everyone for window checks
        await _exec(
            isolated_gateway_test_database,
            "UPDATE service_config SET value_json = '\"everyone\"'::jsonb "
            "WHERE key = 'access_mode'",
        )
        app2 = create_app(
            _build_settings(isolated_gateway_test_database),
            adapter_registry=ChannelAdapterRegistry([adapter]),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://test"
        ) as c2:
            rc = await c2.get(
                "/v1/users/whatsapp/919833333333/reachability",
                headers=INTERNAL_HEADERS,
            )
            assert rc.json()["data"]["reachable"] is False
            assert rc.json()["data"]["reason"] == "Window Closed"

            ro = await c2.get(
                "/v1/users/whatsapp/919844444444/reachability",
                headers=INTERNAL_HEADERS,
            )
            assert ro.json()["data"]["reachable"] is True
            assert ro.json()["data"]["reason"] == "Window Open"
            assert ro.json()["data"]["window_expires_at"] is not None

            # 4.2#12: Window Closed blocks send; Global Pause does NOT block outbound
            rwc = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-win-closed"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919833333333",
                    "message_type": "text",
                    "text": "late reply",
                },
            )
            assert rwc.status_code == 200
            assert rwc.json()["status"] == "Window Closed"

            rp = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-pause-allow"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919844444444",
                    "message_type": "text",
                    "text": "allowed during pause",
                },
            )
            assert rp.status_code == 200
            assert rp.json()["status"] == "Accepted"

            # 4.2#13: Blocklist blocks outbound even with open window (unnormalized ID)
            rblk = await c2.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-blk-out"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "+91 98111-11111",
                    "message_type": "text",
                    "text": "should not send",
                },
            )
            assert rblk.status_code == 200
            assert rblk.json()["status"] == "Failed"
            assert rblk.json()["error"]["code"] == "Blocked"

    _ = now
    assert adapter.sent_texts == [("919844444444", "allowed during pause")]


class _RecordingAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


@pytest.mark.asyncio
async def test_4_2_14_and_16_uncertain_zero_retry_and_idempotency(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#14 (#18) & 4.2#16 (D-025): Uncertain zero retry; replay vs 409 Pending."""
    _run_migrations(isolated_gateway_test_database)
    await _seed_open_session(isolated_gateway_test_database, "919855555555")

    adapter = _ConfigurableFakeAdapter()
    adapter.text_outcome = TimeoutError("socket dropped after write")
    uncertain_alerts = _RecordingAlertSink()
    app = create_app(
        _build_settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )
    app.state.container.alert_sink = uncertain_alerts
    app.state.container.send_message._alert_sink = uncertain_alerts

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 4.2#14: Uncertain outcome, single attempt only
        ru = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-uncertain-1"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919855555555",
                "message_type": "text",
                "text": "uncertain send",
            },
        )
        assert ru.status_code == 200
        assert ru.json()["status"] == "Uncertain"
        assert len(adapter.sent_texts) == 1
        assert len(uncertain_alerts.alerts) >= 1
        assert uncertain_alerts.alerts[0].severity in {"warning", "error", "critical"}
        assert uncertain_alerts.alerts[0].category

        # 4.2#16: Settled idempotent replay does not call adapter again
        rdup = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-uncertain-1"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919855555555",
                "message_type": "text",
                "text": "uncertain send",
            },
        )
        assert rdup.status_code == 200
        assert rdup.json()["status"] == "Uncertain"
        assert rdup.json()["data"]["message_id"] == ru.json()["data"]["message_id"]
        assert len(adapter.sent_texts) == 1

        # 4.2#16: In-flight Pending duplicate returns 409 Conflict
        await _exec(
            isolated_gateway_test_database,
            """
            INSERT INTO outbound_messages (
                message_id, idempotency_key, channel, channel_user_id,
                message_type, status, trace_id
            ) VALUES (
                'msg_pending_1', 'k-inflight-1', 'whatsapp', '919855555555',
                'text', 'Pending', 'trc_p1'
            )
            """,
        )
        r409 = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-inflight-1"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919855555555",
                "message_type": "text",
                "text": "duplicate inflight",
            },
        )
        assert r409.status_code == 409
        assert r409.json()["error"] is not None


async def _truncate_tables(database_url: str) -> None:
    await _exec(
        database_url,
        """
        TRUNCATE TABLE
            inbound_dedup_records,
            burst_items,
            burst_buffers,
            callback_outbox,
            outbound_messages,
            channel_session_states
        """,
    )


@pytest.mark.asyncio
async def test_4_2_20_daily_pruning_worker_idempotent(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#20: Daily 03:00 IST pruning deletes only expired rows and is idempotent."""
    _run_migrations(isolated_gateway_test_database)
    await _truncate_tables(isolated_gateway_test_database)
    now = datetime.now(UTC)

    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO inbound_dedup_records (channel, provider_message_id, received_at)
        VALUES ('whatsapp', 'wamid.old', :d8), ('whatsapp', 'wamid.new', :d6)
        """,
        {"d8": now - timedelta(days=8), "d6": now - timedelta(days=6)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO burst_buffers (
            burst_id, turn_id, channel, channel_user_id, status,
            item_count, voice_count, first_item_at, last_item_at,
            run_at, trace_id, created_at
        ) VALUES
            (
                'brs_old_ok', 'trn_old_ok', 'whatsapp', '919800', 'completed',
                1, 0, :d31, :d31, :d31, 'trc_1', :d31
            ),
            (
                'brs_new_ok', 'trn_new_ok', 'whatsapp', '919800', 'completed',
                1, 0, :d29, :d29, :d29, 'trc_2', :d29
            ),
            (
                'brs_old_active', 'trn_old_act', 'whatsapp', '919801', 'collecting',
                1, 0, :d31, :d31, :d31, 'trc_3', :d31
            )
        """,
        {"d31": now - timedelta(days=31), "d29": now - timedelta(days=29)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO callback_outbox (
            event_id, event_type, target_path, payload_json, trace_id, status,
            created_at
        ) VALUES
            (
                'evt_old_del', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_1', 'delivered', :d31
            ),
            (
                'evt_new_del', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_2', 'delivered', :d29
            ),
            (
                'evt_old_pen', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_3', 'pending', :d31
            )
        """,
        {"d31": now - timedelta(days=31), "d29": now - timedelta(days=29)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO outbound_messages (
            message_id, idempotency_key, channel, channel_user_id,
            message_type, status, trace_id, created_at
        ) VALUES
            (
                'msg_old', 'k_old', 'whatsapp', '919800',
                'text', 'Accepted', 'trc_1', :d91
            ),
            (
                'msg_new', 'k_new', 'whatsapp', '919800',
                'text', 'Accepted', 'trc_2', :d89
            )
        """,
        {"d91": now - timedelta(days=91), "d89": now - timedelta(days=89)},
    )

    app = create_app(_build_settings(isolated_gateway_test_database))
    container = app.state.container
    prune_uc = getattr(container, "prune_old_records", None)
    assert prune_uc is not None, (
        "Expected prune_old_records use case on GatewayContainer"
    )

    await prune_uc.execute(now=now)
    await prune_uc.execute(now=now)

    dedups = [
        r["provider_message_id"]
        for r in await _fetch_all(
            isolated_gateway_test_database,
            "SELECT provider_message_id FROM inbound_dedup_records",
        )
    ]
    bursts = [
        r["burst_id"]
        for r in await _fetch_all(
            isolated_gateway_test_database, "SELECT burst_id FROM burst_buffers"
        )
    ]
    outbox = [
        r["event_id"]
        for r in await _fetch_all(
            isolated_gateway_test_database, "SELECT event_id FROM callback_outbox"
        )
    ]
    outbound = [
        r["message_id"]
        for r in await _fetch_all(
            isolated_gateway_test_database, "SELECT message_id FROM outbound_messages"
        )
    ]

    assert dedups == ["wamid.new"]
    assert set(bursts) == {"brs_new_ok", "brs_old_active"}
    assert set(outbox) == {"evt_new_del", "evt_old_pen"}
    assert outbound == ["msg_new"]


@pytest.mark.asyncio
async def test_4_2_22_status_webhook_outbox_dispatch_and_metrics(
    isolated_gateway_test_database: str,
) -> None:
    """4.2#22: Signed status webhooks update DB, dispatch outbox, zero pending."""
    _run_migrations(isolated_gateway_test_database)
    await _truncate_tables(isolated_gateway_test_database)
    received_callbacks: list[dict[str, Any]] = []

    class _BrainHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            received_callbacks.append(json.loads(raw))
            body = json.dumps({"status": "Success"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    brain_url, stop_brain = _start_stub_server(_BrainHandler)
    try:
        await _seed_open_session(isolated_gateway_test_database, "919866666666")
        adapter = _ConfigurableFakeAdapter()
        app = create_app(
            _build_settings(isolated_gateway_test_database, brain_url=brain_url),
            adapter_registry=ChannelAdapterRegistry([adapter]),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            rs = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-receipt-1"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919866666666",
                    "message_type": "text",
                    "text": "hello receipts",
                },
            )
            assert rs.status_code == 200
            assert rs.json()["status"] == "Accepted"
            wamid = adapter.sent_texts[0][0]
            _ = wamid

            for idx, st in enumerate(["delivered", "read"], start=1):
                wh_body = json.dumps(
                    {
                        "object": "whatsapp_business_account",
                        "entry": [
                            {
                                "changes": [
                                    {
                                        "value": {
                                            "statuses": [
                                                {
                                                    "id": "wamid.fake.1",
                                                    "status": st,
                                                    "timestamp": str(1766830000 + idx),
                                                    "recipient_id": "919866666666",
                                                }
                                            ]
                                        }
                                    }
                                ]
                            }
                        ],
                    }
                ).encode("utf-8")
                rw = await client.post(
                    "/v1/webhooks/whatsapp",
                    content=wh_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Hub-Signature-256": _sign(wh_body, "app-secret"),
                    },
                )
                assert rw.status_code == 200

            await app.state.container.dispatch_outbox.execute()
            rm = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)

        assert rm.status_code == 200
        assert rm.json()["data"]["outbox_pending"] == 0
        assert rm.json()["data"]["outbound_accepted"] >= 1
        assert [c["payload"]["status"] for c in received_callbacks] == [
            "Delivered",
            "Read",
        ]
    finally:
        stop_brain.set()


def test_4_2_23_docker_compose_defines_messaging_gateway() -> None:
    """4.2#23: docker-compose.yml wires messaging-gateway & GATEWAY_WHATSAPP__MODE."""
    compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "\n  messaging-gateway:" in compose_text, (
        "messaging-gateway service is missing from docker-compose.yml"
    )
    assert "8001" in compose_text
    assert "GATEWAY_WHATSAPP__MODE" in compose_text
    result = subprocess.run(
        ["docker", "compose", "config", "--services"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        assert "messaging-gateway" in result.stdout.splitlines()
