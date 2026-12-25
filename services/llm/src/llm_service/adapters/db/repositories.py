"""Async SQLAlchemy repository implementations for db_llm."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from llm_service.adapters.db.models import (
    BudgetCounterModel,
    BudgetPolicyModel,
    ProviderKeyModel,
    TaskProfileModel,
    UsageLogModel,
)
from llm_service.domain.entities import (
    BudgetCounter,
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    ChainTarget,
    ExecutionMode,
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
    TaskTypeMetrics,
    ThinkingEffort,
    UsageMetricsAggregate,
)
from llm_service.domain.rules import (
    compute_ist_period_keys,
    evaluate_budget_state,
    serialize_chain,
)
from llm_service.ports.repositories import BudgetAlertEvent, BudgetReservationResult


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


def _to_budget_policy(model: BudgetPolicyModel) -> BudgetPolicy:
    return BudgetPolicy(
        policy_id=model.policy_id,
        scope_type=BudgetScopeType(model.scope_type),
        scope_value=model.scope_value,
        period_type=BudgetPeriodType(model.period_type),
        max_spend_usd_micros=model.max_spend_usd_micros,
        max_call_count=model.max_call_count,
        warn_threshold_1_pct=model.warn_threshold_1_pct,
        warn_threshold_2_pct=model.warn_threshold_2_pct,
        is_enabled=model.is_enabled,
        updated_at=model.updated_at,
    )


def _to_budget_counter(model: BudgetCounterModel) -> BudgetCounter:
    return BudgetCounter(
        policy_id=model.policy_id,
        period_key=model.period_key,
        spend_usd_micros=model.spend_usd_micros,
        call_count=model.call_count,
        warn_1_alerted_at=model.warn_1_alerted_at,
        warn_2_alerted_at=model.warn_2_alerted_at,
        hard_stop_alerted_at=model.hard_stop_alerted_at,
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
        live_chain = serialize_chain(profile.live_chain)
        offline_chain = serialize_chain(profile.offline_chain)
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

    async def aggregate_metrics(
        self,
        *,
        window_hours: int,
        now: datetime,
    ) -> UsageMetricsAggregate:
        cutoff = now - timedelta(hours=window_hours)

        summary_stmt = select(
            func.count(UsageLogModel.log_id).label("total_calls"),
            func.coalesce(func.sum(UsageLogModel.estimated_cost_usd_micros), 0).label(
                "total_spend"
            ),
            func.coalesce(
                func.sum(case((UsageLogModel.from_cache.is_(True), 1), else_=0)), 0
            ).label("cache_hits"),
            func.coalesce(
                func.sum(case((UsageLogModel.used_backup.is_(True), 1), else_=0)), 0
            ).label("backup_calls"),
            func.percentile_cont(0.5)
            .within_group(UsageLogModel.latency_ms)
            .label("p50_ms"),
            func.percentile_cont(0.95)
            .within_group(UsageLogModel.latency_ms)
            .label("p95_ms"),
        ).where(UsageLogModel.created_at >= cutoff)

        summary = (await self._session.execute(summary_stmt)).mappings().one()
        total_calls = int(summary["total_calls"] or 0)
        total_spend = int(summary["total_spend"] or 0)
        cache_hits = int(summary["cache_hits"] or 0)
        backup_calls = int(summary["backup_calls"] or 0)
        p50_ms = round(float(summary["p50_ms"])) if summary["p50_ms"] is not None else 0
        p95_ms = round(float(summary["p95_ms"])) if summary["p95_ms"] is not None else 0

        by_task_stmt = (
            select(
                UsageLogModel.task_type,
                func.count(UsageLogModel.log_id).label("calls"),
                func.coalesce(
                    func.sum(UsageLogModel.estimated_cost_usd_micros), 0
                ).label("spend"),
            )
            .where(UsageLogModel.created_at >= cutoff)
            .group_by(UsageLogModel.task_type)
        )
        by_task_rows = (await self._session.execute(by_task_stmt)).mappings().all()
        by_task_type = {
            str(r["task_type"]): TaskTypeMetrics(
                calls=int(r["calls"]),
                spend_usd_micros=int(r["spend"]),
            )
            for r in by_task_rows
        }

        by_status_stmt = (
            select(
                UsageLogModel.status,
                func.count(UsageLogModel.log_id).label("calls"),
            )
            .where(UsageLogModel.created_at >= cutoff)
            .group_by(UsageLogModel.status)
        )
        by_status_rows = (await self._session.execute(by_status_stmt)).mappings().all()
        by_status = {str(r["status"]): int(r["calls"]) for r in by_status_rows}

        return UsageMetricsAggregate(
            window_hours=window_hours,
            total_calls=total_calls,
            total_spend_usd_micros=total_spend,
            cache_hit_rate=(cache_hits / total_calls) if total_calls > 0 else 0.0,
            backup_failover_rate=(
                (backup_calls / total_calls) if total_calls > 0 else 0.0
            ),
            latency_p50_ms=p50_ms,
            latency_p95_ms=p95_ms,
            by_task_type=by_task_type,
            by_status=by_status,
        )


class SqlAlchemyBudgetRepo:
    """SQLAlchemy implementation of BudgetRepo with deadlock-free FOR UPDATE locks."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_policies(self) -> list[BudgetPolicy]:
        stmt = select(BudgetPolicyModel).order_by(BudgetPolicyModel.policy_id.asc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_budget_policy(r) for r in rows]

    async def upsert_policy(self, policy: BudgetPolicy) -> BudgetPolicy:
        now = policy.updated_at or datetime.now(UTC)
        insert_stmt = pg_insert(BudgetPolicyModel).values(
            policy_id=policy.policy_id,
            scope_type=policy.scope_type.value,
            scope_value=policy.scope_value,
            period_type=policy.period_type.value,
            max_spend_usd_micros=policy.max_spend_usd_micros,
            max_call_count=policy.max_call_count,
            warn_threshold_1_pct=policy.warn_threshold_1_pct,
            warn_threshold_2_pct=policy.warn_threshold_2_pct,
            is_enabled=policy.is_enabled,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["scope_type", "scope_value", "period_type"],
            set_={
                "max_spend_usd_micros": insert_stmt.excluded.max_spend_usd_micros,
                "max_call_count": insert_stmt.excluded.max_call_count,
                "warn_threshold_1_pct": insert_stmt.excluded.warn_threshold_1_pct,
                "warn_threshold_2_pct": insert_stmt.excluded.warn_threshold_2_pct,
                "is_enabled": insert_stmt.excluded.is_enabled,
                "updated_at": insert_stmt.excluded.updated_at,
            },
        ).returning(BudgetPolicyModel)
        saved = (await self._session.execute(stmt)).scalar_one()
        return _to_budget_policy(saved)

    async def _lock_matching_counters(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        now: datetime,
    ) -> list[tuple[BudgetPolicy, BudgetCounterModel]]:
        daily_key, monthly_key = compute_ist_period_keys(now)
        policies_stmt = (
            select(BudgetPolicyModel)
            .where(
                BudgetPolicyModel.is_enabled.is_(True),
                or_(
                    and_(
                        BudgetPolicyModel.scope_type == BudgetScopeType.GLOBAL.value,
                        BudgetPolicyModel.scope_value == "*",
                    ),
                    and_(
                        BudgetPolicyModel.scope_type
                        == BudgetScopeType.EXECUTION_MODE.value,
                        BudgetPolicyModel.scope_value == execution_mode.value,
                    ),
                    and_(
                        BudgetPolicyModel.scope_type
                        == BudgetScopeType.SOURCE_TAG.value,
                        BudgetPolicyModel.scope_value == source_tag,
                    ),
                ),
            )
            .order_by(BudgetPolicyModel.policy_id.asc())
        )
        policy_rows = (await self._session.execute(policies_stmt)).scalars().all()
        if not policy_rows:
            return []

        pairs: list[tuple[BudgetPolicy, str]] = []
        for row in policy_rows:
            pol = _to_budget_policy(row)
            pkey = (
                daily_key if pol.period_type == BudgetPeriodType.DAILY else monthly_key
            )
            pairs.append((pol, pkey))
            ins = (
                pg_insert(BudgetCounterModel)
                .values(
                    policy_id=pol.policy_id,
                    period_key=pkey,
                    spend_usd_micros=0,
                    call_count=0,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["policy_id", "period_key"])
            )
            await self._session.execute(ins)

        locked: list[tuple[BudgetPolicy, BudgetCounterModel]] = []
        for pol, pkey in pairs:
            lock_stmt = (
                select(BudgetCounterModel)
                .where(
                    BudgetCounterModel.policy_id == pol.policy_id,
                    BudgetCounterModel.period_key == pkey,
                )
                .with_for_update()
            )
            counter_row = (await self._session.execute(lock_stmt)).scalar_one()
            locked.append((pol, counter_row))
        return locked

    async def check_and_reserve_call(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        now: datetime,
    ) -> BudgetReservationResult:
        locked = await self._lock_matching_counters(
            execution_mode=execution_mode,
            source_tag=source_tag,
            now=now,
        )
        blocked_policy_id: str | None = None
        hard_stop_alerts: list[BudgetAlertEvent] = []

        for policy, counter_row in locked:
            ev = evaluate_budget_state(policy, _to_budget_counter(counter_row))
            if ev.hard_stop_exceeded:
                if blocked_policy_id is None:
                    blocked_policy_id = policy.policy_id
                if counter_row.hard_stop_alerted_at is None:
                    counter_row.hard_stop_alerted_at = now
                    counter_row.updated_at = now
                    hard_stop_alerts.append(
                        BudgetAlertEvent.from_counter(
                            category="llm_budget_exceeded",
                            severity="critical",
                            policy=policy,
                            period_key=counter_row.period_key,
                            spend_usd_micros=counter_row.spend_usd_micros,
                            call_count=counter_row.call_count,
                        )
                    )

        if blocked_policy_id is not None:
            await self._session.flush()
            return BudgetReservationResult(
                allowed=False,
                blocked_policy_id=blocked_policy_id,
                hard_stop_alerts=tuple(hard_stop_alerts),
            )

        for _, counter_row in locked:
            counter_row.call_count += 1
            counter_row.updated_at = now
        await self._session.flush()
        return BudgetReservationResult(allowed=True)

    async def add_spend_and_collect_warnings(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        spend_usd_micros: int,
        now: datetime,
    ) -> list[BudgetAlertEvent]:
        locked = await self._lock_matching_counters(
            execution_mode=execution_mode,
            source_tag=source_tag,
            now=now,
        )
        alerts: list[BudgetAlertEvent] = []
        for policy, counter_row in locked:
            if spend_usd_micros > 0:
                counter_row.spend_usd_micros += spend_usd_micros
                counter_row.updated_at = now
            ev = evaluate_budget_state(policy, _to_budget_counter(counter_row))
            if ev.trigger_warn_1:
                counter_row.warn_1_alerted_at = now
                counter_row.updated_at = now
                alerts.append(
                    BudgetAlertEvent.from_counter(
                        category="llm_budget_warning_75",
                        severity="warning",
                        policy=policy,
                        period_key=counter_row.period_key,
                        spend_usd_micros=counter_row.spend_usd_micros,
                        call_count=counter_row.call_count,
                    )
                )
            if ev.trigger_warn_2:
                counter_row.warn_2_alerted_at = now
                counter_row.updated_at = now
                alerts.append(
                    BudgetAlertEvent.from_counter(
                        category="llm_budget_warning_90",
                        severity="critical",
                        policy=policy,
                        period_key=counter_row.period_key,
                        spend_usd_micros=counter_row.spend_usd_micros,
                        call_count=counter_row.call_count,
                    )
                )
        await self._session.flush()
        return alerts
