"""Repository and UnitOfWork protocols for conversation-brain."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    ConversationState,
    CrisisCheckInJob,
    DelayedFlowJob,
    HoldSettlementOutboxItem,
    OutboundNotification,
    ShadowTrialLog,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)


class UserAccountRepository(Protocol):
    async def get_by_id(self, user_id: str) -> UserAccount | None: ...

    async def get_by_channel_user(
        self,
        channel: str,
        channel_user_id: str,
    ) -> UserAccount | None: ...

    async def create(self, user: UserAccount) -> UserAccount: ...

    async def save(self, user: UserAccount) -> UserAccount: ...

    async def delete(self, user_id: str) -> bool: ...


class ConversationStateRepository(Protocol):
    async def get(self, user_id: str) -> ConversationState | None: ...

    async def get_for_update(self, user_id: str) -> ConversationState | None: ...

    async def create(self, state: ConversationState) -> ConversationState: ...

    async def save(self, state: ConversationState) -> ConversationState: ...


class UserMemoryRepository(Protocol):
    async def get(self, user_id: str) -> UserLongTermMemory | None: ...

    async def create(self, memory: UserLongTermMemory) -> UserLongTermMemory: ...

    async def save(self, memory: UserLongTermMemory) -> UserLongTermMemory: ...


class BirthProfileRepository(Protocol):
    async def get_by_id(self, profile_id: str) -> BirthProfile | None: ...

    async def list_for_user(self, user_id: str) -> list[BirthProfile]: ...

    async def get_self_profile(self, user_id: str) -> BirthProfile | None: ...

    async def create(self, profile: BirthProfile) -> BirthProfile: ...

    async def save(self, profile: BirthProfile) -> BirthProfile: ...


class CompactedSummaryRepository(Protocol):
    async def create(self, summary: CompactedSummary) -> CompactedSummary: ...

    async def list_for_user(self, user_id: str) -> list[CompactedSummary]: ...


class TurnQueueRepository(Protocol):
    async def get(self, turn_id: str) -> TurnQueueItem | None: ...

    async def insert_if_absent(self, item: TurnQueueItem) -> bool: ...

    async def claim_next_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> TurnQueueItem | None: ...

    async def save(self, item: TurnQueueItem) -> TurnQueueItem: ...

    async def renew_lease(
        self,
        turn_id: str,
        *,
        locked_until: datetime,
    ) -> None: ...

    async def release_lease(self, turn_id: str) -> None: ...

    async def count_by_status(self) -> dict[str, int]: ...


class ChatMessageRepository(Protocol):
    async def create(self, message: ChatMessage) -> ChatMessage: ...

    async def get_by_gateway_message_id(
        self,
        gateway_message_id: str,
    ) -> ChatMessage | None: ...

    async def save(self, message: ChatMessage) -> ChatMessage: ...

    async def list_for_user(self, user_id: str) -> list[ChatMessage]: ...

    async def list_uncompacted_for_user(self, user_id: str) -> list[ChatMessage]: ...

    async def mark_compacted(self, message_ids: list[str]) -> int: ...

    async def list_private_audio_media_ids(self, user_id: str) -> list[str]: ...


class CrisisCheckInJobRepository(Protocol):
    async def create(self, job: CrisisCheckInJob) -> CrisisCheckInJob: ...

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[CrisisCheckInJob]: ...

    async def save(self, job: CrisisCheckInJob) -> CrisisCheckInJob: ...

    async def list_for_user(self, user_id: str) -> list[CrisisCheckInJob]: ...

    async def count_by_status(self) -> dict[str, int]: ...


class DelayedFlowJobRepository(Protocol):
    async def create(self, job: DelayedFlowJob) -> DelayedFlowJob: ...

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[DelayedFlowJob]: ...

    async def save(self, job: DelayedFlowJob) -> DelayedFlowJob: ...

    async def cancel_pending_for_user(self, user_id: str) -> int: ...

    async def list_for_user(self, user_id: str) -> list[DelayedFlowJob]: ...


class HoldSettlementOutboxRepository(Protocol):
    async def enqueue(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem: ...

    async def claim_due_items(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[HoldSettlementOutboxItem]: ...

    async def save(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem: ...

    async def list_all(self) -> list[HoldSettlementOutboxItem]: ...


class NotifiedReleasedHoldRepository(Protocol):
    async def record(self, hold_id: str) -> None: ...

    async def exists(self, hold_id: str) -> bool: ...


class ProcessedEventRepository(Protocol):
    async def exists(self, event_id: str) -> bool: ...

    async def record(self, event_id: str, event_type: str) -> bool: ...


class OutboundNotificationRepository(Protocol):
    async def enqueue(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification: ...

    async def claim_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[OutboundNotification]: ...

    async def save(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification: ...

    async def list_all(self) -> list[OutboundNotification]: ...


class ShadowTrialLogRepository(Protocol):
    async def create(self, entry: ShadowTrialLog) -> ShadowTrialLog: ...

    async def list_for_user(self, user_id: str) -> list[ShadowTrialLog]: ...

    async def count_by_mode(self) -> dict[str, int]: ...


class TurnChatMessageRepository(Protocol):
    """Narrow chat-message surface used during turn orchestration."""

    async def create(self, message: ChatMessage) -> ChatMessage: ...

    async def list_for_user(self, user_id: str) -> list[ChatMessage]: ...

    async def list_uncompacted_for_user(self, user_id: str) -> list[ChatMessage]: ...

    async def mark_compacted(self, message_ids: list[str]) -> int: ...


class TurnWorkRepos(Protocol):
    """Narrow repository surface used during turn orchestration (no open lock)."""

    @property
    def profiles(self) -> BirthProfileRepository: ...

    @property
    def memories(self) -> UserMemoryRepository: ...

    @property
    def compacted_summaries(self) -> CompactedSummaryRepository: ...

    @property
    def chat_messages(self) -> TurnChatMessageRepository: ...


class BrainUnitOfWork(Protocol):
    @property
    def users(self) -> UserAccountRepository: ...

    @property
    def profiles(self) -> BirthProfileRepository: ...

    @property
    def states(self) -> ConversationStateRepository: ...

    @property
    def memories(self) -> UserMemoryRepository: ...

    @property
    def turn_queue(self) -> TurnQueueRepository: ...

    @property
    def chat_messages(self) -> ChatMessageRepository: ...

    @property
    def compacted_summaries(self) -> CompactedSummaryRepository: ...

    @property
    def crisis_jobs(self) -> CrisisCheckInJobRepository: ...

    @property
    def delayed_jobs(self) -> DelayedFlowJobRepository: ...

    @property
    def hold_settlement_outbox(self) -> HoldSettlementOutboxRepository: ...

    @property
    def notified_released_holds(self) -> NotifiedReleasedHoldRepository: ...

    @property
    def processed_events(self) -> ProcessedEventRepository: ...

    @property
    def outbound_notifications(self) -> OutboundNotificationRepository: ...

    @property
    def shadow_trial_logs(self) -> ShadowTrialLogRepository: ...

    async def __aenter__(self) -> BrainUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
