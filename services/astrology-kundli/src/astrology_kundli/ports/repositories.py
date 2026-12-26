"""Repository and UnitOfWork Protocols."""

from __future__ import annotations

from datetime import date, datetime
from types import TracebackType
from typing import Any, Protocol

from astrology_kundli.domain.entities import KundliSnapshotRecord, QuotaCounterRecord


class KundliRepository(Protocol):
    async def get_by_fingerprint(
        self, birth_fingerprint: str
    ) -> KundliSnapshotRecord | None: ...

    async def get_by_id(self, kundli_id: str) -> KundliSnapshotRecord | None: ...

    async def insert_if_absent(
        self, record: KundliSnapshotRecord
    ) -> tuple[KundliSnapshotRecord, bool]:
        """Insert snapshot with ON CONFLICT DO NOTHING; return (record, created)."""
        ...


class ExtendedKundliRepository(KundliRepository, Protocol):
    async def get_by_id_for_update(
        self, kundli_id: str
    ) -> KundliSnapshotRecord | None: ...

    async def update_chart_image(
        self,
        kundli_id: str,
        media_id: str,
        version: int,
        updated_at: datetime,
    ) -> None: ...

    async def count_total(self) -> int: ...


class DailyTransitRepository(Protocol):
    async def get_by_date(self, transit_date_ist: date) -> dict[str, Any] | None: ...

    async def upsert(
        self,
        transit_date_ist: date,
        source_provider: str,
        positions_json: dict[str, Any],
        ayanamsa: str = "lahiri",
    ) -> None: ...


class ExtendedDailyTransitRepository(DailyTransitRepository, Protocol):
    async def get_latest_date(self) -> date | None: ...

    async def prune_older_than(self, cutoff_date: date) -> int: ...


class QuotaCounterRepository(Protocol):
    async def get_counter(
        self, period_type: str, period_key: str, provider_name: str
    ) -> QuotaCounterRecord: ...

    async def increment(
        self,
        period_type: str,
        period_key: str,
        provider_name: str,
        *,
        call_delta: int = 0,
        error_delta: int = 0,
        fallback_delta: int = 0,
    ) -> QuotaCounterRecord: ...

    async def mark_alert_sent(
        self,
        period_type: str,
        period_key: str,
        provider_name: str,
        *,
        threshold: int,
    ) -> bool:
        """Atomically set alert_75_sent or alert_90_sent; return True if flipped."""
        ...


class ExtendedQuotaCounterRepository(QuotaCounterRepository, Protocol):
    async def list_for_period(
        self, period_type: str, period_key: str
    ) -> list[QuotaCounterRecord]: ...


class UnitOfWork(Protocol):
    @property
    def kundlis(self) -> KundliRepository: ...

    @property
    def daily_transits(self) -> DailyTransitRepository: ...

    @property
    def quota_counters(self) -> QuotaCounterRepository: ...

    async def __aenter__(self) -> UnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class ExtendedUnitOfWork(Protocol):
    @property
    def kundlis(self) -> ExtendedKundliRepository: ...

    @property
    def daily_transits(self) -> ExtendedDailyTransitRepository: ...

    @property
    def quota_counters(self) -> ExtendedQuotaCounterRepository: ...

    async def __aenter__(self) -> ExtendedUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
