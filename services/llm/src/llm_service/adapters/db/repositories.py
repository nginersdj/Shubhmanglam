"""Async SQLAlchemy repository implementations for db_llm."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from llm_service.adapters.db.models import (
    ProviderKeyModel,
    TaskProfileModel,
    UsageLogModel,
)
from llm_service.domain.entities import (
    ChainTarget,
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
    ThinkingEffort,
)


def _to_task_profile(model: TaskProfileModel) -> TaskProfile:
    return TaskProfile(
        task_type=model.task_type,
        is_enabled=model.is_enabled,
        live_chain=tuple(
            ChainTarget(
                provider=ProviderName(item["provider"]),
                model=str(item["model"]),
            )
            for item in model.live_chain_json
        ),
        offline_chain=tuple(
            ChainTarget(
                provider=ProviderName(item["provider"]),
                model=str(item["model"]),
            )
            for item in model.offline_chain_json
        ),
        default_timeout_sec=model.default_timeout_sec,
        max_timeout_sec=model.max_timeout_sec,
        request_ceiling_sec=model.request_ceiling_sec,
        default_max_output_tokens=model.default_max_output_tokens,
        max_input_chars=model.max_input_chars,
        default_variability=model.default_variability,
        thinking_effort=ThinkingEffort(model.thinking_effort),
        cache_enabled=model.cache_enabled,
        cache_ttl_sec=model.cache_ttl_sec,
    )


def _to_provider_key(model: ProviderKeyModel) -> ProviderKeyRecord:
    return ProviderKeyRecord(
        provider_name=ProviderName(model.provider_name),
        encrypted_api_key=model.encrypted_api_key,
        key_fingerprint=model.key_fingerprint,
        status=ProviderKeyStatus(model.status),
        rotated_at=model.rotated_at,
        updated_by=model.updated_by,
        updated_at=model.updated_at,
    )


class SqlAlchemyTaskProfileRepo:
    """SQLAlchemy implementation of TaskProfileRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_task_type(self, task_type: str) -> TaskProfile | None:
        stmt = select(TaskProfileModel).where(TaskProfileModel.task_type == task_type)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_task_profile(row) if row is not None else None

    async def list_all(self) -> list[TaskProfile]:
        stmt = select(TaskProfileModel).order_by(TaskProfileModel.task_type.asc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_task_profile(r) for r in rows]

    async def upsert(self, profile: TaskProfile, *, updated_by: str) -> None:
        now = datetime.now(UTC)
        live_chain = [
            {"provider": target.provider.value, "model": target.model}
            for target in profile.live_chain
        ]
        offline_chain = [
            {"provider": target.provider.value, "model": target.model}
            for target in profile.offline_chain
        ]
        insert_stmt = pg_insert(TaskProfileModel).values(
            task_type=profile.task_type,
            is_enabled=profile.is_enabled,
            live_chain_json=live_chain,
            offline_chain_json=offline_chain,
            default_timeout_sec=profile.default_timeout_sec,
            max_timeout_sec=profile.max_timeout_sec,
            request_ceiling_sec=profile.request_ceiling_sec,
            default_max_output_tokens=profile.default_max_output_tokens,
            max_input_chars=profile.max_input_chars,
            default_variability=profile.default_variability,
            thinking_effort=profile.thinking_effort.value,
            cache_enabled=profile.cache_enabled,
            cache_ttl_sec=profile.cache_ttl_sec,
            updated_at=now,
            updated_by=updated_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["task_type"],
            set_={
                "is_enabled": insert_stmt.excluded.is_enabled,
                "live_chain_json": insert_stmt.excluded.live_chain_json,
                "offline_chain_json": insert_stmt.excluded.offline_chain_json,
                "default_timeout_sec": insert_stmt.excluded.default_timeout_sec,
                "max_timeout_sec": insert_stmt.excluded.max_timeout_sec,
                "request_ceiling_sec": insert_stmt.excluded.request_ceiling_sec,
                "default_max_output_tokens": (
                    insert_stmt.excluded.default_max_output_tokens
                ),
                "max_input_chars": insert_stmt.excluded.max_input_chars,
                "default_variability": insert_stmt.excluded.default_variability,
                "thinking_effort": insert_stmt.excluded.thinking_effort,
                "cache_enabled": insert_stmt.excluded.cache_enabled,
                "cache_ttl_sec": insert_stmt.excluded.cache_ttl_sec,
                "updated_at": insert_stmt.excluded.updated_at,
                "updated_by": insert_stmt.excluded.updated_by,
            },
        )
        await self._session.execute(stmt)


class SqlAlchemyProviderKeyRepo:
    """SQLAlchemy implementation of ProviderKeyRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_provider(
        self, provider_name: ProviderName
    ) -> ProviderKeyRecord | None:
        stmt = select(ProviderKeyModel).where(
            ProviderKeyModel.provider_name == provider_name.value
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_provider_key(row) if row is not None else None

    async def list_all(self) -> list[ProviderKeyRecord]:
        stmt = select(ProviderKeyModel).order_by(ProviderKeyModel.provider_name.asc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_provider_key(r) for r in rows]

    async def upsert(self, record: ProviderKeyRecord) -> ProviderKeyRecord:
        insert_stmt = pg_insert(ProviderKeyModel).values(
            provider_name=record.provider_name.value,
            encrypted_api_key=record.encrypted_api_key,
            key_fingerprint=record.key_fingerprint,
            status=record.status.value,
            rotated_at=record.rotated_at,
            updated_by=record.updated_by,
            updated_at=record.updated_at,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["provider_name"],
            set_={
                "encrypted_api_key": insert_stmt.excluded.encrypted_api_key,
                "key_fingerprint": insert_stmt.excluded.key_fingerprint,
                "status": insert_stmt.excluded.status,
                "rotated_at": insert_stmt.excluded.rotated_at,
                "updated_by": insert_stmt.excluded.updated_by,
                "updated_at": insert_stmt.excluded.updated_at,
            },
        )
        await self._session.execute(stmt)
        return record

    async def update_status(
        self,
        provider_name: ProviderName,
        status: ProviderKeyStatus,
        *,
        updated_by: str,
        updated_at: datetime,
    ) -> ProviderKeyRecord | None:
        stmt = select(ProviderKeyModel).where(
            ProviderKeyModel.provider_name == provider_name.value
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        row.status = status.value
        row.updated_by = updated_by
        row.updated_at = updated_at
        await self._session.flush()
        return _to_provider_key(row)


class SqlAlchemyUsageLogRepo:
    """SQLAlchemy implementation of UsageLogRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, record: LlmUsageLogRecord) -> None:
        self._session.add(
            UsageLogModel(
                log_id=record.log_id,
                trace_id=record.trace_id,
                turn_id=record.turn_id,
                caller_service=record.caller_service,
                task_type=record.task_type,
                execution_mode=record.execution_mode.value,
                source_tag=record.source_tag,
                provider_used=(
                    record.provider_used.value
                    if record.provider_used is not None
                    else None
                ),
                model_used=record.model_used,
                used_backup=record.used_backup,
                attempts_count=record.attempts_count,
                from_cache=record.from_cache,
                status=record.status.value,
                failure_reason=record.failure_reason,
                input_tokens=record.input_tokens,
                cached_input_tokens=record.cached_input_tokens,
                output_tokens=record.output_tokens,
                estimated_cost_usd_micros=record.estimated_cost_usd_micros,
                latency_ms=record.latency_ms,
                created_at=record.created_at,
            )
        )
        await self._session.flush()
