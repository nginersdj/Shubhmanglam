"""Async SQLAlchemy repository implementations for db_voice."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from voice_speech.adapters.db.models import (
    DailyVoiceCounterModel,
    PersonaProfileModel,
    SttDedupLeaseModel,
    SttTranscriptCacheModel,
    VoiceProviderHealthModel,
    VoiceUsageLogModel,
)
from voice_speech.domain.budget_rules import can_reserve_tts
from voice_speech.domain.entities import (
    DailyVoiceCounter,
    PersonaProfile,
    SttCacheEntry,
    VoiceProviderHealth,
    VoiceUsageLog,
)
from voice_speech.domain.state_machine import ProviderHealthState, VoiceStatus


def _to_persona(row: PersonaProfileModel) -> PersonaProfile:
    return PersonaProfile(
        persona_id=row.persona_id,
        display_name=row.display_name,
        is_default=row.is_default,
        is_active=row.is_active,
        tone_description=row.tone_description,
        speaking_pace=Decimal(str(row.speaking_pace)),
        pronunciation_dict_json=dict(row.pronunciation_dict_json),
        pause_timings_json=dict(row.pause_timings_json),
        language_rules_json=dict(row.language_rules_json),
        provider_voice_map_json=dict(row.provider_voice_map_json),
        updated_by=row.updated_by,
    )


def _to_stt_cache(row: SttTranscriptCacheModel) -> SttCacheEntry:
    return SttCacheEntry(
        audio_media_id=row.audio_media_id,
        status=VoiceStatus(row.status),
        transcript=row.transcript,
        detected_language=row.detected_language,
        audio_duration_sec=(
            Decimal(str(row.audio_duration_sec))
            if row.audio_duration_sec is not None
            else None
        ),
        provider_id=row.provider_id,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


def _to_counter(row: DailyVoiceCounterModel) -> DailyVoiceCounter:
    return DailyVoiceCounter(
        ist_date=row.ist_date,
        tts_chars_used_total=row.tts_chars_used_total,
        tts_chars_used_paid=row.tts_chars_used_paid,
        tts_chars_used_free=row.tts_chars_used_free,
        stt_seconds_used=Decimal(str(row.stt_seconds_used)),
        tts_requests_count=row.tts_requests_count,
        stt_requests_count=row.stt_requests_count,
        estimated_cost_usd_micros=row.estimated_cost_usd_micros,
    )


def _to_provider_health(row: VoiceProviderHealthModel) -> VoiceProviderHealth:
    return VoiceProviderHealth(
        provider_id=row.provider_id,
        operation=row.operation,
        state=ProviderHealthState(row.state),
        consecutive_failures=row.consecutive_failures,
        cooldown_until=row.cooldown_until,
        last_error_code=row.last_error_code,
    )


class SqlAlchemyPersonaRepo:
    """Postgres repository for persona_profiles."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_default(self) -> PersonaProfile | None:
        stmt = select(PersonaProfileModel).where(
            PersonaProfileModel.is_default.is_(True)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_persona(row) if row is not None else None

    async def get_by_id(self, persona_id: str) -> PersonaProfile | None:
        row = await self._session.get(PersonaProfileModel, persona_id)
        return _to_persona(row) if row is not None else None

    async def list_all(self) -> list[PersonaProfile]:
        stmt = select(PersonaProfileModel).order_by(PersonaProfileModel.persona_id)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_persona(r) for r in rows]

    async def upsert(self, profile: PersonaProfile) -> PersonaProfile:
        now = datetime.now(UTC)
        if profile.is_default:
            await self._session.execute(
                update(PersonaProfileModel)
                .where(
                    PersonaProfileModel.is_default.is_(True),
                    PersonaProfileModel.persona_id != profile.persona_id,
                )
                .values(is_default=False, updated_at=now)
            )
        insert_stmt = pg_insert(PersonaProfileModel).values(
            persona_id=profile.persona_id,
            display_name=profile.display_name,
            is_default=profile.is_default,
            is_active=profile.is_active,
            tone_description=profile.tone_description,
            speaking_pace=profile.speaking_pace,
            pronunciation_dict_json=profile.pronunciation_dict_json,
            pause_timings_json=profile.pause_timings_json,
            language_rules_json=profile.language_rules_json,
            provider_voice_map_json=profile.provider_voice_map_json,
            updated_at=now,
            updated_by=profile.updated_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["persona_id"],
            set_={
                "display_name": insert_stmt.excluded.display_name,
                "is_default": insert_stmt.excluded.is_default,
                "is_active": insert_stmt.excluded.is_active,
                "tone_description": insert_stmt.excluded.tone_description,
                "speaking_pace": insert_stmt.excluded.speaking_pace,
                "pronunciation_dict_json": insert_stmt.excluded.pronunciation_dict_json,
                "pause_timings_json": insert_stmt.excluded.pause_timings_json,
                "language_rules_json": insert_stmt.excluded.language_rules_json,
                "provider_voice_map_json": insert_stmt.excluded.provider_voice_map_json,
                "updated_at": insert_stmt.excluded.updated_at,
                "updated_by": insert_stmt.excluded.updated_by,
            },
        )
        await self._session.execute(stmt)
        return profile


class SqlAlchemySttCacheRepo:
    """Postgres repository for stt_transcript_cache and stt_dedup_leases."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_unexpired(
        self,
        audio_media_id: str,
        *,
        now: datetime,
    ) -> SttCacheEntry | None:
        stmt = select(SttTranscriptCacheModel).where(
            SttTranscriptCacheModel.audio_media_id == audio_media_id,
            SttTranscriptCacheModel.expires_at > now,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_stt_cache(row) if row is not None else None

    async def upsert_if_absent(self, entry: SttCacheEntry) -> None:
        insert_stmt = pg_insert(SttTranscriptCacheModel).values(
            audio_media_id=entry.audio_media_id,
            status=entry.status.value,
            transcript=entry.transcript,
            detected_language=entry.detected_language,
            audio_duration_sec=entry.audio_duration_sec,
            provider_id=entry.provider_id,
            expires_at=entry.expires_at,
            created_at=entry.created_at,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["audio_media_id"],
            set_={
                "status": insert_stmt.excluded.status,
                "transcript": insert_stmt.excluded.transcript,
                "detected_language": insert_stmt.excluded.detected_language,
                "audio_duration_sec": insert_stmt.excluded.audio_duration_sec,
                "provider_id": insert_stmt.excluded.provider_id,
                "expires_at": insert_stmt.excluded.expires_at,
                "created_at": insert_stmt.excluded.created_at,
            },
            where=SttTranscriptCacheModel.expires_at <= insert_stmt.excluded.created_at,
        )
        await self._session.execute(stmt)

    async def acquire_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
        now: datetime,
        expires_at: datetime,
    ) -> bool:
        insert_stmt = pg_insert(SttDedupLeaseModel).values(
            audio_media_id=audio_media_id,
            holder_id=holder_id,
            expires_at=expires_at,
            created_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["audio_media_id"],
            set_={
                "holder_id": insert_stmt.excluded.holder_id,
                "expires_at": insert_stmt.excluded.expires_at,
                "created_at": insert_stmt.excluded.created_at,
            },
            where=or_(
                SttDedupLeaseModel.expires_at <= now,
                SttDedupLeaseModel.holder_id == holder_id,
            ),
        ).returning(SttDedupLeaseModel.holder_id)
        result = await self._session.execute(stmt)
        owner = result.scalar_one_or_none()
        return owner == holder_id

    async def release_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
    ) -> None:
        stmt = delete(SttDedupLeaseModel).where(
            SttDedupLeaseModel.audio_media_id == audio_media_id,
            SttDedupLeaseModel.holder_id == holder_id,
        )
        await self._session.execute(stmt)


class SqlAlchemyBudgetCounterRepo:
    """Postgres repository for daily_voice_counters."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_for_date(self, ist_date: date) -> DailyVoiceCounter | None:
        row = await self._session.get(DailyVoiceCounterModel, ist_date)
        return _to_counter(row) if row is not None else None

    async def _lock_or_create_row(self, ist_date: date) -> DailyVoiceCounterModel:
        ensure_stmt = (
            pg_insert(DailyVoiceCounterModel)
            .values(ist_date=ist_date, updated_at=datetime.now(UTC))
            .on_conflict_do_nothing(index_elements=["ist_date"])
        )
        await self._session.execute(ensure_stmt)
        lock_stmt = (
            select(DailyVoiceCounterModel)
            .where(DailyVoiceCounterModel.ist_date == ist_date)
            .with_for_update()
        )
        return (await self._session.execute(lock_stmt)).scalar_one()

    async def reserve_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        daily_cap: int,
        paid_reserve_pct: int,
    ) -> bool:
        row = await self._lock_or_create_row(ist_date)
        if not can_reserve_tts(
            priority=priority,
            used_total=int(row.tts_chars_used_total),
            reserved_chars=reserved_chars,
            daily_cap=daily_cap,
            paid_reserve_pct=paid_reserve_pct,
        ):
            return False
        chars = max(0, reserved_chars)
        row.tts_chars_used_total = int(row.tts_chars_used_total) + chars
        if priority == "paid":
            row.tts_chars_used_paid = int(row.tts_chars_used_paid) + chars
        else:
            row.tts_chars_used_free = int(row.tts_chars_used_free) + chars
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return True

    async def refund_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        cost_usd_micros: int = 0,
    ) -> DailyVoiceCounter:
        row = await self._lock_or_create_row(ist_date)
        chars = max(0, reserved_chars)
        row.tts_chars_used_total = max(0, int(row.tts_chars_used_total) - chars)
        if priority == "paid":
            row.tts_chars_used_paid = max(0, int(row.tts_chars_used_paid) - chars)
        else:
            row.tts_chars_used_free = max(0, int(row.tts_chars_used_free) - chars)
        row.estimated_cost_usd_micros = int(row.estimated_cost_usd_micros) + max(
            0, cost_usd_micros
        )
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_counter(row)

    async def reconcile_tts_commit(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        final_chars: int,
        priority: str,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        row = await self._lock_or_create_row(ist_date)
        delta = max(0, final_chars) - max(0, reserved_chars)
        row.tts_chars_used_total = max(0, int(row.tts_chars_used_total) + delta)
        if priority == "paid":
            row.tts_chars_used_paid = max(0, int(row.tts_chars_used_paid) + delta)
        else:
            row.tts_chars_used_free = max(0, int(row.tts_chars_used_free) + delta)
        row.tts_requests_count = int(row.tts_requests_count) + 1
        row.estimated_cost_usd_micros = int(row.estimated_cost_usd_micros) + max(
            0, cost_usd_micros
        )
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_counter(row)

    async def record_stt_usage(
        self,
        ist_date: date,
        *,
        seconds_used: Decimal,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        now = datetime.now(UTC)
        insert_stmt = pg_insert(DailyVoiceCounterModel).values(
            ist_date=ist_date,
            stt_seconds_used=seconds_used,
            stt_requests_count=1,
            estimated_cost_usd_micros=cost_usd_micros,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["ist_date"],
            set_={
                "stt_seconds_used": (
                    DailyVoiceCounterModel.stt_seconds_used + seconds_used
                ),
                "stt_requests_count": (DailyVoiceCounterModel.stt_requests_count + 1),
                "estimated_cost_usd_micros": (
                    DailyVoiceCounterModel.estimated_cost_usd_micros + cost_usd_micros
                ),
                "updated_at": now,
            },
        ).returning(DailyVoiceCounterModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return _to_counter(row)

    async def record_failed_cost(
        self,
        ist_date: date,
        *,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        now = datetime.now(UTC)
        cost = max(0, cost_usd_micros)
        insert_stmt = pg_insert(DailyVoiceCounterModel).values(
            ist_date=ist_date,
            estimated_cost_usd_micros=cost,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["ist_date"],
            set_={
                "estimated_cost_usd_micros": (
                    DailyVoiceCounterModel.estimated_cost_usd_micros + cost
                ),
                "updated_at": now,
            },
        ).returning(DailyVoiceCounterModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return _to_counter(row)


class SqlAlchemyUsageLogRepo:
    """Postgres repository for voice_usage_logs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, entry: VoiceUsageLog) -> None:
        model = VoiceUsageLogModel(
            log_id=entry.log_id,
            operation=entry.operation,
            status=entry.status.value,
            provider_id=entry.provider_id,
            priority=entry.priority,
            language=entry.language,
            persona_id=entry.persona_id,
            chars_billed=entry.chars_billed,
            audio_duration_sec=entry.audio_duration_sec,
            estimated_cost_usd_micros=entry.estimated_cost_usd_micros,
            latency_ms=entry.latency_ms,
            attempts_count=entry.attempts_count,
            from_cache=entry.from_cache,
            trace_id=entry.trace_id,
            turn_id=entry.turn_id,
            part_index=entry.part_index,
            created_at=entry.created_at,
        )
        self._session.add(model)

    async def get_stt_cache_hit_rate(
        self,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> float:
        stmt = select(
            func.count().label("total"),
            func.sum(case((VoiceUsageLogModel.from_cache.is_(True), 1), else_=0)).label(
                "hits"
            ),
        ).where(
            VoiceUsageLogModel.operation == "stt",
            VoiceUsageLogModel.created_at >= start_utc,
            VoiceUsageLogModel.created_at < end_utc,
        )
        row = (await self._session.execute(stmt)).one()
        total = int(row.total or 0)
        if total == 0:
            return 0.0
        return float(row.hits or 0) / float(total)


class SqlAlchemyProviderHealthRepo:
    """Postgres repository for voice_provider_health."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_all(self, operation: str | None = None) -> list[VoiceProviderHealth]:
        stmt = select(VoiceProviderHealthModel)
        if operation is not None:
            stmt = stmt.where(VoiceProviderHealthModel.operation == operation)
        stmt = stmt.order_by(VoiceProviderHealthModel.provider_id)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_provider_health(r) for r in rows]

    async def get(self, provider_id: str) -> VoiceProviderHealth | None:
        row = await self._session.get(VoiceProviderHealthModel, provider_id)
        return _to_provider_health(row) if row is not None else None

    async def upsert(self, health: VoiceProviderHealth) -> None:
        now = datetime.now(UTC)
        insert_stmt = pg_insert(VoiceProviderHealthModel).values(
            provider_id=health.provider_id,
            operation=health.operation,
            state=health.state.value,
            consecutive_failures=health.consecutive_failures,
            cooldown_until=health.cooldown_until,
            last_error_code=health.last_error_code,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["provider_id"],
            set_={
                "operation": insert_stmt.excluded.operation,
                "state": insert_stmt.excluded.state,
                "consecutive_failures": insert_stmt.excluded.consecutive_failures,
                "cooldown_until": insert_stmt.excluded.cooldown_until,
                "last_error_code": insert_stmt.excluded.last_error_code,
                "updated_at": insert_stmt.excluded.updated_at,
            },
        )
        await self._session.execute(stmt)
