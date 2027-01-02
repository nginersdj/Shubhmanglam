"""SQLAlchemy Unit of Work for db_gateway."""

from __future__ import annotations

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from messaging_gateway.adapters.db.burst_repository import (
    SqlAlchemyBurstRepository,
)
from messaging_gateway.adapters.db.outbound_repositories import (
    SqlAlchemyOutboundMessageRepository,
    SqlAlchemyOutboxRepository,
)
from messaging_gateway.adapters.db.repositories import (
    SqlAlchemyAllowlistRepository,
    SqlAlchemyBlocklistRepository,
    SqlAlchemyConfigRepository,
    SqlAlchemyInboundDedupRepository,
    SqlAlchemyNoticeCooldownRepository,
    SqlAlchemySessionStateRepository,
)
from messaging_gateway.ports.repositories import (
    AllowlistRepository,
    BlocklistRepository,
    ConfigRepository,
    InboundDedupRepository,
    NoticeCooldownRepository,
    OutboundMessageRepository,
    OutboxRepository,
    SessionStateRepository,
    WorkerBurstRepository,
)


class SqlAlchemyGatewayUnitOfWork:
    """Per-operation async SQLAlchemy transaction boundary."""

    blocklist: BlocklistRepository
    allowlist: AllowlistRepository
    sessions: SessionStateRepository
    dedup: InboundDedupRepository
    bursts: WorkerBurstRepository
    outbound: OutboundMessageRepository
    outbox: OutboxRepository
    cooldowns: NoticeCooldownRepository
    config: ConfigRepository

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> SqlAlchemyGatewayUnitOfWork:
        session = self._session_factory()
        self._session = session
        self.blocklist = SqlAlchemyBlocklistRepository(session)
        self.allowlist = SqlAlchemyAllowlistRepository(session)
        self.sessions = SqlAlchemySessionStateRepository(session)
        self.dedup = SqlAlchemyInboundDedupRepository(session)
        self.bursts = SqlAlchemyBurstRepository(session)
        self.outbound = SqlAlchemyOutboundMessageRepository(session)
        self.outbox = SqlAlchemyOutboxRepository(session)
        self.cooldowns = SqlAlchemyNoticeCooldownRepository(session)
        self.config = SqlAlchemyConfigRepository(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        _ = (exc_type, exc_val, exc_tb)
        if self._session is not None:
            if exc_type is not None:
                await self._session.rollback()
            await self._session.close()
            self._session = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork session is not active")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork session is not active")
        await self._session.rollback()
