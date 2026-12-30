"""SQLAlchemy async UnitOfWork for conversation-brain."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from conversation_brain.adapters.db.repositories import (
    SqlAlchemyBirthProfileRepository,
    SqlAlchemyChatMessageRepository,
    SqlAlchemyCompactedSummaryRepository,
    SqlAlchemyConversationStateRepository,
    SqlAlchemyCrisisCheckInJobRepository,
    SqlAlchemyDelayedFlowJobRepository,
    SqlAlchemyHoldSettlementOutboxRepository,
    SqlAlchemyNotifiedReleasedHoldRepository,
    SqlAlchemyOutboundNotificationRepository,
    SqlAlchemyProcessedEventRepository,
    SqlAlchemyShadowTrialLogRepository,
    SqlAlchemyTurnQueueRepository,
    SqlAlchemyUserAccountRepository,
    SqlAlchemyUserMemoryRepository,
)
from conversation_brain.ports.repositories import (
    BirthProfileRepository,
    ChatMessageRepository,
    CompactedSummaryRepository,
    ConversationStateRepository,
    CrisisCheckInJobRepository,
    DelayedFlowJobRepository,
    HoldSettlementOutboxRepository,
    NotifiedReleasedHoldRepository,
    OutboundNotificationRepository,
    ProcessedEventRepository,
    ShadowTrialLogRepository,
    TurnQueueRepository,
    UserAccountRepository,
    UserMemoryRepository,
)


class SqlAlchemyBrainUnitOfWork:
    """Async SQLAlchemy UnitOfWork owning a single transaction per context."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._users: UserAccountRepository | None = None
        self._profiles: BirthProfileRepository | None = None
        self._states: ConversationStateRepository | None = None
        self._memories: UserMemoryRepository | None = None
        self._turn_queue: TurnQueueRepository | None = None
        self._chat_messages: ChatMessageRepository | None = None
        self._compacted_summaries: CompactedSummaryRepository | None = None
        self._crisis_jobs: CrisisCheckInJobRepository | None = None
        self._delayed_jobs: DelayedFlowJobRepository | None = None
        self._hold_settlement_outbox: HoldSettlementOutboxRepository | None = None
        self._notified_released_holds: NotifiedReleasedHoldRepository | None = None
        self._outbound_notifications: OutboundNotificationRepository | None = None
        self._processed_events: ProcessedEventRepository | None = None
        self._shadow_trial_logs: ShadowTrialLogRepository | None = None

    def _require[T](self, repo: T | None, name: str) -> T:
        if repo is None:
            raise RuntimeError(f"UnitOfWork is not active (cannot access {name})")
        return repo

    @property
    def users(self) -> UserAccountRepository:
        return self._require(self._users, "users")

    @property
    def profiles(self) -> BirthProfileRepository:
        return self._require(self._profiles, "profiles")

    @property
    def states(self) -> ConversationStateRepository:
        return self._require(self._states, "states")

    @property
    def memories(self) -> UserMemoryRepository:
        return self._require(self._memories, "memories")

    @property
    def turn_queue(self) -> TurnQueueRepository:
        return self._require(self._turn_queue, "turn_queue")

    @property
    def chat_messages(self) -> ChatMessageRepository:
        return self._require(self._chat_messages, "chat_messages")

    @property
    def compacted_summaries(self) -> CompactedSummaryRepository:
        return self._require(self._compacted_summaries, "compacted_summaries")

    @property
    def crisis_jobs(self) -> CrisisCheckInJobRepository:
        return self._require(self._crisis_jobs, "crisis_jobs")

    @property
    def delayed_jobs(self) -> DelayedFlowJobRepository:
        return self._require(self._delayed_jobs, "delayed_jobs")

    @property
    def hold_settlement_outbox(self) -> HoldSettlementOutboxRepository:
        return self._require(self._hold_settlement_outbox, "hold_settlement_outbox")

    @property
    def notified_released_holds(self) -> NotifiedReleasedHoldRepository:
        return self._require(self._notified_released_holds, "notified_released_holds")

    @property
    def processed_events(self) -> ProcessedEventRepository:
        return self._require(self._processed_events, "processed_events")

    @property
    def outbound_notifications(self) -> OutboundNotificationRepository:
        return self._require(self._outbound_notifications, "outbound_notifications")

    @property
    def shadow_trial_logs(self) -> ShadowTrialLogRepository:
        return self._require(self._shadow_trial_logs, "shadow_trial_logs")

    async def __aenter__(self) -> SqlAlchemyBrainUnitOfWork:
        session = self._session_factory()
        self._session = session
        self._users = SqlAlchemyUserAccountRepository(session)
        self._profiles = SqlAlchemyBirthProfileRepository(session)
        self._states = SqlAlchemyConversationStateRepository(session)
        self._memories = SqlAlchemyUserMemoryRepository(session)
        self._turn_queue = SqlAlchemyTurnQueueRepository(session)
        self._chat_messages = SqlAlchemyChatMessageRepository(session)
        self._compacted_summaries = SqlAlchemyCompactedSummaryRepository(session)
        self._crisis_jobs = SqlAlchemyCrisisCheckInJobRepository(session)
        self._delayed_jobs = SqlAlchemyDelayedFlowJobRepository(session)
        self._hold_settlement_outbox = SqlAlchemyHoldSettlementOutboxRepository(session)
        self._notified_released_holds = SqlAlchemyNotifiedReleasedHoldRepository(
            session
        )
        self._outbound_notifications = SqlAlchemyOutboundNotificationRepository(session)
        self._processed_events = SqlAlchemyProcessedEventRepository(session)
        self._shadow_trial_logs = SqlAlchemyShadowTrialLogRepository(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None
            self._users = None
            self._profiles = None
            self._states = None
            self._memories = None
            self._turn_queue = None
            self._chat_messages = None
            self._compacted_summaries = None
            self._crisis_jobs = None
            self._delayed_jobs = None
            self._hold_settlement_outbox = None
            self._notified_released_holds = None
            self._outbound_notifications = None
            self._processed_events = None
            self._shadow_trial_logs = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork session is not active")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork session is not active")
        await self._session.rollback()
