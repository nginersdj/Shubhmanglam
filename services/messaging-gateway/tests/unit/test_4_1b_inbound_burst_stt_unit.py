"""Unit tests for Task 4.1b: validation, async media relay, burst settling, STT, outbox.

Covers: 4.1b-01 through 4.1b-18.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any

import pytest
import structlog
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import (
    FlushBurstUseCase,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
)
from messaging_gateway.domain.rules import (
    DEFAULT_SERVICE_CONFIG,
    compute_burst_run_at,
)
from messaging_gateway.ports.clients import (
    BrainDeliveryResult,
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
    SttResult,
)
from shared.alerts import AlertPayload
from shared.ids import generate_id


@dataclass(slots=True)
class FakeOutboxEntry:
    event_id: str
    event_type: str
    target_path: str
    payload_json: dict[str, Any]
    trace_id: str
    turn_id: str | None = None
    status: str = "pending"
    attempts: int = 0
    run_at: datetime | None = None
    locked_until: datetime | None = None
    last_error: str | None = None
    created_at: datetime | None = None


class FakeAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class FakeMediaStorageClient:
    def __init__(self, result: MediaStoreResult | None = None) -> None:
        self.result = result or MediaStoreResult(status="Success", media_id="med_123")
        self.calls: list[dict[str, Any]] = []

    async def store_media_from_url(
        self,
        *,
        category: str,
        source_url: str,
        source_auth_header: str | None,
        file_type: str | None,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaStoreResult:
        self.calls.append(
            {
                "category": category,
                "source_url": source_url,
                "source_auth_header": source_auth_header,
                "file_type": file_type,
                "idempotency_key": idempotency_key,
                "trace_id": trace_id,
            }
        )
        return self.result

    async def get_temp_link(
        self,
        *,
        media_id: str,
        trace_id: str,
    ) -> MediaTempLinkResult:
        _ = (media_id, trace_id)
        return MediaTempLinkResult(status="Storage Unavailable")

    async def download_temp_bytes(
        self,
        *,
        download_url: str,
        trace_id: str,
    ) -> MediaDownloadResult:
        _ = (download_url, trace_id)
        return MediaDownloadResult(ok=False, error_code="Not Implemented")


class FakeVoiceSpeechClient:
    def __init__(
        self,
        *,
        results_by_media_id: dict[str, SttResult] | None = None,
        default_result: SttResult | None = None,
        delay_sec: float = 0.0,
    ) -> None:
        self.results_by_media_id = results_by_media_id or {}
        self.default_result = default_result or SttResult(
            status="Success",
            transcript="Meri shaadi kab hogi",
            detected_language="hinglish",
            audio_duration_sec=5.2,
        )
        self.delay_sec = delay_sec
        self.calls: list[dict[str, Any]] = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def transcribe(
        self,
        *,
        audio_media_id: str,
        turn_id: str,
        part_index: int,
        trace_id: str,
        language_hint: str | None = None,
    ) -> SttResult:
        self.calls.append(
            {
                "audio_media_id": audio_media_id,
                "turn_id": turn_id,
                "part_index": part_index,
                "trace_id": trace_id,
                "language_hint": language_hint,
            }
        )
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay_sec > 0:
                await asyncio.sleep(self.delay_sec)
            return self.results_by_media_id.get(audio_media_id, self.default_result)
        finally:
            self.in_flight -= 1


class FakeBrainClient:
    def __init__(self, results: list[BrainDeliveryResult] | None = None) -> None:
        self._results = list(results or [])
        self.calls: list[dict[str, Any]] = []

    async def deliver_signal(
        self,
        *,
        target_path: str,
        payload_json: dict[str, Any],
        event_id: str,
        trace_id: str,
        turn_id: str | None = None,
    ) -> BrainDeliveryResult:
        self.calls.append(
            {
                "target_path": target_path,
                "payload_json": payload_json,
                "event_id": event_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self._results:
            return self._results.pop(0)
        return BrainDeliveryResult(status_code=200, ok=True)


class FakeGatewayState:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.blocklist: dict[str, BlocklistEntry] = {}
        self.allowlist: dict[str, AllowlistEntry] = {}
        self.sessions: dict[tuple[str, str], ChannelSessionState] = {}
        self.dedup: set[tuple[str, str]] = set()
        self.buffers: list[BurstBuffer] = []
        self.items: list[BurstItem] = []
        self.outbox: list[FakeOutboxEntry] = []
        self.cooldowns: dict[tuple[str, str, str], datetime] = {}
        self.config: dict[str, Any] = dict(DEFAULT_SERVICE_CONFIG)
        if config:
            self.config.update(config)


class _FakeBlocklistRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def exists(self, channel_user_id: str) -> bool:
        return channel_user_id in self._state.blocklist

    async def upsert(
        self, channel_user_id: str, reason: str | None, created_by: str
    ) -> BlocklistEntry:
        entry = BlocklistEntry(
            id=generate_id("blk_"),
            channel_user_id=channel_user_id,
            reason=reason,
            created_at=datetime.now(UTC),
            created_by=created_by,
        )
        self._state.blocklist[channel_user_id] = entry
        return entry

    async def remove(self, channel_user_id: str) -> bool:
        return self._state.blocklist.pop(channel_user_id, None) is not None


class _FakeAllowlistRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def get(self, channel_user_id: str) -> AllowlistEntry | None:
        return self._state.allowlist.get(channel_user_id)

    async def upsert(
        self,
        channel_user_id: str,
        is_tester: bool,
        note: str | None,
        updated_by: str,
    ) -> AllowlistEntry:
        now = datetime.now(UTC)
        entry = AllowlistEntry(
            id=generate_id("alw_"),
            channel_user_id=channel_user_id,
            is_tester=is_tester,
            note=note,
            created_at=now,
            updated_at=now,
            updated_by=updated_by,
        )
        self._state.allowlist[channel_user_id] = entry
        return entry

    async def remove(self, channel_user_id: str) -> bool:
        return self._state.allowlist.pop(channel_user_id, None) is not None


class _FakeSessionRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def get(
        self, channel: str, channel_user_id: str
    ) -> ChannelSessionState | None:
        return self._state.sessions.get((channel, channel_user_id))

    async def upsert(self, state: ChannelSessionState) -> ChannelSessionState:
        self._state.sessions[(state.channel, state.channel_user_id)] = state
        return state


class _FakeDedupRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def insert_if_new(
        self, channel: str, provider_message_id: str, received_at: datetime
    ) -> bool:
        _ = received_at
        key = (channel, provider_message_id)
        if key in self._state.dedup:
            return False
        self._state.dedup.add(key)
        return True

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeBurstRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def acquire_user_lock(self, channel: str, channel_user_id: str) -> None:
        _ = (channel, channel_user_id)

    async def get_collecting_for_user(
        self, channel: str, channel_user_id: str
    ) -> BurstBuffer | None:
        for buf in self._state.buffers:
            if (
                buf.channel == channel
                and buf.channel_user_id == channel_user_id
                and buf.status == "collecting"
            ):
                return buf
        return None

    async def create_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        self._state.buffers.append(buffer)
        return buffer

    async def update_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        for idx, existing in enumerate(self._state.buffers):
            if existing.burst_id == buffer.burst_id:
                self._state.buffers[idx] = buffer
                return buffer
        self._state.buffers.append(buffer)
        return buffer

    async def add_item(self, item: BurstItem) -> BurstItem:
        self._state.items.append(item)
        return item

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0

    async def claim_pending_voice_items(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[BurstItem]:
        eligible = [
            it
            for it in self._state.items
            if it.media_fetch_status == "pending"
            and (it.fetch_locked_until is None or it.fetch_locked_until <= now)
        ]
        eligible.sort(key=lambda it: it.arrived_at)
        claimed = eligible[:limit]
        for it in claimed:
            it.fetch_locked_until = lease_until
        return claimed

    async def update_item_media_fetch(
        self,
        item_id: str,
        *,
        status: str,
        audio_media_id: str | None,
        fetch_locked_until: datetime | None,
    ) -> None:
        for it in self._state.items:
            if it.id == item_id:
                it.media_fetch_status = status
                it.audio_media_id = audio_media_id
                it.fetch_locked_until = fetch_locked_until
                return

    async def get_buffer_with_items(
        self, burst_id: str
    ) -> tuple[BurstBuffer | None, list[BurstItem]]:
        buf = next((b for b in self._state.buffers if b.burst_id == burst_id), None)
        if buf is None:
            return None, []
        items = sorted(
            (it for it in self._state.items if it.burst_id == burst_id),
            key=lambda it: it.item_index,
        )
        return buf, items

    async def has_pending_voice_items(self, burst_id: str) -> bool:
        return any(
            it.burst_id == burst_id and it.media_fetch_status == "pending"
            for it in self._state.items
        )

    async def claim_due_bursts(
        self,
        *,
        now: datetime,
        stt_lease_until: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[tuple[BurstBuffer, list[BurstItem]]]:
        stale_cutoff = now - timedelta(seconds=stuck_timeout_sec)
        eligible: list[BurstBuffer] = []
        for buf in self._state.buffers:
            has_pending = any(
                it.burst_id == buf.burst_id and it.media_fetch_status == "pending"
                for it in self._state.items
            )
            is_collecting_due = (
                buf.status == "collecting" and buf.run_at <= now and not has_pending
            )
            is_stale_transcribing = (
                buf.status == "transcribing"
                and buf.locked_until is not None
                and buf.locked_until <= now
                and buf.stt_started_at is not None
                and buf.stt_started_at > stale_cutoff
            )
            if is_collecting_due or is_stale_transcribing:
                eligible.append(buf)
        eligible.sort(key=lambda b: b.run_at)
        results: list[tuple[BurstBuffer, list[BurstItem]]] = []
        for buf in eligible[:limit]:
            items = sorted(
                (it for it in self._state.items if it.burst_id == buf.burst_id),
                key=lambda it: it.item_index,
            )
            has_failed = any(it.media_fetch_status == "failed" for it in items)
            if buf.status == "collecting" and not has_failed and buf.voice_count > 0:
                buf.status = "transcribing"
                buf.stt_started_at = now
                buf.locked_until = stt_lease_until
                buf.updated_at = now
            elif buf.status == "transcribing":
                buf.locked_until = stt_lease_until
                buf.updated_at = now
            results.append((buf, items))
        return results

    async def claim_stuck_transcribing_bursts(
        self,
        *,
        now: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[BurstBuffer]:
        cutoff = now - timedelta(seconds=stuck_timeout_sec)
        eligible = [
            b
            for b in self._state.buffers
            if b.status == "transcribing"
            and b.stt_started_at is not None
            and b.stt_started_at <= cutoff
        ]
        eligible.sort(key=lambda b: b.stt_started_at or now)
        claimed = eligible[:limit]
        for buf in claimed:
            buf.status = "failed"
            buf.failure_reason = "stuck_voice_timeout"
            buf.locked_until = None
            buf.updated_at = now
        return claimed

    async def update_item_transcript(
        self,
        item_id: str,
        *,
        text: str,
        detected_language: str | None,
        audio_duration_sec: float | None,
    ) -> None:
        for it in self._state.items:
            if it.id == item_id:
                it.text = text
                it.detected_language = detected_language
                it.audio_duration_sec = audio_duration_sec
                return


class _FakeOutboxRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def enqueue(self, event: Any) -> Any:
        entry = FakeOutboxEntry(
            event_id=event.event_id,
            event_type=event.event_type,
            target_path=event.target_path,
            payload_json=event.payload_json,
            trace_id=event.trace_id,
            turn_id=event.turn_id,
            status=event.status,
            attempts=event.attempts,
            run_at=event.run_at,
            locked_until=event.locked_until,
            last_error=event.last_error,
            created_at=event.created_at,
        )
        self._state.outbox.append(entry)
        return entry

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[FakeOutboxEntry]:
        eligible = [
            e
            for e in self._state.outbox
            if e.status == "pending"
            and (e.run_at is None or e.run_at <= now)
            and (e.locked_until is None or e.locked_until <= now)
        ]
        claimed = eligible[:limit]
        for e in claimed:
            e.locked_until = lease_until
        return claimed

    async def mark_delivered(self, event_id: str) -> None:
        for e in self._state.outbox:
            if e.event_id == event_id:
                e.status = "delivered"
                e.locked_until = None
                return

    async def mark_retry(
        self,
        event_id: str,
        *,
        attempts: int,
        run_at: datetime,
        last_error: str,
    ) -> None:
        for e in self._state.outbox:
            if e.event_id == event_id:
                e.status = "pending"
                e.attempts = attempts
                e.run_at = run_at
                e.locked_until = None
                e.last_error = last_error
                return

    async def mark_dead_letter(
        self,
        event_id: str,
        *,
        attempts: int,
        last_error: str,
    ) -> None:
        for e in self._state.outbox:
            if e.event_id == event_id:
                e.status = "dead_letter"
                e.attempts = attempts
                e.locked_until = None
                e.last_error = last_error
                return

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for e in self._state.outbox:
            counts[e.status] = counts.get(e.status, 0) + 1
        return counts

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeOutboundRepoStub:
    async def try_reserve_pending(self, record: Any) -> bool:
        _ = record
        return True

    async def get_by_idempotency_key(self, idempotency_key: str) -> Any:
        _ = idempotency_key
        return None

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
        _ = (
            message_id,
            status,
            provider_message_id,
            used_text_fallback,
            failure_reason,
            response_json,
            updated_at,
        )

    async def get_by_provider_message_id(
        self, channel: str, provider_message_id: str
    ) -> Any:
        _ = (channel, provider_message_id)
        return None

    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None:
        _ = (message_id, status, failure_reason, updated_at)

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _FakeCooldownRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def get_last_sent_at(
        self, channel: str, channel_user_id: str, notice_category: str
    ) -> datetime | None:
        return self._state.cooldowns.get((channel, channel_user_id, notice_category))

    async def upsert_last_sent_at(
        self,
        channel: str,
        channel_user_id: str,
        notice_category: str,
        last_sent_at: datetime,
    ) -> None:
        self._state.cooldowns[(channel, channel_user_id, notice_category)] = (
            last_sent_at
        )


class _FakeConfigRepo:
    def __init__(self, state: FakeGatewayState) -> None:
        self._state = state

    async def get_all(self) -> dict[str, Any]:
        return dict(self._state.config)

    async def set_many(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]:
        _ = updated_by
        self._state.config.update(updates)
        return dict(self._state.config)


class FakeGatewayUnitOfWork:
    def __init__(self, state: FakeGatewayState) -> None:
        self.blocklist = _FakeBlocklistRepo(state)
        self.allowlist = _FakeAllowlistRepo(state)
        self.sessions = _FakeSessionRepo(state)
        self.dedup = _FakeDedupRepo(state)
        self.bursts = _FakeBurstRepo(state)
        self.outbound = _FakeOutboundRepoStub()
        self.outbox = _FakeOutboxRepo(state)
        self.cooldowns = _FakeCooldownRepo(state)
        self.config = _FakeConfigRepo(state)
        self.state = state

    async def __aenter__(self) -> FakeGatewayUnitOfWork:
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

    async def rollback(self) -> None:
        return None


def _wa_webhook(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _wa_text(sender: str, msg_id: str, body: str, now: datetime) -> dict[str, Any]:
    return _wa_webhook(
        {
            "from": sender,
            "id": msg_id,
            "timestamp": str(int(now.timestamp())),
            "type": "text",
            "text": {"body": body},
        }
    )


def _wa_voice(sender: str, msg_id: str, media_id: str, now: datetime) -> dict[str, Any]:
    return _wa_webhook(
        {
            "from": sender,
            "id": msg_id,
            "timestamp": str(int(now.timestamp())),
            "type": "audio",
            "audio": {
                "id": media_id,
                "mime_type": "audio/ogg; codecs=opus",
                "voice": True,
            },
        }
    )


@pytest.mark.asyncio
async def test_4_1b_01_oversized_text_sends_notice_and_drops() -> None:
    """4.1b-01: 3,001-char text sends notice_text_too_long & drops item."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    await use_case.execute(
        "whatsapp", _wa_text("919876543210", "wamid.len1", "a" * 3001, now)
    )

    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_text_too_long"])
    ]
    assert state.cooldowns[("whatsapp", "919876543210", "text_too_long")] == now
    assert state.items == []
    assert state.outbox == []


@pytest.mark.asyncio
async def test_4_1b_02_exact_text_limit_accepted_and_oversized_cooldown() -> None:
    """4.1b-02: 3,000-char accepted; repeat 3,001-char within 5m suppresses notice."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    t0 = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    current = [t0]
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: current[0],
    )

    await use_case.execute(
        "whatsapp", _wa_text("911111111111", "wamid.ok3k", "b" * 3000, t0)
    )
    assert len(state.items) == 1
    assert adapter.sent_texts == []

    await use_case.execute(
        "whatsapp", _wa_text("912222222222", "wamid.big1", "c" * 3001, t0)
    )
    current[0] = t0 + timedelta(seconds=120)
    await use_case.execute(
        "whatsapp", _wa_text("912222222222", "wamid.big2", "d" * 3001, current[0])
    )
    assert len(adapter.sent_texts) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("msg_type", ["image", "document", "video", "location"])
async def test_4_1b_03_unsupported_media_sends_rate_limited_notice(
    msg_type: str,
) -> None:
    """4.1b-03: image/document/video/location trigger unsupported_media notice."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    t0 = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: t0,
    )

    payload = _wa_webhook(
        {
            "from": "919876543210",
            "id": f"wamid.unsup.{msg_type}",
            "timestamp": str(int(t0.timestamp())),
            "type": msg_type,
            msg_type: {"id": "media_x"}
            if msg_type != "location"
            else {"latitude": 28.6},
        }
    )
    await use_case.execute("whatsapp", payload)
    await use_case.execute(
        "whatsapp",
        _wa_webhook(
            {
                "from": "919876543210",
                "id": f"wamid.unsup2.{msg_type}",
                "timestamp": str(int(t0.timestamp())),
                "type": msg_type,
                msg_type: {"id": "media_y"}
                if msg_type != "location"
                else {"latitude": 28.6},
            }
        ),
    )

    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_unsupported_media"])
    ]
    assert state.cooldowns[("whatsapp", "919876543210", "unsupported_media")] == t0
    assert state.items == []


@pytest.mark.asyncio
@pytest.mark.parametrize("msg_type", ["sticker", "reaction"])
async def test_4_1b_04_sticker_and_reaction_silently_ignored(msg_type: str) -> None:
    """4.1b-04: sticker and reaction are silently ignored with no notice or item."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    result = await use_case.execute(
        "whatsapp",
        _wa_webhook(
            {
                "from": "919876543210",
                "id": f"wamid.ign.{msg_type}",
                "timestamp": str(int(now.timestamp())),
                "type": msg_type,
                msg_type: {"id": "x"},
            }
        ),
    )

    assert result["status"] == "Success"
    assert adapter.sent_texts == []
    assert state.items == []


@pytest.mark.asyncio
async def test_4_1b_05_interactive_replies_parsed_deterministically() -> None:
    """4.1b-05: button_reply, list_reply, nfm_reply (with/without body) mapped."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    cases = [
        (
            "wamid.int.btn",
            {
                "type": "button_reply",
                "button_reply": {"id": "btn_yes", "title": "Yes, continue"},
            },
            "Yes, continue",
            {"reply_type": "button_reply", "id": "btn_yes", "title": "Yes, continue"},
        ),
        (
            "wamid.int.lst",
            {
                "type": "list_reply",
                "list_reply": {
                    "id": "row_1",
                    "title": "Career",
                    "description": "Job & growth",
                },
            },
            "Career",
            {
                "reply_type": "list_reply",
                "id": "row_1",
                "title": "Career",
                "description": "Job & growth",
            },
        ),
        (
            "wamid.int.flow1",
            {
                "type": "nfm_reply",
                "nfm_reply": {
                    "name": "birth_form",
                    "body": "Form submitted",
                    "response_json": '{"dob":"1995-05-05"}',
                },
            },
            "Form submitted",
            {
                "reply_type": "flow_response",
                "response_json": {"dob": "1995-05-05"},
            },
        ),
        (
            "wamid.int.flow2",
            {
                "type": "nfm_reply",
                "nfm_reply": {
                    "name": "birth_form",
                    "body": "",
                    "response_json": '{"b":2,"a":1}',
                },
            },
            "birth_form",
            {
                "reply_type": "flow_response",
                "response_json": {"a": 1, "b": 2},
            },
        ),
    ]

    for idx, (msg_id, interactive, expected_text, expected_json) in enumerate(cases):
        await use_case.execute(
            "whatsapp",
            _wa_webhook(
                {
                    "from": f"91987654321{idx}",
                    "id": msg_id,
                    "timestamp": str(int(now.timestamp())),
                    "type": "interactive",
                    "interactive": interactive,
                }
            ),
        )
        item = state.items[idx]
        assert item.original_modality == "interactive"
        assert item.text == expected_text
        assert item.interactive_reply_json == expected_json


@pytest.mark.asyncio
async def test_4_1b_06_duplicate_wamid_silently_ignored() -> None:
    """4.1b-06: Second delivery of wamid.dup1 is deduplicated; only 1 item exists."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    payload = _wa_text("919876543210", "wamid.dup1", "Hello", now)
    await use_case.execute("whatsapp", payload)
    await use_case.execute("whatsapp", payload)

    assert len(state.items) == 1
    assert len(state.dedup) == 1


def test_4_1b_07_compute_burst_run_at_all_rules() -> None:
    """4.1b-07: Quiet wait 6/12/18/34s, interactive, 5th item, 60s cap, disabled."""
    t0 = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    cfg = dict(DEFAULT_SERVICE_CONFIG)

    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=1,
        voice_count=0,
        latest_modality="text",
        latest_text="this message has five words",
        first_item_at=t0,
        now=t0,
        config=cfg,
    ) == t0 + timedelta(seconds=6)
    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=1,
        voice_count=0,
        latest_modality="text",
        latest_text="hi there",
        first_item_at=t0,
        now=t0,
        config=cfg,
    ) == t0 + timedelta(seconds=12)
    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=1,
        voice_count=1,
        latest_modality="voice",
        latest_text=None,
        first_item_at=t0,
        now=t0,
        config=cfg,
    ) == t0 + timedelta(seconds=18)
    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=2,
        voice_count=2,
        latest_modality="voice",
        latest_text=None,
        first_item_at=t0,
        now=t0,
        config=cfg,
    ) == t0 + timedelta(seconds=34)
    assert (
        compute_burst_run_at(
            burst_enabled=True,
            item_count=1,
            voice_count=0,
            latest_modality="interactive",
            latest_text="Yes",
            first_item_at=t0,
            now=t0,
            config=cfg,
        )
        == t0
    )
    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=2,
        voice_count=0,
        latest_modality="interactive",
        latest_text="Yes",
        first_item_at=t0,
        now=t0,
        config=cfg,
    ) == t0 + timedelta(seconds=6)
    assert (
        compute_burst_run_at(
            burst_enabled=True,
            item_count=5,
            voice_count=0,
            latest_modality="text",
            latest_text="fifth message here",
            first_item_at=t0,
            now=t0,
            config=cfg,
        )
        == t0
    )
    assert compute_burst_run_at(
        burst_enabled=True,
        item_count=2,
        voice_count=2,
        latest_modality="voice",
        latest_text=None,
        first_item_at=t0,
        now=t0 + timedelta(seconds=50),
        config=cfg,
    ) == t0 + timedelta(seconds=60)
    assert (
        compute_burst_run_at(
            burst_enabled=False,
            item_count=1,
            voice_count=0,
            latest_modality="text",
            latest_text="hello world today here",
            first_item_at=t0,
            now=t0,
            config=cfg,
        )
        == t0
    )


@pytest.mark.asyncio
async def test_4_1b_08_async_voice_media_relay_succeeds() -> None:
    """4.1b-08: Voice worker resolves media URL and stores via media-storage."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    media_client = FakeMediaStorageClient(
        MediaStoreResult(status="Success", media_id="med_123")
    )
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_1",
        turn_id="trn_1",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=1,
        voice_count=1,
        first_item_at=now,
        last_item_at=now,
        run_at=now + timedelta(seconds=18),
        trace_id="trc_1",
    )
    state.buffers.append(buf)
    state.items.append(
        BurstItem(
            id="bit_1",
            burst_id="brs_1",
            item_index=0,
            provider_message_id="wamid.voice.1",
            original_modality="voice",
            arrived_at=now,
            provider_media_id="wa_med_1",
            media_fetch_status="pending",
        )
    )

    use_case = FetchVoiceMediaUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        media_client,
        clock=lambda: now,
    )
    count = await use_case.execute_once()

    assert count == 1
    assert len(media_client.calls) == 1
    call = media_client.calls[0]
    assert call["category"] == "user_voice_notes"
    assert call["idempotency_key"] == "whatsapp-voice:wamid.voice.1"
    item = state.items[0]
    assert item.audio_media_id == "med_123"
    assert item.media_fetch_status == "stored"
    assert item.fetch_locked_until is None


@pytest.mark.asyncio
async def test_4_1b_09_voice_store_error_fails_entire_burst_and_alerts() -> None:
    """4.1b-09: Storage Unavailable fails item & parent burst, sends notice & alert."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    alerts = FakeAlertSink()
    media_client = FakeMediaStorageClient(
        MediaStoreResult(
            status="Storage Unavailable",
            error_code="Storage Unavailable",
            error_message="disk full",
        )
    )
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_fail_store",
        turn_id="trn_fail_store",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=2,
        voice_count=1,
        first_item_at=now,
        last_item_at=now,
        run_at=now,
        trace_id="trc_fail_store",
    )
    state.buffers.append(buf)
    state.items.extend(
        [
            BurstItem(
                id="bit_t1",
                burst_id=buf.burst_id,
                item_index=0,
                provider_message_id="wamid.t1",
                original_modality="text",
                text="Text 1",
                arrived_at=now,
            ),
            BurstItem(
                id="bit_v1",
                burst_id=buf.burst_id,
                item_index=1,
                provider_message_id="wamid.v1",
                original_modality="voice",
                provider_media_id="wa_med_fail",
                media_fetch_status="pending",
                arrived_at=now,
            ),
        ]
    )

    use_case = FetchVoiceMediaUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        media_client,
        alerts,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert state.items[1].media_fetch_status == "failed"
    assert state.buffers[0].status == "failed"
    assert state.buffers[0].failure_reason == "voice_store_error"
    assert state.outbox == []
    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_voice_store_error"])
    ]
    assert any(
        a.severity == "error" and a.category == "media_storage_inbound_error"
        for a in alerts.alerts
    )


@pytest.mark.asyncio
async def test_4_1b_10_flush_mixed_burst_transcribes_and_enqueues_ordered_turn() -> (
    None
):
    """4.1b-10: Due burst with Text + Voice + Text settles into ordered outbox turn."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    stt = FakeVoiceSpeechClient()
    now = datetime(2026, 12, 27, 10, 1, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_mix",
        turn_id="trn_mix",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=3,
        voice_count=1,
        first_item_at=now - timedelta(seconds=20),
        last_item_at=now - timedelta(seconds=18),
        run_at=now,
        trace_id="trc_mix",
    )
    state.buffers.append(buf)
    state.items.extend(
        [
            BurstItem(
                id="bit_0",
                burst_id=buf.burst_id,
                item_index=0,
                provider_message_id="wamid.0",
                original_modality="text",
                text="Text 1",
                arrived_at=now - timedelta(seconds=20),
            ),
            BurstItem(
                id="bit_1",
                burst_id=buf.burst_id,
                item_index=1,
                provider_message_id="wamid.1",
                original_modality="voice",
                audio_media_id="med_123",
                media_fetch_status="stored",
                arrived_at=now - timedelta(seconds=19),
            ),
            BurstItem(
                id="bit_2",
                burst_id=buf.burst_id,
                item_index=2,
                provider_message_id="wamid.2",
                original_modality="text",
                text="Text 2",
                arrived_at=now - timedelta(seconds=18),
            ),
        ]
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert state.buffers[0].status == "completed"
    assert len(stt.calls) == 1
    assert stt.calls[0]["turn_id"] == "trn_mix"
    assert stt.calls[0]["part_index"] == 1
    assert state.items[1].text == "Meri shaadi kab hogi"
    assert state.items[1].detected_language == "hinglish"
    assert state.items[1].audio_duration_sec == 5.2

    assert len(state.outbox) == 1
    out = state.outbox[0]
    assert out.event_type == "user.turn.received"
    assert out.target_path == "/v1/turns"
    payload = out.payload_json["payload"]
    assert payload["is_burst_combined"] is True
    assert [it["item_index"] for it in payload["items"]] == [0, 1, 2]
    assert payload["items"][1]["text"] == "Meri shaadi kab hogi"


@pytest.mark.asyncio
async def test_4_1b_11_parallel_stt_executes_concurrently() -> None:
    """4.1b-11: Two voice items run STT concurrently via asyncio.gather."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    stt = FakeVoiceSpeechClient(delay_sec=0.05)
    now = datetime(2026, 12, 27, 10, 1, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_par",
        turn_id="trn_par",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=2,
        voice_count=2,
        first_item_at=now - timedelta(seconds=34),
        last_item_at=now - timedelta(seconds=34),
        run_at=now,
        trace_id="trc_par",
    )
    state.buffers.append(buf)
    state.items.extend(
        [
            BurstItem(
                id="bit_p0",
                burst_id=buf.burst_id,
                item_index=0,
                provider_message_id="wamid.p0",
                original_modality="voice",
                audio_media_id="med_p0",
                media_fetch_status="stored",
                arrived_at=now,
            ),
            BurstItem(
                id="bit_p1",
                burst_id=buf.burst_id,
                item_index=1,
                provider_message_id="wamid.p1",
                original_modality="voice",
                audio_media_id="med_p1",
                media_fetch_status="stored",
                arrived_at=now,
            ),
        ]
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert stt.max_in_flight == 2
    assert {c["part_index"] for c in stt.calls} == {0, 1}
    assert all(c["turn_id"] == "trn_par" for c in stt.calls)
    assert len(state.outbox) == 1


@pytest.mark.asyncio
async def test_4_1b_12_text_only_burst_skips_stt() -> None:
    """4.1b-12: Text-only burst skips voice-speech and enqueues single turn."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    stt = FakeVoiceSpeechClient()
    now = datetime(2026, 12, 27, 10, 1, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_txt",
        turn_id="trn_txt",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=1,
        voice_count=0,
        first_item_at=now - timedelta(seconds=6),
        last_item_at=now - timedelta(seconds=6),
        run_at=now,
        trace_id="trc_txt",
    )
    state.buffers.append(buf)
    state.items.append(
        BurstItem(
            id="bit_t0",
            burst_id=buf.burst_id,
            item_index=0,
            provider_message_id="wamid.t0",
            original_modality="text",
            text="Namaste",
            arrived_at=now,
        )
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert stt.calls == []
    assert state.buffers[0].status == "completed"
    assert len(state.outbox) == 1
    assert state.outbox[0].payload_json["payload"]["is_burst_combined"] is False


@pytest.mark.asyncio
async def test_4_1b_13_stt_needs_clarification_no_alert() -> None:
    """4.1b-13: Needs Clarification fails burst, sends notice, no alert."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    alerts = FakeAlertSink()
    stt = FakeVoiceSpeechClient(
        default_result=SttResult(
            status="Needs Clarification",
            error_code="Needs Clarification",
            error_message="audio silent",
        )
    )
    now = datetime(2026, 12, 27, 10, 1, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_clar",
        turn_id="trn_clar",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=1,
        voice_count=1,
        first_item_at=now,
        last_item_at=now,
        run_at=now,
        trace_id="trc_clar",
    )
    state.buffers.append(buf)
    state.items.append(
        BurstItem(
            id="bit_c0",
            burst_id=buf.burst_id,
            item_index=0,
            provider_message_id="wamid.c0",
            original_modality="voice",
            audio_media_id="med_c0",
            media_fetch_status="stored",
            arrived_at=now,
        )
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        alerts,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert state.buffers[0].status == "failed"
    assert state.outbox == []
    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_voice_stt_error"])
    ]
    assert not any(a.category == "stt_failed" for a in alerts.alerts)


@pytest.mark.asyncio
async def test_4_1b_14_partial_stt_provider_failure_fails_whole_burst_and_alerts() -> (
    None
):
    """4.1b-14: One STT failure fails entire burst, no partial forward, emits alert."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    alerts = FakeAlertSink()
    stt = FakeVoiceSpeechClient(
        results_by_media_id={
            "med_ok": SttResult(
                status="Success",
                transcript="Hello",
                detected_language="english",
                audio_duration_sec=2.0,
            ),
            "med_bad": SttResult(
                status="Provider Failed / Retry Exhausted",
                error_code="Provider Failed / Retry Exhausted",
                error_message="providers down",
            ),
        }
    )
    now = datetime(2026, 12, 27, 10, 1, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_pfail",
        turn_id="trn_pfail",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="collecting",
        item_count=2,
        voice_count=2,
        first_item_at=now,
        last_item_at=now,
        run_at=now,
        trace_id="trc_pfail",
    )
    state.buffers.append(buf)
    state.items.extend(
        [
            BurstItem(
                id="bit_pf0",
                burst_id=buf.burst_id,
                item_index=0,
                provider_message_id="wamid.pf0",
                original_modality="voice",
                audio_media_id="med_ok",
                media_fetch_status="stored",
                arrived_at=now,
            ),
            BurstItem(
                id="bit_pf1",
                burst_id=buf.burst_id,
                item_index=1,
                provider_message_id="wamid.pf1",
                original_modality="voice",
                audio_media_id="med_bad",
                media_fetch_status="stored",
                arrived_at=now,
            ),
        ]
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        alerts,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert state.buffers[0].status == "failed"
    assert state.outbox == []
    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_voice_stt_error"])
    ]
    assert any(
        a.severity == "error" and a.category == "stt_failed" for a in alerts.alerts
    )


@pytest.mark.asyncio
async def test_4_1b_15_stuck_voice_sweep_marks_failed_and_warns() -> None:
    """4.1b-15: Transcribing burst older than 360s marked failed with warning alert."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    alerts = FakeAlertSink()
    stt = FakeVoiceSpeechClient()
    now = datetime(2026, 12, 27, 10, 10, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_stuck",
        turn_id="trn_stuck",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="transcribing",
        item_count=1,
        voice_count=1,
        first_item_at=now - timedelta(seconds=420),
        last_item_at=now - timedelta(seconds=400),
        run_at=now - timedelta(seconds=380),
        stt_started_at=now - timedelta(seconds=361),
        locked_until=now - timedelta(seconds=150),
        trace_id="trc_stuck",
    )
    state.buffers.append(buf)

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        alerts,
        clock=lambda: now,
    )
    swept = await use_case.sweep_stuck_voice()

    assert swept == 1
    assert state.buffers[0].status == "failed"
    assert state.buffers[0].failure_reason == "stuck_voice_timeout"
    assert adapter.sent_texts == [
        ("919876543210", DEFAULT_SERVICE_CONFIG["notice_voice_stt_error"])
    ]
    assert any(
        a.severity == "warning" and a.category == "stuck_voice_timeout"
        for a in alerts.alerts
    )


@pytest.mark.asyncio
async def test_4_1b_16_restart_recovery_reclaims_stale_transcribing_burst() -> None:
    """4.1b-16: Stale transcribing burst calls STT only for items where text is None."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    stt = FakeVoiceSpeechClient()
    now = datetime(2026, 12, 27, 10, 5, 0, tzinfo=UTC)
    buf = BurstBuffer(
        burst_id="brs_stale",
        turn_id="trn_stale",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="transcribing",
        item_count=2,
        voice_count=2,
        first_item_at=now - timedelta(seconds=180),
        last_item_at=now - timedelta(seconds=150),
        run_at=now - timedelta(seconds=120),
        stt_started_at=now - timedelta(seconds=100),
        locked_until=now - timedelta(seconds=1),
        trace_id="trc_stale",
    )
    state.buffers.append(buf)
    state.items.extend(
        [
            BurstItem(
                id="bit_s0",
                burst_id=buf.burst_id,
                item_index=0,
                provider_message_id="wamid.s0",
                original_modality="voice",
                audio_media_id="med_s0",
                media_fetch_status="stored",
                text="Already transcribed",
                detected_language="english",
                audio_duration_sec=3.0,
                arrived_at=now,
            ),
            BurstItem(
                id="bit_s1",
                burst_id=buf.burst_id,
                item_index=1,
                provider_message_id="wamid.s1",
                original_modality="voice",
                audio_media_id="med_s1",
                media_fetch_status="stored",
                text=None,
                arrived_at=now,
            ),
        ]
    )

    use_case = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
    )
    await use_case.execute_once()

    assert [c["audio_media_id"] for c in stt.calls] == ["med_s1"]
    assert state.buffers[0].status == "completed"
    assert len(state.outbox) == 1


@pytest.mark.asyncio
async def test_4_1b_17_dispatch_outbox_outcomes_and_dead_letter() -> None:
    """4.1b-17: Outbox handles 200, 400 DL, 503 backoff & attempt-10 DL."""
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    state = FakeGatewayState()
    alerts = FakeAlertSink()
    state.outbox.extend(
        [
            FakeOutboxEntry(
                event_id="evt_ok",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={"event_id": "evt_ok"},
                trace_id="trc_1",
                turn_id="trn_1",
                run_at=now,
            ),
            FakeOutboxEntry(
                event_id="evt_perm",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={"event_id": "evt_perm"},
                trace_id="trc_2",
                turn_id="trn_2",
                run_at=now,
            ),
            FakeOutboxEntry(
                event_id="evt_retry",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={"event_id": "evt_retry"},
                trace_id="trc_3",
                turn_id="trn_3",
                attempts=0,
                run_at=now,
            ),
            FakeOutboxEntry(
                event_id="evt_dl",
                event_type="user.turn.received",
                target_path="/v1/turns",
                payload_json={"event_id": "evt_dl"},
                trace_id="trc_4",
                turn_id="trn_4",
                attempts=9,
                run_at=now,
            ),
        ]
    )
    brain = FakeBrainClient(
        results=[
            BrainDeliveryResult(status_code=200, ok=True),
            BrainDeliveryResult(
                status_code=400, ok=False, permanent_error=True, error_message="bad"
            ),
            BrainDeliveryResult(status_code=503, ok=False, error_message="down"),
            BrainDeliveryResult(status_code=503, ok=False, error_message="down"),
        ]
    )
    use_case = DispatchOutboxUseCase(
        lambda: FakeGatewayUnitOfWork(state), brain, alerts, clock=lambda: now
    )
    await use_case.execute_once()

    by_id = {e.event_id: e for e in state.outbox}
    assert by_id["evt_ok"].status == "delivered"
    assert by_id["evt_perm"].status == "dead_letter"
    assert by_id["evt_retry"].status == "pending"
    assert by_id["evt_retry"].attempts == 1
    assert by_id["evt_retry"].run_at == now + timedelta(seconds=2)
    assert by_id["evt_dl"].status == "dead_letter"
    assert by_id["evt_dl"].attempts == 10
    dl_alerts = [
        a
        for a in alerts.alerts
        if a.severity == "critical" and a.category == "brain_callback_dead_letter"
    ]
    assert len(dl_alerts) == 2


@pytest.mark.asyncio
async def test_4_1b_18_pii_redacted_in_ingest_and_flush_logs() -> None:
    """4.1b-18: Logs exclude raw text/transcript/token; keep masked ID."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter(app_secret="secret-token-xyz")
    stt = FakeVoiceSpeechClient(
        default_result=SttResult(
            status="Success",
            transcript="Meri shaadi kab hogi secret transcript",
            detected_language="hinglish",
            audio_duration_sec=4.0,
        )
    )
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    ingest = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )
    flush = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
    )

    secret_text = "My secret birth detail 1994-01-01"
    with structlog.testing.capture_logs() as captured:
        await ingest.execute(
            "whatsapp", _wa_text("+919876543210", "wamid.pii", secret_text, now)
        )
        state.buffers[0].run_at = now
        state.items.append(
            BurstItem(
                id="bit_pv",
                burst_id=state.buffers[0].burst_id,
                item_index=1,
                provider_message_id="wamid.pv",
                original_modality="voice",
                audio_media_id="med_pv",
                media_fetch_status="stored",
                arrived_at=now,
            )
        )
        state.buffers[0].item_count = 2
        state.buffers[0].voice_count = 1
        await flush.execute_once()

    serialized = json.dumps(captured, default=str)
    assert secret_text not in serialized
    assert "Meri shaadi kab hogi secret transcript" not in serialized
    assert "secret-token-xyz" not in serialized
    assert "919876543210" not in serialized
    assert "3210" in serialized
