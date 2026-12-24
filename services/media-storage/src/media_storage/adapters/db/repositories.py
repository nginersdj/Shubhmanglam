"""Async PostgreSQL repository implementations for media-storage."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from media_storage.adapters.db.models import (
    IdempotencyRecordModel,
    MediaRecordModel,
    TempAccessLinkModel,
)
from media_storage.domain.entities import (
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

    async def delete_by_media_id(self, media_id: str) -> bool:
        stmt = (
            delete(TempAccessLinkModel)
            .where(TempAccessLinkModel.media_id == media_id)
            .returning(TempAccessLinkModel.media_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None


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
