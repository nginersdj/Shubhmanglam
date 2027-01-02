"""Shared fakes, adapters, and deterministic snapshot helpers for CHG-004."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    OutboundMessage,
    OutboxEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.errors import (
    WebhookChallengeUnsupportedError,
)
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)
from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG, format_utc_iso
from messaging_gateway.ports.clients import (
    BrainDeliveryResult,
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
    SttResult,
)
from messaging_gateway.settings import GatewaySettings
from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry
from shared.ids import generate_id

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
BASE_NOW = datetime(2027, 1, 2, 10, 0, 0, tzinfo=UTC)

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_golden_fixed",
    "X-Turn-Id": "trn_golden_fixed",
}

ADMIN_HEADERS = {
    "X-Admin-Api-Key": "admin-secret",
    "X-Operator-Id": "ops_golden",
    "X-Trace-Id": "trc_golden_admin",
}

_GENERATED_ID_RE = re.compile(
    r"^(msg|trn|brs|bit|evt|trc|blk|alw)_[0-9a-f]{8}-[0-9a-f]{4}-"
    r"[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


def sign_whatsapp(raw_body: bytes, secret: str = "app-secret") -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_test_settings(*, default_channel: str = "whatsapp") -> GatewaySettings:
    return GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:1/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
        default_channel=default_channel,
    )


class SnapshotNormalizer:
    """Replace generated UUIDv7 IDs and datetimes with deterministic tokens."""

    def __init__(self, *, base_now: datetime = BASE_NOW) -> None:
        self._base_now = base_now
        self._id_map: dict[str, str] = {}
        self._counters: dict[str, int] = {}

    def normalize(self, value: Any) -> Any:
        if isinstance(value, datetime):
            return self._normalize_datetime(value)
        if isinstance(value, bytes):
            return {"__bytes_utf8__": value.decode("utf-8", errors="replace")}
        if isinstance(value, str):
            return self._normalize_str(value)
        if isinstance(value, dict):
            return {str(k): self.normalize(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self.normalize(item) for item in value]
        return value

    def _normalize_datetime(self, dt: datetime) -> str:
        delta = (dt - self._base_now).total_seconds()
        if delta == 0:
            return "<TS+0s>"
        if delta.is_integer():
            return f"<TS{int(delta):+d}s>"
        return f"<TS{delta:+.3f}s>"

    def _normalize_str(self, raw: str) -> str:
        match = _GENERATED_ID_RE.match(raw)
        if not match:
            return raw
        if raw not in self._id_map:
            prefix = match.group(1).upper()
            count = self._counters.get(prefix, 0) + 1
            self._counters[prefix] = count
            self._id_map[raw] = f"<{prefix}_{count}>"
        return self._id_map[raw]


def assert_golden(name: str, payload: Any) -> None:
    """Assert normalized payload matches golden JSON (write only when recording)."""
    normalized = SnapshotNormalizer().normalize(payload)
    rendered = json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    target = GOLDEN_DIR / f"{name}.json"
    if os.environ.get("RECORD_GOLDEN") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        return
    expected = target.read_text(encoding="utf-8")
    assert rendered == expected, f"Golden mismatch for {name}:\n{rendered}"


def serialize_buffer(
    buf: BurstBuffer, *, base_now: datetime = BASE_NOW
) -> dict[str, Any]:
    return {
        "burst_id": buf.burst_id,
        "turn_id": buf.turn_id,
        "channel": buf.channel,
        "channel_user_id": buf.channel_user_id,
        "status": buf.status,
        "item_count": buf.item_count,
        "voice_count": buf.voice_count,
        "run_at_delta_sec": (buf.run_at - base_now).total_seconds(),
        "failure_reason": buf.failure_reason,
        "locked_until": buf.locked_until,
        "trace_id": buf.trace_id,
    }


def serialize_item(item: BurstItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "burst_id": item.burst_id,
        "item_index": item.item_index,
        "provider_message_id": item.provider_message_id,
        "original_modality": item.original_modality,
        "text": item.text,
        "provider_media_id": item.provider_media_id,
        "audio_media_id": item.audio_media_id,
        "media_fetch_status": item.media_fetch_status,
        "detected_language": item.detected_language,
        "audio_duration_sec": item.audio_duration_sec,
        "interactive_reply_json": item.interactive_reply_json,
        "fetch_locked_until": item.fetch_locked_until,
    }


def serialize_outbox(
    ev: OutboxEvent, *, base_now: datetime = BASE_NOW
) -> dict[str, Any]:
    return {
        "event_id": ev.event_id,
        "event_type": ev.event_type,
        "target_path": ev.target_path,
        "status": ev.status,
        "attempts": ev.attempts,
        "last_error": ev.last_error,
        "trace_id": ev.trace_id,
        "turn_id": ev.turn_id,
        "run_at_delta_sec": (
            (ev.run_at - base_now).total_seconds() if ev.run_at is not None else None
        ),
        "payload_json": ev.payload_json,
    }


def serialize_alert(alert: AlertPayload) -> dict[str, Any]:
    return {
        "service": alert.service,
        "severity": alert.severity,
        "category": alert.category,
        "message": alert.message,
        "context": dict(alert.context),
    }


class GoldenClock:
    """Mutable deterministic clock for snapshot tests."""

    def __init__(self, current: datetime = BASE_NOW) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current


class GoldenGatewayState:
    """Complete in-memory state matching GatewayUnitOfWork & WorkerGatewayUnitOfWork."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.blocklist: dict[str, BlocklistEntry] = {}
        self.allowlist: dict[str, AllowlistEntry] = {}
        self.sessions: dict[tuple[str, str], ChannelSessionState] = {}
        self.dedup: set[tuple[str, str]] = set()
        self.buffers: list[BurstBuffer] = []
        self.items: list[BurstItem] = []
        self.outbound: dict[str, OutboundMessage] = {}
        self.outbox: list[OutboxEvent] = []
        self.cooldowns: dict[tuple[str, str, str], datetime] = {}
        self.config: dict[str, Any] = dict(DEFAULT_SERVICE_CONFIG)
        if config:
            self.config.update(config)


class _BlocklistRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
        self._state = state

    async def exists(self, channel_user_id: str) -> bool:
        return channel_user_id in self._state.blocklist

    async def upsert(
        self, channel_user_id: str, reason: str | None, created_by: str
    ) -> BlocklistEntry:
        entry = self._state.blocklist.get(channel_user_id)
        if entry is None:
            entry = BlocklistEntry(
                id=generate_id("blk_"),
                channel_user_id=channel_user_id,
                reason=reason,
                created_at=BASE_NOW,
                created_by=created_by,
            )
            self._state.blocklist[channel_user_id] = entry
        else:
            entry.reason = reason
            entry.created_by = created_by
        return entry

    async def remove(self, channel_user_id: str) -> bool:
        return self._state.blocklist.pop(channel_user_id, None) is not None


class _AllowlistRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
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
        entry = self._state.allowlist.get(channel_user_id)
        if entry is None:
            entry = AllowlistEntry(
                id=generate_id("alw_"),
                channel_user_id=channel_user_id,
                is_tester=is_tester,
                note=note,
                created_at=BASE_NOW,
                updated_at=BASE_NOW,
                updated_by=updated_by,
            )
            self._state.allowlist[channel_user_id] = entry
        else:
            entry.is_tester = is_tester
            entry.note = note
            entry.updated_at = BASE_NOW
            entry.updated_by = updated_by
        return entry

    async def remove(self, channel_user_id: str) -> bool:
        return self._state.allowlist.pop(channel_user_id, None) is not None


class _SessionRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
        self._state = state

    async def get(
        self, channel: str, channel_user_id: str
    ) -> ChannelSessionState | None:
        return self._state.sessions.get((channel, channel_user_id))

    async def upsert(self, state: ChannelSessionState) -> ChannelSessionState:
        self._state.sessions[(state.channel, state.channel_user_id)] = state
        return state


class _DedupRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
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


class _BurstRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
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

    async def claim_pending_voice_items(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[BurstItem]:
        claimed: list[BurstItem] = []
        for item in self._state.items:
            if len(claimed) >= limit:
                break
            if item.original_modality != "voice":
                continue
            if item.media_fetch_status != "pending":
                continue
            if item.fetch_locked_until is not None and item.fetch_locked_until > now:
                continue
            item.fetch_locked_until = lease_until
            claimed.append(item)
        return claimed

    async def update_item_media_fetch(
        self,
        item_id: str,
        *,
        status: str,
        audio_media_id: str | None,
        fetch_locked_until: datetime | None,
    ) -> None:
        for item in self._state.items:
            if item.id == item_id:
                item.media_fetch_status = status
                item.audio_media_id = audio_media_id
                item.fetch_locked_until = fetch_locked_until
                return

    async def get_buffer_with_items(
        self, burst_id: str
    ) -> tuple[BurstBuffer | None, list[BurstItem]]:
        buf = next(
            (b for b in self._state.buffers if b.burst_id == burst_id),
            None,
        )
        items = sorted(
            [it for it in self._state.items if it.burst_id == burst_id],
            key=lambda it: it.item_index,
        )
        return buf, items

    async def has_pending_voice_items(self, burst_id: str) -> bool:
        return any(
            it.burst_id == burst_id
            and it.original_modality == "voice"
            and it.media_fetch_status == "pending"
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
        _ = stuck_timeout_sec
        claimed: list[tuple[BurstBuffer, list[BurstItem]]] = []
        for buf in self._state.buffers:
            if len(claimed) >= limit:
                break
            if buf.status != "collecting" or buf.run_at > now:
                continue
            if await self.has_pending_voice_items(buf.burst_id):
                continue
            items = sorted(
                [it for it in self._state.items if it.burst_id == buf.burst_id],
                key=lambda it: it.item_index,
            )
            if buf.voice_count > 0:
                buf.status = "transcribing"
                buf.stt_started_at = now
                buf.locked_until = stt_lease_until
            else:
                buf.locked_until = stt_lease_until
            claimed.append((buf, items))
        return claimed

    async def claim_stuck_transcribing_bursts(
        self,
        *,
        now: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[BurstBuffer]:
        from datetime import timedelta

        cutoff = now - timedelta(seconds=stuck_timeout_sec)
        claimed: list[BurstBuffer] = []
        for buf in self._state.buffers:
            if len(claimed) >= limit:
                break
            if buf.status != "transcribing":
                continue
            started = buf.stt_started_at or buf.updated_at
            if started is not None and started < cutoff:
                buf.status = "failed"
                buf.failure_reason = "stuck_voice_timeout"
                buf.locked_until = None
                buf.updated_at = now
                claimed.append(buf)
        return claimed

    async def update_item_transcript(
        self,
        item_id: str,
        *,
        text: str,
        detected_language: str | None,
        audio_duration_sec: float | None,
    ) -> None:
        for item in self._state.items:
            if item.id == item_id:
                item.text = text
                item.detected_language = detected_language
                item.audio_duration_sec = audio_duration_sec
                return

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _OutboundRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
        self._state = state

    async def try_reserve_pending(self, record: OutboundMessage) -> bool:
        if record.idempotency_key in self._state.outbound:
            return False
        self._state.outbound[record.idempotency_key] = record
        return True

    async def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> OutboundMessage | None:
        return self._state.outbound.get(idempotency_key)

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
        for rec in self._state.outbound.values():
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
    ) -> OutboundMessage | None:
        for rec in self._state.outbound.values():
            if (
                rec.channel == channel
                and rec.provider_message_id == provider_message_id
            ):
                return rec
        return None

    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None:
        for rec in self._state.outbound.values():
            if rec.message_id == message_id:
                rec.status = status
                rec.failure_reason = failure_reason
                rec.updated_at = updated_at
                return

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _OutboxRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
        self._state = state

    async def enqueue(self, event: OutboxEvent) -> OutboxEvent:
        self._state.outbox.append(event)
        return event

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[OutboxEvent]:
        claimed: list[OutboxEvent] = []
        for ev in self._state.outbox:
            if len(claimed) >= limit:
                break
            if ev.status != "pending" or (ev.run_at is not None and ev.run_at > now):
                continue
            if ev.locked_until is not None and ev.locked_until > now:
                continue
            ev.locked_until = lease_until
            claimed.append(ev)
        return claimed

    async def mark_delivered(self, event_id: str) -> None:
        for ev in self._state.outbox:
            if ev.event_id == event_id:
                ev.status = "delivered"
                ev.locked_until = None
                return

    async def mark_retry(
        self,
        event_id: str,
        *,
        attempts: int,
        run_at: datetime,
        last_error: str,
    ) -> None:
        for ev in self._state.outbox:
            if ev.event_id == event_id:
                ev.status = "pending"
                ev.attempts = attempts
                ev.run_at = run_at
                ev.last_error = last_error
                ev.locked_until = None
                return

    async def mark_dead_letter(
        self,
        event_id: str,
        *,
        attempts: int,
        last_error: str,
    ) -> None:
        for ev in self._state.outbox:
            if ev.event_id == event_id:
                ev.status = "dead_letter"
                ev.attempts = attempts
                ev.last_error = last_error
                ev.locked_until = None
                return

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for ev in self._state.outbox:
            counts[ev.status] = counts.get(ev.status, 0) + 1
        return counts

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _CooldownRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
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


class _ConfigRepo:
    def __init__(self, state: GoldenGatewayState) -> None:
        self._state = state

    async def get_all(self) -> dict[str, Any]:
        return dict(self._state.config)

    async def set_many(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]:
        _ = updated_by
        self._state.config.update(updates)
        return dict(self._state.config)


class GoldenGatewayUnitOfWork:
    """In-memory UnitOfWork satisfying both request and worker repository protocols."""

    def __init__(self, state: GoldenGatewayState) -> None:
        self.blocklist = _BlocklistRepo(state)
        self.allowlist = _AllowlistRepo(state)
        self.sessions = _SessionRepo(state)
        self.dedup = _DedupRepo(state)
        self.bursts = _BurstRepo(state)
        self.outbound = _OutboundRepo(state)
        self.outbox = _OutboxRepo(state)
        self.cooldowns = _CooldownRepo(state)
        self.config = _ConfigRepo(state)
        self.committed = 0

    async def __aenter__(self) -> GoldenGatewayUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        _ = (exc_type, exc_val, exc_tb)

    async def commit(self) -> None:
        self.committed += 1

    async def rollback(self) -> None:
        return None


class InMemorySharedConfigRepo:
    """In-memory ConfigRepository compatible with shared.config_store."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.entries: dict[str, ConfigEntry] = {}
        if initial:
            for k, v in initial.items():
                self.entries[k] = ConfigEntry(
                    key=k, value=v, updated_at=BASE_NOW, updated_by="system"
                )

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self.entries)

    async def seed_missing(
        self, defaults: dict[str, Any], *, updated_by: str = "system"
    ) -> None:
        for k, v in defaults.items():
            if k not in self.entries:
                self.entries[k] = ConfigEntry(
                    key=k, value=v, updated_at=BASE_NOW, updated_by=updated_by
                )

    async def upsert(self, key: str, value: Any, *, updated_by: str) -> ConfigEntry:
        entry = ConfigEntry(
            key=key, value=value, updated_at=BASE_NOW, updated_by=updated_by
        )
        self.entries[key] = entry
        return entry


class RecordingAlertSink:
    """Recording AlertSink double that can optionally raise on emit."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.alerts: list[AlertPayload] = []
        self._error = error

    async def emit(self, payload: AlertPayload) -> None:
        if self._error is not None:
            raise self._error
        self.alerts.append(payload)


class ScriptedMediaStorageClient:
    """Fake MediaStorageClient with scripted store/temp-link/download outcomes."""

    def __init__(
        self,
        *,
        store_results: list[MediaStoreResult | Exception] | None = None,
        temp_results: list[MediaTempLinkResult | Exception] | None = None,
        download_results: list[MediaDownloadResult | Exception] | None = None,
    ) -> None:
        self._store_results = list(store_results or [])
        self._temp_results = list(temp_results or [])
        self._download_results = list(download_results or [])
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
                "op": "store_media_from_url",
                "category": category,
                "source_url": source_url,
                "source_auth_header": source_auth_header,
                "file_type": file_type,
                "idempotency_key": idempotency_key,
                "trace_id": trace_id,
            }
        )
        if not self._store_results:
            return MediaStoreResult(status="Success", media_id="med_default")
        item = self._store_results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def get_temp_link(
        self, *, media_id: str, trace_id: str
    ) -> MediaTempLinkResult:
        self.calls.append(
            {"op": "get_temp_link", "media_id": media_id, "trace_id": trace_id}
        )
        if not self._temp_results:
            return MediaTempLinkResult(
                status="Success",
                download_url=f"http://media-storage.internal/dl/{media_id}",
                file_type="audio/ogg",
            )
        item = self._temp_results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def download_temp_bytes(
        self, *, download_url: str, trace_id: str
    ) -> MediaDownloadResult:
        self.calls.append(
            {
                "op": "download_temp_bytes",
                "download_url": download_url,
                "trace_id": trace_id,
            }
        )
        if not self._download_results:
            return MediaDownloadResult(
                ok=True, data=b"binary-bytes", content_type="audio/ogg"
            )
        item = self._download_results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ScriptedVoiceSpeechClient:
    """Fake VoiceSpeechClient returning scripted SttResult or raising."""

    def __init__(self, responses: dict[str, SttResult | Exception]) -> None:
        self._responses = responses
        self.calls: list[dict[str, Any]] = []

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
        outcome = self._responses[audio_media_id]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class ScriptedBrainClient:
    """Fake ConversationBrainClient returning queued BrainDeliveryResults."""

    def __init__(self, results: list[BrainDeliveryResult]) -> None:
        self._results = list(results)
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
        return self._results.pop(0)


class NoChallengeMockAdapter:
    """Second channel adapter raising WebhookChallengeUnsupportedError."""

    channel_name: str = "sms"
    session_window_hours: int | None = None

    def __init__(self, *, typing_error: Exception | None = None) -> None:
        self._typing_error = typing_error
        self.typing_calls: list[tuple[str, str]] = []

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
        if self._typing_error is not None:
            raise self._typing_error
        self.typing_calls.append((channel_user_id, provider_message_id))


def wa_webhook_payload(
    *,
    messages: list[dict[str, Any]] | None = None,
    statuses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    value: dict[str, Any] = {}
    if messages is not None:
        value["messages"] = messages
    if statuses is not None:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"value": value}]}],
    }


def serialize_session(
    session: ChannelSessionState, *, base_now: datetime = BASE_NOW
) -> dict[str, Any]:
    return {
        "channel": session.channel,
        "channel_user_id": session.channel_user_id,
        "last_inbound_at": (
            format_utc_iso(session.last_inbound_at)
            if session.last_inbound_at is not None
            else None
        ),
        "last_activity_at": (
            format_utc_iso(session.last_activity_at)
            if session.last_activity_at is not None
            else None
        ),
        "last_inbound_provider_msg_id": session.last_inbound_provider_msg_id,
        "updated_at_delta_sec": (
            (session.updated_at - base_now).total_seconds()
            if session.updated_at is not None
            else None
        ),
    }
