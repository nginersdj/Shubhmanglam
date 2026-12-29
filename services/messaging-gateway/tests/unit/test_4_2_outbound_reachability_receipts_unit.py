"""Unit tests for Task 4.2: outbound delivery, 24h window, typing, receipts & redaction.

Covers: 4.2#01 through 4.2#16 (unit), 4.2#19.
Pure domain & use-case tests run without a live Postgres instance.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any

import httpx
import pytest
import structlog
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.application.send_message_use_case import SendMessageUseCase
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
from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG
from messaging_gateway.domain.state_machine import (
    DeliveryStatus,
    should_advance_delivery_status,
)
from messaging_gateway.main import create_app
from messaging_gateway.settings import GatewaySettings
from shared.alerts import AlertPayload

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_unit_42",
    "X-Turn-Id": "trn_unit_42",
}

ADMIN_HEADERS = {
    "X-Admin-Api-Key": "admin-secret",
    "X-Operator-Id": "op_unit_42",
    "X-Trace-Id": "trc_admin_42",
}


def _build_settings(
    *, media_storage_url: str = "http://media-storage.invalid:8007"
) -> GatewaySettings:
    return GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
        media_storage_url=media_storage_url,
    )


class _ConfigurableFakeWhatsAppAdapter(FakeWhatsAppAdapter):
    """FakeWhatsAppAdapter with configurable send outcomes for failure tests."""

    def __init__(self, *, app_secret: str = "app-secret") -> None:
        super().__init__(app_secret=app_secret)
        self.text_outcome: ProviderSendResult | Exception | None = None
        self.voice_outcome: ProviderSendResult | Exception | None = None
        self.image_outcome: ProviderSendResult | Exception | None = None
        self.interactive_outcome: ProviderSendResult | Exception | None = None

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_texts.append((channel_user_id, text))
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

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_images.append((channel_user_id, image_bytes, mime_type, caption))
        if isinstance(self.image_outcome, Exception):
            raise self.image_outcome
        if self.image_outcome is not None:
            return self.image_outcome
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def send_interactive(
        self, channel_user_id: str, interactive: Any
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_interactives.append((channel_user_id, interactive))
        if isinstance(self.interactive_outcome, Exception):
            raise self.interactive_outcome
        if self.interactive_outcome is not None:
            return self.interactive_outcome
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )


def _start_fake_media_server(
    *,
    temp_link_status: str = "Success",
    download_bytes: bytes = b"OggS-fake-audio-bytes",
    download_failures_before_ok: int = 0,
) -> tuple[str, list[str], threading.Event]:
    """Spin up a localhost stub media-storage HTTP server for unit tests."""
    requests_seen: list[str] = []
    state = {"failures_left": download_failures_before_ok}
    stop_event = threading.Event()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            requests_seen.append(f"POST {self.path}")
            if self.path.endswith("/temp-link"):
                assert isinstance(self.server.server_address, tuple)
                port = self.server.server_address[1]
                if temp_link_status == "Success":
                    payload = {
                        "schema_version": "1.0",
                        "status": "Success",
                        "data": {
                            "download_url": f"http://127.0.0.1:{port}/v1/internal/download/tok_1",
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
                        "error": {
                            "code": temp_link_status,
                            "message": f"stub:{temp_link_status}",
                        },
                        "trace_id": "trc_media",
                    }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_GET(self) -> None:
            requests_seen.append(f"GET {self.path}")
            if self.path.startswith("/v1/internal/download/"):
                if state["failures_left"] > 0:
                    state["failures_left"] -= 1
                    self.send_response(503)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/ogg")
                self.send_header("Content-Length", str(len(download_bytes)))
                self.end_headers()
                self.wfile.write(download_bytes)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]

    def _serve() -> None:
        server.timeout = 0.2
        while not stop_event.is_set():
            server.handle_request()
        server.server_close()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{port}", requests_seen, stop_event


@dataclass(slots=True)
class _FakeOutboundRecord:
    message_id: str
    channel: str
    channel_user_id: str
    provider_message_id: str | None
    status: str
    turn_id: str | None = None
    trace_id: str = "trc_out_1"
    failure_reason: str | None = None
    updated_at: datetime | None = None


class _FakeBlocklistRepo:
    def __init__(self, entries: set[str]) -> None:
        self.entries = entries

    async def exists(self, channel_user_id: str) -> bool:
        return channel_user_id in self.entries

    async def upsert(
        self, channel_user_id: str, reason: str | None, created_by: str
    ) -> BlocklistEntry:
        self.entries.add(channel_user_id)
        return BlocklistEntry(
            id="blk_1",
            channel_user_id=channel_user_id,
            reason=reason,
            created_by=created_by,
        )

    async def remove(self, channel_user_id: str) -> bool:
        if channel_user_id in self.entries:
            self.entries.remove(channel_user_id)
            return True
        return False


class _FakeAllowlistRepo:
    def __init__(self, entries: dict[str, AllowlistEntry]) -> None:
        self.entries = entries

    async def get(self, channel_user_id: str) -> AllowlistEntry | None:
        return self.entries.get(channel_user_id)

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
        self.entries[channel_user_id] = entry
        return entry

    async def remove(self, channel_user_id: str) -> bool:
        return self.entries.pop(channel_user_id, None) is not None


class _FakeSessionRepo:
    def __init__(self, states: dict[tuple[str, str], ChannelSessionState]) -> None:
        self.states = states

    async def get(
        self, channel: str, channel_user_id: str
    ) -> ChannelSessionState | None:
        return self.states.get((channel, channel_user_id))

    async def upsert(self, state: ChannelSessionState) -> ChannelSessionState:
        self.states[(state.channel, state.channel_user_id)] = state
        return state


class _FakeDedupRepo:
    def __init__(self, seen: set[tuple[str, str]]) -> None:
        self.seen = seen

    async def insert_if_new(
        self, channel: str, provider_message_id: str, received_at: datetime
    ) -> bool:
        key = (channel, provider_message_id)
        if key in self.seen:
            return False
        self.seen.add(key)
        return True

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeBurstRepo:
    def __init__(self) -> None:
        self.buffers: dict[str, BurstBuffer] = {}
        self.items: list[BurstItem] = []

    async def acquire_user_lock(self, channel: str, channel_user_id: str) -> None:
        return None

    async def get_collecting_for_user(
        self, channel: str, channel_user_id: str
    ) -> BurstBuffer | None:
        for buf in self.buffers.values():
            if (
                buf.channel == channel
                and buf.channel_user_id == channel_user_id
                and buf.status == "collecting"
            ):
                return buf
        return None

    async def create_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        self.buffers[buffer.burst_id] = buffer
        return buffer

    async def update_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        self.buffers[buffer.burst_id] = buffer
        return buffer

    async def add_item(self, item: BurstItem) -> BurstItem:
        self.items.append(item)
        return item

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeCooldownRepo:
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str, str], datetime] = {}

    async def get_last_sent_at(
        self, channel: str, channel_user_id: str, notice_category: str
    ) -> datetime | None:
        return self.entries.get((channel, channel_user_id, notice_category))

    async def upsert_last_sent_at(
        self,
        channel: str,
        channel_user_id: str,
        notice_category: str,
        last_sent_at: datetime,
    ) -> None:
        self.entries[(channel, channel_user_id, notice_category)] = last_sent_at


class _FakeConfigRepo:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    async def get_all(self) -> dict[str, Any]:
        return dict(self.data)

    async def set_many(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]:
        self.data.update(updates)
        return dict(self.data)


class _FakeOutboundRepo:
    def __init__(self, records: dict[tuple[str, str], _FakeOutboundRecord]) -> None:
        self.records = records
        self.by_idempotency_key: dict[str, OutboundMessage] = {}

    async def try_reserve_pending(self, record: OutboundMessage) -> bool:
        if record.idempotency_key in self.by_idempotency_key:
            return False
        self.by_idempotency_key[record.idempotency_key] = record
        return True

    async def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> OutboundMessage | None:
        return self.by_idempotency_key.get(idempotency_key)

    async def update_outcome(
        self,
        message_id: str,
        *,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        response_json: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        for rec in self.by_idempotency_key.values():
            if rec.message_id == message_id:
                rec.status = status
                rec.provider_message_id = provider_message_id
                rec.used_text_fallback = used_text_fallback
                rec.failure_reason = failure_reason
                rec.response_json = response_json
                rec.updated_at = updated_at
                return

    async def get_by_provider_message_id(
        self, channel: str, provider_message_id: str
    ) -> Any:
        return self.records.get((channel, provider_message_id))

    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None:
        for rec in self.records.values():
            if rec.message_id == message_id:
                rec.status = status
                rec.failure_reason = failure_reason
                rec.updated_at = updated_at
                return

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeOutboxRepo:
    def __init__(self, events: list[OutboxEvent]) -> None:
        self.events = events

    async def enqueue(self, event: OutboxEvent) -> OutboxEvent:
        self.events.append(event)
        return event

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[OutboxEvent]:
        return []

    async def mark_delivered(self, event_id: str) -> None:
        return None

    async def mark_retry(
        self, event_id: str, *, attempts: int, run_at: datetime, last_error: str
    ) -> None:
        return None

    async def mark_dead_letter(
        self, event_id: str, *, attempts: int, last_error: str
    ) -> None:
        return None

    async def count_by_status(self) -> dict[str, int]:
        return {}

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeReceiptUoW:
    def __init__(
        self,
        *,
        outbound_records: dict[tuple[str, str], _FakeOutboundRecord],
        outbox_events: list[OutboxEvent],
        sessions: dict[tuple[str, str], ChannelSessionState] | None = None,
        outbound_repo: _FakeOutboundRepo | None = None,
    ) -> None:
        self.blocklist = _FakeBlocklistRepo(set())
        self.allowlist = _FakeAllowlistRepo({})
        self.sessions = _FakeSessionRepo(sessions if sessions is not None else {})
        self.dedup = _FakeDedupRepo(set())
        self.bursts = _FakeBurstRepo()
        self.cooldowns = _FakeCooldownRepo()
        self.config = _FakeConfigRepo(dict(DEFAULT_SERVICE_CONFIG))
        self.outbound = outbound_repo or _FakeOutboundRepo(outbound_records)
        self.outbox = _FakeOutboxRepo(outbox_events)
        self.committed = False

    async def __aenter__(self) -> _FakeReceiptUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.committed = False


def _status_webhook_payload(
    provider_msg_id: str, status: str, ts: int
) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "statuses": [
                                {
                                    "id": provider_msg_id,
                                    "status": status,
                                    "timestamp": str(ts),
                                    "recipient_id": "919876543210",
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }


@pytest.fixture(autouse=True)
def _set_shared_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")


@pytest.mark.asyncio
async def test_4_2_02_invalid_outbound_payload_limits_return_400() -> None:
    """4.2#02 (messaging-gateway#14): Limit violations return 400 Invalid Input."""
    adapter = _ConfigurableFakeWhatsAppAdapter()
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )

    cases = [
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "text",
            "text": "a" * 4097,
        },
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "text",
            "text": "",
        },
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "image",
            "media_id": "med_img_1",
            "caption": "c" * 1025,
        },
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "voice",
            "media_id": "med_voice_1",
            "fallback_text": "f" * 4097,
        },
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "voice",
        },
        {
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "message_type": "image",
        },
    ]

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for idx, body in enumerate(cases):
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": f"k-bad-{idx}"},
                json=body,
            )
            assert r.status_code == 400, f"case {idx} expected 400, got {r.status_code}"
            err_body = r.json()
            assert err_body["status"] == "Invalid Input"
            assert err_body["error"] is not None

    assert adapter.sent_texts == []
    assert adapter.sent_voices == []
    assert adapter.sent_images == []


@pytest.mark.asyncio
async def test_4_2_04_invalid_interactive_payloads_rejected_without_send() -> None:
    """4.2#04 (messaging-gateway#14): Invalid interactive subtypes return 400/422."""
    adapter = _ConfigurableFakeWhatsAppAdapter()
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )

    cases = [
        {
            "subtype": "buttons",
            "body_text": "Choose",
            "buttons": [{"id": f"b{i}", "title": f"Btn {i}"} for i in range(4)],
        },
        {
            "subtype": "list",
            "body_text": "Pick",
            "list_button_text": "Options",
            "list_items": [{"id": f"l{i}", "title": f"Item {i}"} for i in range(11)],
        },
        {
            "subtype": "cta_url",
            "body_text": "Pay",
            "cta_display_text": "Open",
            "cta_url": "http://insecure.example.com/pay",
        },
        {
            "subtype": "flow_form",
            "body_text": "Details",
            "flow_id": "",
            "flow_cta": "Start",
        },
        {
            "subtype": "flow_form",
            "body_text": "Details",
            "flow_id": "flow_123",
            "flow_cta": "",
        },
    ]

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for idx, interactive in enumerate(cases):
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": f"k-int-bad-{idx}"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "interactive",
                    "interactive": interactive,
                },
            )
            assert r.status_code in {400, 422}, (
                f"interactive case {idx} expected 400/422, got {r.status_code}"
            )
            assert r.json()["error"] is not None

    assert adapter.sent_interactives == []


def test_4_2_15_monotonic_delivery_status_transitions() -> None:
    """4.2#15 (messaging-gateway#18): Domain monotonic delivery status guard."""
    assert should_advance_delivery_status(
        DeliveryStatus.ACCEPTED, DeliveryStatus.DELIVERED
    )
    assert not should_advance_delivery_status(
        DeliveryStatus.DELIVERED, DeliveryStatus.ACCEPTED
    )
    assert should_advance_delivery_status(DeliveryStatus.DELIVERED, DeliveryStatus.READ)
    assert not should_advance_delivery_status(
        DeliveryStatus.READ, DeliveryStatus.FAILED
    )
    assert should_advance_delivery_status(
        DeliveryStatus.ACCEPTED, DeliveryStatus.FAILED
    )
    assert should_advance_delivery_status(
        DeliveryStatus.DELIVERED, DeliveryStatus.FAILED
    )


@pytest.mark.asyncio
async def test_4_2_15_status_webhooks_advance_monotonically_and_enqueue_outbox() -> (
    None
):
    """4.2#15 (messaging-gateway#18): Monotonic status webhooks & outbox enqueue."""
    outbound_records = {
        ("whatsapp", "wamid.out1"): _FakeOutboundRecord(
            message_id="msg_out1",
            channel="whatsapp",
            channel_user_id="919876543210",
            provider_message_id="wamid.out1",
            status="Accepted",
            turn_id="trn_out1",
        ),
        ("whatsapp", "wamid.out2"): _FakeOutboundRecord(
            message_id="msg_out2",
            channel="whatsapp",
            channel_user_id="919876543210",
            provider_message_id="wamid.out2",
            status="Delivered",
            turn_id="trn_out2",
        ),
    }
    outbox_events: list[OutboxEvent] = []

    async def _config() -> dict[str, Any]:
        return dict(DEFAULT_SERVICE_CONFIG)

    use_case = IngestWebhookUseCase(
        lambda: _FakeReceiptUoW(
            outbound_records=outbound_records, outbox_events=outbox_events
        ),
        ChannelAdapterRegistry([FakeWhatsAppAdapter(app_secret="app-secret")]),
        config_provider=_config,
    )

    base_ts = int(datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC).timestamp())
    await use_case.execute(
        "whatsapp",
        _status_webhook_payload("wamid.out1", "delivered", base_ts + 1),
        trace_id="trc_s1",
    )
    await use_case.execute(
        "whatsapp",
        _status_webhook_payload("wamid.out1", "accepted", base_ts + 2),
        trace_id="trc_s2",
    )
    await use_case.execute(
        "whatsapp",
        _status_webhook_payload("wamid.out1", "read", base_ts + 3),
        trace_id="trc_s3",
    )
    await use_case.execute(
        "whatsapp",
        _status_webhook_payload("wamid.out1", "failed", base_ts + 4),
        trace_id="trc_s4",
    )
    await use_case.execute(
        "whatsapp",
        _status_webhook_payload("wamid.out2", "failed", base_ts + 5),
        trace_id="trc_s5",
    )

    assert outbound_records[("whatsapp", "wamid.out1")].status == "Read"
    assert outbound_records[("whatsapp", "wamid.out2")].status == "Failed"
    assert len(outbox_events) == 3
    statuses = [ev.payload_json["payload"]["status"] for ev in outbox_events]
    assert statuses == ["Delivered", "Read", "Failed"]
    for ev in outbox_events:
        assert ev.event_type == "message.delivery.updated"
        assert ev.target_path == "/v1/callbacks/delivery-status"


def _wire_fake_send_message(
    app: Any,
    *,
    channel_user_id: str = "919876543210",
) -> None:
    """Replace send_message UoW factory with in-memory fakes for DB-free unit tests."""
    now = datetime.now(UTC)
    sessions = {
        ("whatsapp", channel_user_id): ChannelSessionState(
            channel="whatsapp",
            channel_user_id=channel_user_id,
            last_inbound_at=now - timedelta(minutes=5),
            last_activity_at=now - timedelta(minutes=5),
            last_inbound_provider_msg_id="wamid.in.unit",
        )
    }
    outbound_repo = _FakeOutboundRepo({})
    container = app.state.container
    container.send_message = SendMessageUseCase(
        lambda: _FakeReceiptUoW(
            outbound_records={},
            outbox_events=[],
            sessions=sessions,
            outbound_repo=outbound_repo,
        ),
        container.adapter_registry,
        container.media_storage_client,
        container.alert_sink,
        container.metrics,
    )


@pytest.mark.asyncio
async def test_4_2_09_media_download_retries_once_on_transient_failure() -> None:
    """4.2#09: Outbound media download retries once (max 2 attempts)."""
    base_url, seen, stop = _start_fake_media_server(
        download_bytes=b"OggS-retry-ok",
        download_failures_before_ok=1,
    )
    try:
        adapter = _ConfigurableFakeWhatsAppAdapter()
        app = create_app(
            _build_settings(media_storage_url=base_url),
            adapter_registry=ChannelAdapterRegistry([adapter]),
        )
        _wire_fake_send_message(app)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-retry-once"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "voice",
                    "media_id": "med_01",
                    "fallback_text": "fallback",
                },
            )
        assert r.status_code == 200
        assert r.json()["status"] == "Accepted"
        get_calls = [s for s in seen if s.startswith("GET /v1/internal/download/")]
        assert len(get_calls) == 2
        assert adapter.sent_voices == [("919876543210", b"OggS-retry-ok", "audio/ogg")]
    finally:
        stop.set()


class _RecordingAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


@pytest.mark.asyncio
async def test_4_2_09_media_download_two_failures_emits_alert() -> None:
    """4.2#09 / 4.2-fix1#09: Two failed download attempts emit an AlertSink alert."""
    base_url, seen, stop = _start_fake_media_server(
        download_bytes=b"OggS-never",
        download_failures_before_ok=5,
    )
    try:
        adapter = _ConfigurableFakeWhatsAppAdapter()
        alert_sink = _RecordingAlertSink()
        app = create_app(
            _build_settings(media_storage_url=base_url),
            adapter_registry=ChannelAdapterRegistry([adapter]),
        )
        app.state.container.alert_sink = alert_sink
        _wire_fake_send_message(app)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-retry-fail-2"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "voice",
                    "media_id": "med_02",
                    "fallback_text": "fallback after 2 fails",
                },
            )
        assert r.status_code == 200
        assert r.json()["data"]["used_text_fallback"] is True
        get_calls = [s for s in seen if s.startswith("GET /v1/internal/download/")]
        assert len(get_calls) == 2
        assert len(alert_sink.alerts) >= 1
        assert alert_sink.alerts[0].severity in {"warning", "error", "critical"}
        assert alert_sink.alerts[0].category
    finally:
        stop.set()


@pytest.mark.asyncio
async def test_4_2_19_structlog_redacts_message_text_and_secrets() -> None:
    """4.2#19: Structured logs never leak raw message text or WhatsApp tokens."""
    adapter = _ConfigurableFakeWhatsAppAdapter()
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry([adapter]),
    )
    _wire_fake_send_message(app)
    secret_text = "secret-astro-question-do-not-log"

    with structlog.testing.capture_logs() as cap_logs:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "k-redact-1"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "text",
                    "text": secret_text,
                },
            )
    assert r.status_code == 200
    serialized = json.dumps(cap_logs)
    assert secret_text not in serialized
    assert "919876543210" not in serialized
    assert "app-secret" not in serialized
