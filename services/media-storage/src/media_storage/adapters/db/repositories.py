"""Async PostgreSQL repository implementations for media-storage."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from media_storage.adapters.db.models import (
    CleanupRunModel,
    IdempotencyRecordModel,
    MediaRecordModel,
    TempAccessLinkModel,
)
from media_storage.domain.entities import (
    CategoryUsage,
    CleanupRun,
    CleanupRunSummary,
    IdempotencyRecord,
    MediaRecord,
    TempAccessLink,
)
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.ports.repositories import DuplicateIdempotencyKeyError


def _to_media_entity(row: MediaRecordModel) -> MediaRecord:
    return MediaRecord(
        media_id=row.media_id,
        category=row.category,
        status=MediaLifecycleStatus(row.status),
        file_type=row.file_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256.strip(),
        storage_backend=row.storage_backend,
        storage_key=row.storage_key,
        source_mode=row.source_mode,
        ttl_seconds=row.ttl_seconds,
        expires_at=row.expires_at,
        created_at=row.created_at,
        deleted_at=row.deleted_at,
        updated_at=row.updated_at,
    )


def _to_temp_link_entity(row: TempAccessLinkModel) -> TempAccessLink:
    return TempAccessLink(
        media_id=row.media_id,
        token=row.token,
        issued_at=row.issued_at,
        expires_at=row.expires_at,
        last_extended_at=row.last_extended_at,
        access_count=row.access_count,
    )


def _to_idempotency_entity(row: IdempotencyRecordModel) -> IdempotencyRecord:
    return IdempotencyRecord(
        idempotency_key=row.idempotency_key,
        operation=row.operation,
        request_hash=row.request_hash.strip(),
        http_status=row.http_status,
        response_json=dict(row.response_json),
        created_at=row.created_at,
    )


def _to_cleanup_run_entity(row: CleanupRunModel) -> CleanupRun:
    return CleanupRun(
        run_id=row.run_id,
        scheduled_for=row.scheduled_for,
        status=row.status,
        locked_until=row.locked_until,
        attempts=row.attempts,
        files_deleted=row.files_deleted,
        bytes_reclaimed=row.bytes_reclaimed,
        error_count=row.error_count,
        started_at=row.started_at,
        finished_at=row.finished_at,
        last_error=row.last_error,
    )


class SqlAlchemyMediaRepository:
    """PostgreSQL implementation of MediaRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: MediaRecord) -> None:
        model = MediaRecordModel(
            media_id=record.media_id,
            category=record.category,
            status=record.status.value,
            file_type=record.file_type,
            size_bytes=record.size_bytes,
            sha256=record.sha256,
            storage_backend=record.storage_backend,
            storage_key=record.storage_key,
            source_mode=record.source_mode,
            ttl_seconds=record.ttl_seconds,
            expires_at=record.expires_at,
            created_at=record.created_at,
            deleted_at=record.deleted_at,
            updated_at=record.updated_at,
        )
        self._session.add(model)

    async def get(self, media_id: str) -> MediaRecord | None:
        stmt = select(MediaRecordModel).where(MediaRecordModel.media_id == media_id)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_media_entity(row) if row is not None else None

    async def get_for_update(self, media_id: str) -> MediaRecord | None:
        stmt = (
            select(MediaRecordModel)
            .where(MediaRecordModel.media_id == media_id)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_media_entity(row) if row is not None else None

    async def update_status(
        self,
        media_id: str,
        *,
        status: MediaLifecycleStatus,
        deleted_at: datetime,
        updated_at: datetime,
    ) -> None:
        stmt = (
            update(MediaRecordModel)
            .where(MediaRecordModel.media_id == media_id)
            .values(
                status=status.value,
                deleted_at=deleted_at,
                updated_at=updated_at,
            )
        )
        await self._session.execute(stmt)

    async def get_active_usage_by_category(
        self,
        now_utc: datetime,
    ) -> dict[str, CategoryUsage]:
        stmt = (
            select(
                MediaRecordModel.category,
                func.count(MediaRecordModel.media_id),
                func.coalesce(func.sum(MediaRecordModel.size_bytes), 0),
            )
            .where(
                MediaRecordModel.status == MediaLifecycleStatus.ACTIVE.value,
                or_(
                    MediaRecordModel.expires_at.is_(None),
                    MediaRecordModel.expires_at > now_utc,
                ),
            )
            .group_by(MediaRecordModel.category)
        )
        result = await self._session.execute(stmt)
        return {
            str(row[0]): CategoryUsage(count=int(row[1]), bytes=int(row[2]))
            for row in result.all()
        }

    async def list_expired_active(
        self,
        now_utc: datetime,
        *,
        limit: int = 100,
        exclude_ids: frozenset[str] = frozenset(),
    ) -> list[MediaRecord]:
        stmt = select(MediaRecordModel).where(
            MediaRecordModel.status == MediaLifecycleStatus.ACTIVE.value,
            MediaRecordModel.expires_at.is_not(None),
            MediaRecordModel.expires_at <= now_utc,
        )
        if exclude_ids:
            stmt = stmt.where(MediaRecordModel.media_id.not_in(exclude_ids))
        stmt = stmt.order_by(
            MediaRecordModel.expires_at.asc(),
            MediaRecordModel.media_id.asc(),
        ).limit(limit)
        result = await self._session.execute(stmt)
        return [_to_media_entity(row) for row in result.scalars().all()]


class SqlAlchemyTempLinkRepository:
    """PostgreSQL implementation of TempLinkRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_media_id(self, media_id: str) -> TempAccessLink | None:
        stmt = select(TempAccessLinkModel).where(
            TempAccessLinkModel.media_id == media_id
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_temp_link_entity(row) if row is not None else None

    async def upsert(self, link: TempAccessLink) -> None:
        insert_stmt = pg_insert(TempAccessLinkModel).values(
            media_id=link.media_id,
            token=link.token,
            issued_at=link.issued_at,
            expires_at=link.expires_at,
            last_extended_at=link.last_extended_at,
            access_count=link.access_count,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["media_id"],
            set_={
                "token": insert_stmt.excluded.token,
                "issued_at": insert_stmt.excluded.issued_at,
                "expires_at": insert_stmt.excluded.expires_at,
                "last_extended_at": insert_stmt.excluded.last_extended_at,
                "access_count": insert_stmt.excluded.access_count,
            },
        )
        await self._session.execute(stmt)

    async def get_with_media_by_token(
        self,
        token: str,
    ) -> tuple[TempAccessLink, MediaRecord] | None:
        stmt = (
            select(TempAccessLinkModel, MediaRecordModel)
            .join(
                MediaRecordModel,
                TempAccessLinkModel.media_id == MediaRecordModel.media_id,
            )
            .where(TempAccessLinkModel.token == token)
        )
        result = await self._session.execute(stmt)
        row = result.one_or_none()
        if row is None:
            return None
        return _to_temp_link_entity(row[0]), _to_media_entity(row[1])

    async def increment_access_count(self, media_id: str) -> None:
        stmt = (
            update(TempAccessLinkModel)
            .where(TempAccessLinkModel.media_id == media_id)
            .values(access_count=TempAccessLinkModel.access_count + 1)
        )
        await self._session.execute(stmt)

    async def count_active(self, now_utc: datetime) -> int:
        stmt = (
            select(func.count())
            .select_from(TempAccessLinkModel)
            .where(TempAccessLinkModel.expires_at > now_utc)
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def delete_by_media_id(self, media_id: str) -> bool:
        stmt = (
            delete(TempAccessLinkModel)
            .where(TempAccessLinkModel.media_id == media_id)
            .returning(TempAccessLinkModel.media_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def delete_expired_before(self, cutoff_utc: datetime) -> int:
        stmt = delete(TempAccessLinkModel).where(
            TempAccessLinkModel.expires_at < cutoff_utc
        )
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        return int(result.rowcount or 0)


class SqlAlchemyCleanupRunRepository:
    """PostgreSQL implementation of CleanupRunRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest(self) -> CleanupRunSummary | None:
        stmt = (
            select(CleanupRunModel)
            .order_by(CleanupRunModel.scheduled_for.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return CleanupRunSummary(
            run_id=row.run_id,
            scheduled_for=row.scheduled_for,
            status=row.status,
            files_deleted=row.files_deleted,
            bytes_reclaimed=row.bytes_reclaimed,
            error_count=row.error_count,
            started_at=row.started_at,
            finished_at=row.finished_at,
            last_error=row.last_error,
        )

    async def get_by_id(self, run_id: str) -> CleanupRun | None:
        stmt = select(CleanupRunModel).where(CleanupRunModel.run_id == run_id)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_cleanup_run_entity(row) if row is not None else None

    async def ensure_scheduled_run(
        self,
        *,
        run_id: str,
        scheduled_for: datetime,
    ) -> CleanupRun | None:
        stmt = (
            pg_insert(CleanupRunModel)
            .values(
                run_id=run_id,
                scheduled_for=scheduled_for,
                status="pending",
                locked_until=None,
                attempts=0,
                files_deleted=0,
                bytes_reclaimed=0,
                error_count=0,
                started_at=None,
                finished_at=None,
                last_error=None,
            )
            .on_conflict_do_nothing(index_elements=["scheduled_for"])
            .returning(CleanupRunModel)
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_cleanup_run_entity(row) if row is not None else None

    async def claim_due_run(
        self,
        *,
        now_utc: datetime,
        lease_until: datetime,
        max_attempts: int = 3,
    ) -> CleanupRun | None:
        select_stmt = (
            select(CleanupRunModel)
            .where(
                CleanupRunModel.attempts < max_attempts,
                or_(
                    and_(
                        CleanupRunModel.status == "pending",
                        CleanupRunModel.scheduled_for <= now_utc,
                    ),
                    and_(
                        CleanupRunModel.status == "running",
                        CleanupRunModel.locked_until.is_not(None),
                        CleanupRunModel.locked_until <= now_utc,
                    ),
                ),
            )
            .order_by(CleanupRunModel.scheduled_for.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        result = await self._session.execute(select_stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        row.status = "running"
        row.locked_until = lease_until
        row.attempts = row.attempts + 1
        if row.started_at is None:
            row.started_at = now_utc
        await self._session.flush()
        return _to_cleanup_run_entity(row)

    async def extend_lease(
        self,
        run_id: str,
        *,
        locked_until: datetime,
    ) -> None:
        stmt = (
            update(CleanupRunModel)
            .where(CleanupRunModel.run_id == run_id)
            .values(locked_until=locked_until)
        )
        await self._session.execute(stmt)

    async def mark_completed(
        self,
        run_id: str,
        *,
        files_deleted: int,
        bytes_reclaimed: int,
        error_count: int,
        finished_at: datetime,
    ) -> None:
        stmt = (
            update(CleanupRunModel)
            .where(CleanupRunModel.run_id == run_id)
            .values(
                status="completed",
                locked_until=None,
                files_deleted=files_deleted,
                bytes_reclaimed=bytes_reclaimed,
                error_count=error_count,
                finished_at=finished_at,
            )
        )
        await self._session.execute(stmt)

    async def mark_failed_attempt(
        self,
        run_id: str,
        *,
        status: str,
        last_error: str,
        finished_at: datetime | None = None,
        files_deleted: int | None = None,
        bytes_reclaimed: int | None = None,
        error_count: int | None = None,
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "locked_until": None,
            "last_error": last_error,
            "finished_at": finished_at,
        }
        if files_deleted is not None:
            values["files_deleted"] = files_deleted
        if bytes_reclaimed is not None:
            values["bytes_reclaimed"] = bytes_reclaimed
        if error_count is not None:
            values["error_count"] = error_count
        stmt = (
            update(CleanupRunModel)
            .where(CleanupRunModel.run_id == run_id)
            .values(**values)
        )
        await self._session.execute(stmt)


class SqlAlchemyIdempotencyRepository:
    """PostgreSQL implementation of IdempotencyRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, idempotency_key: str) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.idempotency_key == idempotency_key
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_idempotency_entity(row) if row is not None else None

    async def add(self, record: IdempotencyRecord) -> None:
        model = IdempotencyRecordModel(
            idempotency_key=record.idempotency_key,
            operation=record.operation,
            request_hash=record.request_hash,
            http_status=record.http_status,
            response_json=record.response_json,
            created_at=record.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise DuplicateIdempotencyKeyError(record.idempotency_key) from exc

    async def delete_created_before(self, cutoff_utc: datetime) -> int:
        stmt = delete(IdempotencyRecordModel).where(
            IdempotencyRecordModel.created_at < cutoff_utc
        )
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        return int(result.rowcount or 0)
