"""Deterministic fake clients, alert sink, config repo, and in-memory UoW for tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry

from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    CrisisCheckInJob,
    DelayedFlowJob,
    HoldSettlementOutboxItem,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    CrisisJobStatus,
    DelayedJobStatus,
    OutboxStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    BatchDeleteResult,
    HoldSettlementResult,
    ReachabilityResult,
    SendMessageResult,
)


@dataclass
class SentMessageCall:
    channel: str
    channel_user_id: str
    message_type: str
    idempotency_key: str
    text: str | None = None
    media_id: str | None = None
    fallback_text: str | None = None
    caption: str | None = None
    interactive: dict[str, Any] | None = None
    turn_id: str | None = None


class FakeMessagingGatewayClient:
    """Deterministic fake MessagingGatewayClient for unit/contract/integration tests."""

    def __init__(self) -> None:
        self.sent_messages: list[SentMessageCall] = []
        self.typing_calls: list[tuple[str, str]] = []
        self.reachability_calls: list[tuple[str, str]] = []
        self.default_reachability = ReachabilityResult(
            reachable=True,
            reason="Window Open",
        )
        self.reachability_by_user: dict[tuple[str, str], ReachabilityResult] = {}
        self.reachability_errors: dict[tuple[str, str], Exception] = {}
        self.default_send_status: str = "Accepted"
        self._msg_counter: int = 0

    async def send_message(
        self,
        *,
        channel: str,
        channel_user_id: str,
        message_type: str,
        idempotency_key: str,
        text: str | None = None,
        media_id: str | None = None,
        fallback_text: str | None = None,
        caption: str | None = None,
        interactive: dict[str, Any] | None = None,
        turn_id: str | None = None,
    ) -> SendMessageResult:
        self._msg_counter += 1
        self.sent_messages.append(
            SentMessageCall(
                channel=channel,
                channel_user_id=channel_user_id,
                message_type=message_type,
                idempotency_key=idempotency_key,
                text=text,
                media_id=media_id,
                fallback_text=fallback_text,
                caption=caption,
                interactive=interactive,
                turn_id=turn_id,
            )
        )
        return SendMessageResult(
            status=self.default_send_status,
            message_id=f"msg_fake_{self._msg_counter}",
        )

    async def show_typing(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> None:
        self.typing_calls.append((channel, channel_user_id))

    async def check_reachability(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> ReachabilityResult:
        key = (channel, channel_user_id)
        self.reachability_calls.append(key)
        if key in self.reachability_errors:
            raise self.reachability_errors[key]
        return self.reachability_by_user.get(key, self.default_reachability)


@dataclass
class HoldSettlementCall:
    action: str
    hold_id: str
    idempotency_key: str
    reason: str | None = None
    trace_id: str | None = None
    turn_id: str | None = None


class FakeOrdersClient:
    """Deterministic fake OrdersClient for unit and integration tests."""

    def __init__(self) -> None:
        self.calls: list[HoldSettlementCall] = []
        self.errors_by_hold: dict[str, list[Exception | None]] = {}
        self.default_error: Exception | None = None

    def set_outcomes(self, hold_id: str, outcomes: list[Exception | None]) -> None:
        self.errors_by_hold[hold_id] = list(outcomes)

    def _next_error(self, hold_id: str) -> Exception | None:
        queue = self.errors_by_hold.get(hold_id)
        if queue:
            return queue.pop(0)
        return self.default_error

    async def release_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        reason: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        self.calls.append(
            HoldSettlementCall(
                action="release",
                hold_id=hold_id,
                idempotency_key=idempotency_key,
                reason=reason,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        )
        err = self._next_error(hold_id)
        if err is not None:
            raise err
        return HoldSettlementResult(
            status="Success",
            hold_id=hold_id,
            credits_affected=1,
        )

    async def commit_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        self.calls.append(
            HoldSettlementCall(
                action="commit",
                hold_id=hold_id,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        )
        err = self._next_error(hold_id)
        if err is not None:
            raise err
        return HoldSettlementResult(
            status="Success",
            hold_id=hold_id,
            credits_affected=1,
        )


class FakeLlmClient:
    """Deterministic fake LlmClient (optionally configured to raise)."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "task_type": task_type,
                "instructions": instructions,
                "inputs": inputs,
                "expected_output_format": expected_output_format,
                "output_schema": output_schema,
            }
        )
        if self.fail_with is not None:
            raise self.fail_with
        return {"status": "Success", "text": "Namaste"}


class FakeVoiceSpeechClient:
    """Deterministic fake VoiceSpeechClient."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "text": text,
                "language": language,
                "priority": priority,
                "turn_id": turn_id,
                "part_index": part_index,
                "protected_terms": protected_terms,
            }
        )
        return {"status": "Success", "media_id": "med_fake_tts"}


@dataclass
class BatchDeleteCall:
    media_ids: list[str]
    idempotency_key: str
    trace_id: str | None = None


class FakeMediaClient:
    """Deterministic fake MediaClient for unit/contract/integration tests."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.batch_delete_calls: list[BatchDeleteCall] = []

    async def batch_delete(
        self,
        media_ids: list[str],
        *,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> BatchDeleteResult:
        self.batch_delete_calls.append(
            BatchDeleteCall(
                media_ids=list(media_ids),
                idempotency_key=idempotency_key,
                trace_id=trace_id,
            )
        )
        if self.fail_with is not None:
            raise self.fail_with
        return BatchDeleteResult(
            deleted_count=len(set(media_ids)),
            results={mid: "deleted" for mid in set(media_ids)},
        )


class FakeAlertSink:
    """Captures emitted AlertPayload instances."""

    def __init__(self) -> None:
        self.emitted: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.emitted.append(alert)


class InMemoryConfigRepository:
    """In-memory ConfigRepository for unit tests."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime.now(UTC)
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="system")
            for k, v in (initial or {}).items()
        }

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self._entries:
                self._entries[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self._entries[key] = entry
        return entry


class InMemoryBrainStore:
    """Shared backing store for InMemoryBrainUnitOfWork instances in unit tests."""

    def __init__(self) -> None:
        self.users: dict[str, UserAccount] = {}
        self.states: dict[str, ConversationState] = {}
        self.memories: dict[str, UserLongTermMemory] = {}
        self.turn_queue: dict[str, TurnQueueItem] = {}
        self.chat_messages: list[ChatMessage] = []
        self.crisis_jobs: dict[str, CrisisCheckInJob] = {}
        self.delayed_jobs: dict[str, DelayedFlowJob] = {}
        self.hold_settlement_outbox: dict[str, HoldSettlementOutboxItem] = {}


class _InMemoryUserRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get_by_id(self, user_id: str) -> UserAccount | None:
        return self._store.users.get(user_id)

    async def get_by_channel_user(
        self,
        channel: str,
        channel_user_id: str,
    ) -> UserAccount | None:
        for user in self._store.users.values():
            if user.channel == channel and user.channel_user_id == channel_user_id:
                return user
        return None

    async def create(self, user: UserAccount) -> UserAccount:
        self._store.users[user.user_id] = user
        return user

    async def save(self, user: UserAccount) -> UserAccount:
        self._store.users[user.user_id] = user
        return user

    async def delete(self, user_id: str) -> bool:
        if user_id not in self._store.users:
            return False
        del self._store.users[user_id]
        self._store.states.pop(user_id, None)
        self._store.memories.pop(user_id, None)
        self._store.turn_queue = {
            tid: item
            for tid, item in self._store.turn_queue.items()
            if item.user_id != user_id
        }
        self._store.chat_messages = [
            msg for msg in self._store.chat_messages if msg.user_id != user_id
        ]
        self._store.crisis_jobs = {
            jid: job
            for jid, job in self._store.crisis_jobs.items()
            if job.user_id != user_id
        }
        self._store.delayed_jobs = {
            jid: job
            for jid, job in self._store.delayed_jobs.items()
            if job.user_id != user_id
        }
        return True


class _InMemoryStateRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, user_id: str) -> ConversationState | None:
        return self._store.states.get(user_id)

    async def get_for_update(self, user_id: str) -> ConversationState | None:
        return self._store.states.get(user_id)

    async def create(self, state: ConversationState) -> ConversationState:
        self._store.states[state.user_id] = state
        return state

    async def save(self, state: ConversationState) -> ConversationState:
        self._store.states[state.user_id] = state
        return state


class _InMemoryMemoryRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, user_id: str) -> UserLongTermMemory | None:
        return self._store.memories.get(user_id)

    async def create(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        self._store.memories[memory.user_id] = memory
        return memory


class _InMemoryTurnQueueRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, turn_id: str) -> TurnQueueItem | None:
        return self._store.turn_queue.get(turn_id)

    async def insert_if_absent(self, item: TurnQueueItem) -> bool:
        if item.turn_id in self._store.turn_queue:
            return False
        self._store.turn_queue[item.turn_id] = item
        return True

    async def claim_next_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> TurnQueueItem | None:
        candidates = sorted(
            self._store.turn_queue.values(),
            key=lambda x: x.created_at or now,
        )
        for item in candidates:
            if item.status == TurnStatus.PROCESSING and (
                item.locked_until is None or item.locked_until < now
            ):
                item.attempts += 1
                item.locked_until = now + timedelta(seconds=lease_seconds)
                return item
            if item.status == TurnStatus.QUEUED:
                state = self._store.states.get(item.user_id)
                if (
                    state is not None
                    and state.active_turn_id is not None
                    and state.active_turn_locked_until is not None
                    and state.active_turn_locked_until >= now
                ):
                    continue
                has_live_processing = any(
                    other.user_id == item.user_id
                    and other.status == TurnStatus.PROCESSING
                    and other.locked_until is not None
                    and other.locked_until >= now
                    for other in self._store.turn_queue.values()
                )
                if has_live_processing:
                    continue
                item.status = TurnStatus.PROCESSING
                item.attempts += 1
                item.locked_until = now + timedelta(seconds=lease_seconds)
                return item
        return None

    async def save(self, item: TurnQueueItem) -> TurnQueueItem:
        self._store.turn_queue[item.turn_id] = item
        return item

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self._store.turn_queue.values():
            key = item.status.value
            counts[key] = counts.get(key, 0) + 1
        return counts


class _InMemoryChatMessageRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, message: ChatMessage) -> ChatMessage:
        self._store.chat_messages.append(message)
        return message

    async def list_for_user(self, user_id: str) -> list[ChatMessage]:
        return [m for m in self._store.chat_messages if m.user_id == user_id]

    async def list_private_audio_media_ids(self, user_id: str) -> list[str]:
        seen: dict[str, None] = {}
        for msg in self._store.chat_messages:
            if msg.user_id == user_id and msg.audio_media_id is not None:
                seen[msg.audio_media_id] = None
        return list(seen.keys())


class _InMemoryCrisisJobRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        self._store.crisis_jobs[job.job_id] = job
        return job

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[CrisisCheckInJob]:
        claimed: list[CrisisCheckInJob] = []
        for job in self._store.crisis_jobs.values():
            if len(claimed) >= limit:
                break
            if job.status == CrisisJobStatus.PENDING and job.run_at <= now:
                job.status = CrisisJobStatus.PROCESSING
                job.attempts += 1
                job.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(job)
        return claimed

    async def save(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        self._store.crisis_jobs[job.job_id] = job
        return job

    async def list_for_user(self, user_id: str) -> list[CrisisCheckInJob]:
        return [j for j in self._store.crisis_jobs.values() if j.user_id == user_id]

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for job in self._store.crisis_jobs.values():
            key = job.status.value
            counts[key] = counts.get(key, 0) + 1
        return counts


class _InMemoryDelayedJobRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, job: DelayedFlowJob) -> DelayedFlowJob:
        self._store.delayed_jobs[job.job_id] = job
        return job

    async def cancel_pending_for_user(self, user_id: str) -> int:
        count = 0
        for job in self._store.delayed_jobs.values():
            if job.user_id == user_id and job.status == DelayedJobStatus.PENDING:
                job.status = DelayedJobStatus.CANCELLED
                count += 1
        return count

    async def list_for_user(self, user_id: str) -> list[DelayedFlowJob]:
        return [j for j in self._store.delayed_jobs.values() if j.user_id == user_id]


class _InMemoryOutboxRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def enqueue(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        for existing in self._store.hold_settlement_outbox.values():
            if existing.idempotency_key == item.idempotency_key:
                return existing
        self._store.hold_settlement_outbox[item.id] = item
        return item

    async def claim_due_items(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[HoldSettlementOutboxItem]:
        claimed: list[HoldSettlementOutboxItem] = []
        for item in self._store.hold_settlement_outbox.values():
            if len(claimed) >= limit:
                break
            due = item.run_at is None or item.run_at <= now
            unlocked = item.locked_until is None or item.locked_until < now
            if item.status == OutboxStatus.PENDING and due and unlocked:
                item.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(item)
        return claimed

    async def save(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        self._store.hold_settlement_outbox[item.id] = item
        return item

    async def list_all(self) -> list[HoldSettlementOutboxItem]:
        return list(self._store.hold_settlement_outbox.values())


class InMemoryBrainUnitOfWork:
    """In-memory BrainUnitOfWork backed by InMemoryBrainStore."""

    def __init__(self, store: InMemoryBrainStore) -> None:
        self.store = store
        self.users = _InMemoryUserRepo(store)
        self.states = _InMemoryStateRepo(store)
        self.memories = _InMemoryMemoryRepo(store)
        self.turn_queue = _InMemoryTurnQueueRepo(store)
        self.chat_messages = _InMemoryChatMessageRepo(store)
        self.crisis_jobs = _InMemoryCrisisJobRepo(store)
        self.delayed_jobs = _InMemoryDelayedJobRepo(store)
        self.hold_settlement_outbox = _InMemoryOutboxRepo(store)
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self) -> InMemoryBrainUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True
