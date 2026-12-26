"""Repository and UnitOfWork protocols for db_voice."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import TracebackType
from typing import Protocol

from voice_speech.domain.entities import (
    DailyVoiceCounter,
    PersonaProfile,
    SttCacheEntry,
    VoiceProviderHealth,
    VoiceUsageLog,
)


class PersonaRepo(Protocol):
    async def get_default(self) -> PersonaProfile | None: ...
    async def get_by_id(self, persona_id: str) -> PersonaProfile | None: ...
    async def list_all(self) -> list[PersonaProfile]: ...
    async def upsert(self, profile: PersonaProfile) -> PersonaProfile: ...


class SttCacheRepo(Protocol):
    async def get_unexpired(
        self,
        audio_media_id: str,
        *,
        now: datetime,
    ) -> SttCacheEntry | None: ...

    async def upsert_if_absent(self, entry: SttCacheEntry) -> None: ...

    async def acquire_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
        now: datetime,
        expires_at: datetime,
    ) -> bool: ...

    async def release_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
    ) -> None: ...


class BudgetCounterRepo(Protocol):
    async def get_for_date(self, ist_date: date) -> DailyVoiceCounter | None: ...

    async def reserve_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        daily_cap: int,
        paid_reserve_pct: int,
    ) -> bool: ...

    async def refund_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        cost_usd_micros: int = 0,
    ) -> DailyVoiceCounter: ...

    async def reconcile_tts_commit(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        final_chars: int,
        priority: str,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter: ...

    async def record_stt_usage(
        self,
        ist_date: date,
        *,
        seconds_used: Decimal,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter: ...

    async def record_failed_cost(
        self,
        ist_date: date,
        *,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter: ...


class UsageLogRepo(Protocol):
    async def insert(self, entry: VoiceUsageLog) -> None: ...

    async def get_stt_cache_hit_rate(
        self,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> float: ...


class ProviderHealthRepo(Protocol):
    async def get_all(
        self, operation: str | None = None
    ) -> list[VoiceProviderHealth]: ...
    async def get(self, provider_id: str) -> VoiceProviderHealth | None: ...
    async def upsert(self, health: VoiceProviderHealth) -> None: ...


class VoiceUnitOfWork(Protocol):
    @property
    def personas(self) -> PersonaRepo: ...

    @property
    def stt_cache(self) -> SttCacheRepo: ...

    @property
    def budget_counters(self) -> BudgetCounterRepo: ...

    @property
    def usage_logs(self) -> UsageLogRepo: ...

    @property
    def provider_health(self) -> ProviderHealthRepo: ...

    async def __aenter__(self) -> VoiceUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
