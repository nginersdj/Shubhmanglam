"""Unit tests for Task 4.1a: webhook ingest, gating, E.164 normalization, PII logs.

Covers: 4.1a#01, 4.1a#02, 4.1a#04, 4.1a#05, 4.1a#06, 4.1a#07, 4.1a#08, 4.1a#14.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any

import pytest
import structlog
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.adapter import WhatsAppAdapter
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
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
from messaging_gateway.ports.repositories import (
    AllowlistRepository,
    BlocklistRepository,
    BurstRepository,
    ConfigRepository,
    InboundDedupRepository,
    NoticeCooldownRepository,
    SessionStateRepository,
)
from shared.ids import generate_id

DEFAULT_CONFIG: dict[str, Any] = {
    "access_mode": "everyone",
    "global_pause_enabled": False,
    "active_session_window_minutes": 15,
    "burst_enabled": True,
    "burst_wait_normal_text_sec": 6,
    "burst_wait_short_text_sec": 12,
    "burst_wait_single_voice_sec": 18,
    "burst_wait_multi_voice_sec": 34,
    "burst_max_wait_sec": 60,
    "burst_max_items": 5,
    "max_inbound_text_chars": 3000,
    "stuck_voice_timeout_sec": 360,
    "notice_cooldown_sec": 300,
    "notice_global_pause": (
        "We are briefly paused for maintenance. Please message again shortly."
    ),
    "notice_unsupported_media": (
        "I can only read text and voice messages right now. "
        "Please type or send a voice note."
    ),
    "notice_text_too_long": (
        "Your message is a bit too long. Please shorten it to under "
        "3,000 characters and send again."
    ),
    "notice_voice_store_error": (
        "I had trouble receiving your voice note. "
        "Please try sending it again or type your message."
    ),
    "notice_voice_stt_error": (
        "I couldn't hear that clearly. "
        "Please try sending your voice note again or type your message."
    ),
}


class FakeGatewayState:
    """Shared in-memory store backing FakeGatewayUnitOfWork across calls."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.blocklist: dict[str, BlocklistEntry] = {}
        self.allowlist: dict[str, AllowlistEntry] = {}
        self.sessions: dict[tuple[str, str], ChannelSessionState] = {}
        self.dedup: set[tuple[str, str]] = set()
        self.buffers: list[BurstBuffer] = []
        self.items: list[BurstItem] = []
        self.cooldowns: dict[tuple[str, str, str], datetime] = {}
        self.config: dict[str, Any] = dict(DEFAULT_CONFIG)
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
        entry = self._state.blocklist.get(channel_user_id)
        if entry is None:
            entry = BlocklistEntry(
                id=generate_id("blk_"),
                channel_user_id=channel_user_id,
                reason=reason,
                created_at=datetime.now(UTC),
                created_by=created_by,
            )
            self._state.blocklist[channel_user_id] = entry
        else:
            entry.reason = reason
            entry.created_by = created_by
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
        entry = self._state.allowlist.get(channel_user_id)
        now = datetime.now(UTC)
        if entry is None:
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
        else:
            entry.is_tester = is_tester
            entry.note = note
            entry.updated_at = now
            entry.updated_by = updated_by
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


class _FakeOutboxRepoStub:
    async def enqueue(self, event: Any) -> Any:
        return event

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[Any]:
        _ = (now, lease_until, limit)
        return []

    async def mark_delivered(self, event_id: str) -> None:
        _ = event_id

    async def mark_retry(
        self, event_id: str, *, attempts: int, run_at: datetime, last_error: str
    ) -> None:
        _ = (event_id, attempts, run_at, last_error)

    async def mark_dead_letter(
        self, event_id: str, *, attempts: int, last_error: str
    ) -> None:
        _ = (event_id, attempts, last_error)

    async def count_by_status(self) -> dict[str, int]:
        return {}

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class FakeGatewayUnitOfWork:
    """In-memory UnitOfWork implementing GatewayUnitOfWork."""

    blocklist: BlocklistRepository
    allowlist: AllowlistRepository
    sessions: SessionStateRepository
    dedup: InboundDedupRepository
    bursts: BurstRepository
    outbound: Any
    outbox: Any
    cooldowns: NoticeCooldownRepository
    config: ConfigRepository

    def __init__(self, state: FakeGatewayState) -> None:
        self.blocklist = _FakeBlocklistRepo(state)
        self.allowlist = _FakeAllowlistRepo(state)
        self.sessions = _FakeSessionRepo(state)
        self.dedup = _FakeDedupRepo(state)
        self.bursts = _FakeBurstRepo(state)
        self.outbound = _FakeOutboundRepoStub()
        self.outbox = _FakeOutboxRepoStub()
        self.cooldowns = _FakeCooldownRepo(state)
        self.config = _FakeConfigRepo(state)
        self.committed = False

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
        self.committed = True

    async def rollback(self) -> None:
        self.committed = False


def _wa_text_webhook(
    sender: str,
    msg_id: str,
    body: str,
    *,
    timestamp: int | None = None,
) -> dict[str, Any]:
    ts = (
        str(timestamp)
        if timestamp is not None
        else str(int(datetime.now(UTC).timestamp()))
    )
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
                            "messages": [
                                {
                                    "from": sender,
                                    "id": msg_id,
                                    "timestamp": ts,
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


@pytest.mark.asyncio
async def test_4_1a_01_valid_text_webhook_creates_channel_neutral_burst() -> None:
    """4.1a#01: Valid text webhook persists collecting BurstBuffer and BurstItem."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 7, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    result = await use_case.execute(
        "whatsapp",
        _wa_text_webhook(
            "919876543210", "wamid.1", "Namaste", timestamp=int(now.timestamp())
        ),
    )

    assert result["status"] == "Success"
    assert len(state.buffers) == 1
    buf = state.buffers[0]
    assert buf.status == "collecting"
    assert buf.turn_id.startswith("trn_")
    assert buf.trace_id.startswith("trc_")
    assert buf.burst_id.startswith("brs_")
    assert buf.channel == "whatsapp"
    assert buf.channel_user_id == "919876543210"
    assert buf.item_count == 1
    assert buf.voice_count == 0

    assert len(state.items) == 1
    item = state.items[0]
    assert item.id.startswith("bit_")
    assert item.burst_id == buf.burst_id
    assert item.item_index == 0
    assert item.original_modality == "text"
    assert item.text == "Namaste"
    assert not hasattr(item, "whatsapp_payload")
    assert not hasattr(item, "messaging_product")


@pytest.mark.asyncio
async def test_4_1a_02_zero_keyword_scanning_stores_commands_verbatim() -> None:
    """4.1a#02: STOP/human/help me/text only stored verbatim; activity updated."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 7, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    messages = ["STOP", "human", "help me", "text only"]
    for idx, body in enumerate(messages):
        await use_case.execute(
            "whatsapp",
            _wa_text_webhook(
                "919876543210",
                f"wamid.kw.{idx}",
                body,
                timestamp=int(now.timestamp()) + idx,
            ),
        )

    assert len(state.items) == 4
    assert [it.text for it in state.items] == messages
    assert all(it.original_modality == "text" for it in state.items)
    assert adapter.sent_texts == []

    session = state.sessions[("whatsapp", "919876543210")]
    assert session.last_activity_at is not None


@pytest.mark.asyncio
async def test_4_1a_04_blocklist_wins_over_allowlist_and_tester() -> None:
    """4.1a#04: Blocklist wins over allowlist/tester; normalized ID silently dropped."""
    state = FakeGatewayState()
    normalized = "919876543210"
    state.allowlist[normalized] = AllowlistEntry(
        id=generate_id("alw_"),
        channel_user_id=normalized,
        is_tester=True,
        updated_by="ops",
    )
    state.blocklist[normalized] = BlocklistEntry(
        id=generate_id("blk_"),
        channel_user_id=normalized,
        reason="spam",
        created_by="ops",
    )
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 7, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(
            "+91 98765-43210",
            "wamid.blk.1",
            "Hello",
            timestamp=int(now.timestamp()),
        ),
    )

    assert state.buffers == []
    assert state.items == []
    assert adapter.sent_texts == []
    assert ("whatsapp", normalized) not in state.sessions


@pytest.mark.asyncio
async def test_4_1a_05_approved_only_mode_drops_unlisted_allows_listed() -> None:
    """4.1a#05: approved_only silently drops unlisted user A and accepts listed B."""
    state = FakeGatewayState(config={"access_mode": "approved_only"})
    user_a = "911111111111"
    user_b = "912222222222"
    state.allowlist[user_b] = AllowlistEntry(
        id=generate_id("alw_"),
        channel_user_id=user_b,
        is_tester=False,
        updated_by="ops",
    )
    adapter = FakeWhatsAppAdapter()
    now = datetime(2026, 12, 27, 7, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_a, "wamid.a", "Hi A", timestamp=int(now.timestamp())),
    )
    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_b, "wamid.b", "Hi B", timestamp=int(now.timestamp())),
    )

    assert adapter.sent_texts == []
    assert ("whatsapp", user_a) not in state.sessions
    assert len(state.buffers) == 1
    assert state.buffers[0].channel_user_id == user_b
    assert len(state.items) == 1
    assert state.items[0].text == "Hi B"


@pytest.mark.asyncio
async def test_4_1a_06_global_pause_15m_active_session_and_tester_bypass() -> None:
    """4.1a#06: Global pause blocks inactive A (inbound_at only); allows B, C."""
    now = datetime(2026, 12, 27, 7, 30, 0, tzinfo=UTC)
    user_a = "911000000001"
    user_b = "911000000002"
    user_c = "911000000003"
    state = FakeGatewayState(
        config={
            "global_pause_enabled": True,
            "active_session_window_minutes": 15,
        }
    )
    state.sessions[("whatsapp", user_a)] = ChannelSessionState(
        channel="whatsapp",
        channel_user_id=user_a,
        last_inbound_at=now - timedelta(minutes=25),
        last_activity_at=now - timedelta(minutes=20),
    )
    state.sessions[("whatsapp", user_b)] = ChannelSessionState(
        channel="whatsapp",
        channel_user_id=user_b,
        last_inbound_at=now - timedelta(minutes=12),
        last_activity_at=now - timedelta(minutes=10),
    )
    state.allowlist[user_c] = AllowlistEntry(
        id=generate_id("alw_"),
        channel_user_id=user_c,
        is_tester=True,
        updated_by="ops",
    )

    adapter = FakeWhatsAppAdapter()
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_a, "wamid.pa", "Hi A", timestamp=int(now.timestamp())),
    )
    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_b, "wamid.pb", "Hi B", timestamp=int(now.timestamp())),
    )
    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_c, "wamid.pc", "Hi C", timestamp=int(now.timestamp())),
    )

    # User A got pause notice and was NOT queued; last_inbound_at updated, activity not.
    assert adapter.sent_texts == [(user_a, DEFAULT_CONFIG["notice_global_pause"])]
    assert state.sessions[("whatsapp", user_a)].last_activity_at == now - timedelta(
        minutes=20
    )
    assert state.sessions[("whatsapp", user_a)].last_inbound_at == now

    # Users B and C passed into burst_buffers with no pause notice.
    queued_users = {buf.channel_user_id for buf in state.buffers}
    assert queued_users == {user_b, user_c}
    assert user_a not in queued_users


@pytest.mark.asyncio
async def test_4_1a_07_global_pause_notice_cooldown_300s() -> None:
    """4.1a#07: Pause notice sent at t=0, suppressed at t=120s, sent again at t=301s."""
    t0 = datetime(2026, 12, 27, 8, 0, 0, tzinfo=UTC)
    current = [t0]
    user_a = "919999999901"
    state = FakeGatewayState(
        config={
            "global_pause_enabled": True,
            "notice_cooldown_sec": 300,
        }
    )
    adapter = FakeWhatsAppAdapter()
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: current[0],
    )

    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(user_a, "wamid.cd.1", "Hi 1", timestamp=int(t0.timestamp())),
    )
    assert len(adapter.sent_texts) == 1
    assert state.cooldowns[("whatsapp", user_a, "global_pause")] == t0

    current[0] = t0 + timedelta(seconds=120)
    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(
            user_a, "wamid.cd.2", "Hi 2", timestamp=int(current[0].timestamp())
        ),
    )
    assert len(adapter.sent_texts) == 1
    assert state.cooldowns[("whatsapp", user_a, "global_pause")] == t0

    current[0] = t0 + timedelta(seconds=301)
    await use_case.execute(
        "whatsapp",
        _wa_text_webhook(
            user_a, "wamid.cd.3", "Hi 3", timestamp=int(current[0].timestamp())
        ),
    )
    assert len(adapter.sent_texts) == 2
    assert state.cooldowns[("whatsapp", user_a, "global_pause")] == current[0]


@pytest.mark.parametrize(
    "raw_id",
    ["+91 98765-43210", "(91) 9876543210", "919876543210"],
)
def test_4_1a_08_normalize_whatsapp_e164_digits_only(raw_id: str) -> None:
    """4.1a#08: WhatsApp IDs normalize to digits-only E.164 without '+'."""
    assert WhatsAppAdapter().normalize_user_id(raw_id) == "919876543210"


@pytest.mark.asyncio
async def test_4_1a_14_structlog_masks_phone_and_excludes_body_and_secrets() -> None:
    """4.1a#14: Logs include trace/turn/masked ID/modality/status; no raw body/PII."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter(app_secret="super-secret-hmac-value")
    now = datetime(2026, 12, 27, 9, 0, 0, tzinfo=UTC)
    use_case = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
    )

    secret_body = "My secret birth date is 1995-05-05"
    with structlog.testing.capture_logs() as captured:
        await use_case.execute(
            "whatsapp",
            _wa_text_webhook(
                "+919876543210",
                "wamid.pii.1",
                secret_body,
                timestamp=int(now.timestamp()),
            ),
        )

    assert captured, "Expected at least one structured log event during ingest"
    serialized = json.dumps(captured, default=str)
    assert "919876543210" not in serialized
    assert secret_body not in serialized
    assert "super-secret-hmac-value" not in serialized
    assert "3210" in serialized
    assert any(
        ev.get("channel") == "whatsapp"
        and ev.get("trace_id")
        and ev.get("turn_id")
        and ev.get("modality") == "text"
        and ev.get("status") is not None
        for ev in captured
    )
