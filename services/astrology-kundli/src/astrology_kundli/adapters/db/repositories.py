"""Async SQLAlchemy repository implementations for db_astrology."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from astrology_kundli.adapters.db.models import (
    ApiQuotaCounterModel,
    DailyTransitCacheModel,
    KundliSnapshotModel,
)
from astrology_kundli.domain.entities import (
    KundliSnapshotRecord,
    QuotaCounterRecord,
    TimeAccuracy,
)
from astrology_kundli.domain.fingerprint import parse_hms


def _to_record(model: KundliSnapshotModel) -> KundliSnapshotRecord:
    return KundliSnapshotRecord(
        kundli_id=model.kundli_id,
        birth_fingerprint=model.birth_fingerprint,
        birth_date=model.birth_date,
        birth_time=model.birth_time.strftime("%H:%M:%S"),
        time_accuracy=cast(TimeAccuracy, model.time_accuracy),
        latitude=float(model.latitude),
        longitude=float(model.longitude),
        timezone=model.timezone,
        ayanamsa=model.ayanamsa,
        source_provider=model.source_provider,
        boundary_caution=model.boundary_caution,
        boundary_caution_reasons=list(model.boundary_caution_reasons),
        raw_positions_json=dict(model.raw_positions_json),
        chart_data_json=dict(model.chart_data_json),
        chart_image_media_id=model.chart_image_media_id,
        chart_image_version=model.chart_image_version,
        chart_image_updated_at=model.chart_image_updated_at,
        created_at=model.created_at,
    )


def _to_quota_record(model: ApiQuotaCounterModel) -> QuotaCounterRecord:
    return QuotaCounterRecord(
        period_type=model.period_type,
        period_key=model.period_key,
        provider_name=model.provider_name,
        call_count=model.call_count,
        error_count=model.error_count,
        fallback_count=model.fallback_count,
        alert_75_sent=model.alert_75_sent,
        alert_90_sent=model.alert_90_sent,
    )


class SqlAlchemyKundliRepository:
    """Async repository for kundli_snapshots."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_fingerprint(
        self, birth_fingerprint: str
    ) -> KundliSnapshotRecord | None:
        stmt = select(KundliSnapshotModel).where(
            KundliSnapshotModel.birth_fingerprint == birth_fingerprint
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_record(row) if row is not None else None

    async def get_by_id(self, kundli_id: str) -> KundliSnapshotRecord | None:
        stmt = select(KundliSnapshotModel).where(
            KundliSnapshotModel.kundli_id == kundli_id
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_record(row) if row is not None else None

    async def get_by_id_for_update(self, kundli_id: str) -> KundliSnapshotRecord | None:
        stmt = (
            select(KundliSnapshotModel)
            .where(KundliSnapshotModel.kundli_id == kundli_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_record(row) if row is not None else None

    async def update_chart_image(
        self,
        kundli_id: str,
        media_id: str,
        version: int,
        updated_at: datetime,
    ) -> None:
        stmt = (
            update(KundliSnapshotModel)
            .where(KundliSnapshotModel.kundli_id == kundli_id)
            .values(
                chart_image_media_id=media_id,
                chart_image_version=version,
                chart_image_updated_at=updated_at,
            )
        )
        await self._session.execute(stmt)

    async def count_total(self) -> int:
        stmt = select(func.count()).select_from(KundliSnapshotModel)
        count = (await self._session.execute(stmt)).scalar_one()
        return int(count)

    async def insert_if_absent(
        self, record: KundliSnapshotRecord
    ) -> tuple[KundliSnapshotRecord, bool]:
        hh, mm, ss = parse_hms(record.birth_time)
        stmt = (
            pg_insert(KundliSnapshotModel)
            .values(
                kundli_id=record.kundli_id,
                birth_fingerprint=record.birth_fingerprint,
                birth_date=record.birth_date,
                birth_time=time(hh, mm, ss),
                time_accuracy=record.time_accuracy,
                latitude=Decimal(f"{record.latitude:.4f}"),
                longitude=Decimal(f"{record.longitude:.4f}"),
                timezone=record.timezone,
                ayanamsa=record.ayanamsa,
                source_provider=record.source_provider,
                boundary_caution=record.boundary_caution,
                boundary_caution_reasons=list(record.boundary_caution_reasons),
                raw_positions_json=dict(record.raw_positions_json),
                chart_data_json=dict(record.chart_data_json),
                chart_image_media_id=record.chart_image_media_id,
                chart_image_version=record.chart_image_version,
                chart_image_updated_at=record.chart_image_updated_at,
            )
            .on_conflict_do_nothing(index_elements=["birth_fingerprint"])
            .returning(KundliSnapshotModel.kundli_id)
        )
        inserted_id = (await self._session.execute(stmt)).scalar_one_or_none()
        existing = await self.get_by_fingerprint(record.birth_fingerprint)
        if existing is None:
            raise RuntimeError("Failed to read kundli snapshot after insert_if_absent")
        return existing, inserted_id is not None


class SqlAlchemyDailyTransitRepository:
    """Async repository for daily_transit_cache."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_date(self, transit_date_ist: date) -> dict[str, Any] | None:
        stmt = select(DailyTransitCacheModel).where(
            DailyTransitCacheModel.transit_date_ist == transit_date_ist
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return dict(row.positions_json) if row is not None else None

    async def upsert(
        self,
        transit_date_ist: date,
        source_provider: str,
        positions_json: dict[str, Any],
        ayanamsa: str = "lahiri",
    ) -> None:
        now = datetime.now(UTC)
        insert_stmt = pg_insert(DailyTransitCacheModel).values(
            transit_date_ist=transit_date_ist,
            ayanamsa=ayanamsa,
            source_provider=source_provider,
            positions_json=dict(positions_json),
            fetched_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["transit_date_ist"],
            set_={
                "ayanamsa": insert_stmt.excluded.ayanamsa,
                "source_provider": insert_stmt.excluded.source_provider,
                "positions_json": insert_stmt.excluded.positions_json,
                "fetched_at": insert_stmt.excluded.fetched_at,
            },
        )
        await self._session.execute(stmt)

    async def get_latest_date(self) -> date | None:
        stmt = select(func.max(DailyTransitCacheModel.transit_date_ist))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def prune_older_than(self, cutoff_date: date) -> int:
        stmt = delete(DailyTransitCacheModel).where(
            DailyTransitCacheModel.transit_date_ist < cutoff_date
        )
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        return int(result.rowcount or 0)


class SqlAlchemyQuotaCounterRepository:
    """Async repository for api_quota_counters."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_counter(
        self, period_type: str, period_key: str, provider_name: str
    ) -> QuotaCounterRecord:
        stmt = select(ApiQuotaCounterModel).where(
            ApiQuotaCounterModel.period_type == period_type,
            ApiQuotaCounterModel.period_key == period_key,
            ApiQuotaCounterModel.provider_name == provider_name,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return QuotaCounterRecord(
                period_type=period_type,
                period_key=period_key,
                provider_name=provider_name,
            )
        return _to_quota_record(row)

    async def list_for_period(
        self, period_type: str, period_key: str
    ) -> list[QuotaCounterRecord]:
        stmt = select(ApiQuotaCounterModel).where(
            ApiQuotaCounterModel.period_type == period_type,
            ApiQuotaCounterModel.period_key == period_key,
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_quota_record(row) for row in rows]

    async def increment(
        self,
        period_type: str,
        period_key: str,
        provider_name: str,
        *,
        call_delta: int = 0,
        error_delta: int = 0,
        fallback_delta: int = 0,
    ) -> QuotaCounterRecord:
        now = datetime.now(UTC)
        insert_stmt = pg_insert(ApiQuotaCounterModel).values(
            period_type=period_type,
            period_key=period_key,
            provider_name=provider_name,
            call_count=call_delta,
            error_count=error_delta,
            fallback_count=fallback_delta,
            alert_75_sent=False,
            alert_90_sent=False,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["period_type", "period_key", "provider_name"],
            set_={
                "call_count": ApiQuotaCounterModel.call_count + call_delta,
                "error_count": ApiQuotaCounterModel.error_count + error_delta,
                "fallback_count": ApiQuotaCounterModel.fallback_count + fallback_delta,
                "updated_at": now,
            },
        ).returning(ApiQuotaCounterModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return _to_quota_record(row)

    async def mark_alert_sent(
        self,
        period_type: str,
        period_key: str,
        provider_name: str,
        *,
        threshold: int,
    ) -> bool:
        if threshold not in (75, 90):
            return False

        # Ensure row exists before atomic flip
        ensure_stmt = (
            pg_insert(ApiQuotaCounterModel)
            .values(
                period_type=period_type,
                period_key=period_key,
                provider_name=provider_name,
                call_count=0,
                error_count=0,
                fallback_count=0,
                alert_75_sent=False,
                alert_90_sent=False,
                updated_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(
                index_elements=["period_type", "period_key", "provider_name"]
            )
        )
        await self._session.execute(ensure_stmt)

        col = (
            ApiQuotaCounterModel.alert_75_sent
            if threshold == 75
            else ApiQuotaCounterModel.alert_90_sent
        )
        col_name = "alert_75_sent" if threshold == 75 else "alert_90_sent"
        upd_stmt = (
            update(ApiQuotaCounterModel)
            .where(
                ApiQuotaCounterModel.period_type == period_type,
                ApiQuotaCounterModel.period_key == period_key,
                ApiQuotaCounterModel.provider_name == provider_name,
                col.is_(False),
            )
            .values(**{col_name: True, "updated_at": datetime.now(UTC)})
            .returning(ApiQuotaCounterModel.period_key)
        )
        flipped = (await self._session.execute(upd_stmt)).scalar_one_or_none()
        return flipped is not None
