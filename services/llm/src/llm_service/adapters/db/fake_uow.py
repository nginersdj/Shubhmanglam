"""In-memory fakes and test harness for llm_service unit and contract tests."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry, RuntimeConfigStore
from shared.kv_store import InMemoryKeyValueStore

from llm_service.adapters.db.circuit_breaker_store import KvCircuitBreakerStore
from llm_service.adapters.providers.fake_provider import FakeProviderAdapter
from llm_service.application.admin_config_use_case import AdminConfigUseCase
from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase
from llm_service.application.generate_use_case import GenerateUseCase
from llm_service.application.manage_keys_use_case import ManageKeysUseCase
from llm_service.application.metrics_use_case import MetricsUseCase
from llm_service.bootstrap import LlmContainer
from llm_service.domain.entities import (
    BudgetCounter,
    BudgetPeriodType,
    BudgetPolicy,
    ExecutionMode,
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
    TaskTypeMetrics,
    UsageMetricsAggregate,
)
from llm_service.domain.rules import (
    compute_ist_period_keys,
    default_pricing_config,
    default_service_config,
    default_task_profiles,
    evaluate_budget_state,
    policy_matches_request,
)
from llm_service.ports.providers import LlmProviderAdapter, ProviderRegistry
from llm_service.ports.repositories import BudgetAlertEvent, BudgetReservationResult
from llm_service.settings import LlmSettings
from llm_service.worker.runner import CacheCleanupWorker

DEFAULT_PRICING_CONFIG: dict[str, dict[str, int]] = default_pricing_config()
DEFAULT_SERVICE_CONFIG: dict[str, Any] = default_service_config()
_DEFAULT_PROFILES_BY_TYPE: dict[str, TaskProfile] = {
    p.task_type: p for p in default_task_profiles()
}


def make_chat_profile(*, max_input_chars: int = 40000) -> TaskProfile:
    return replace(_DEFAULT_PROFILES_BY_TYPE["chat"], max_input_chars=max_input_chars)


def make_evaluation_profile() -> TaskProfile:
    return _DEFAULT_PROFILES_BY_TYPE["evaluation"]


def make_paid_reading_profile() -> TaskProfile:
    return _DEFAULT_PROFILES_BY_TYPE["paid_reading"]


def make_script_rewrite_profile() -> TaskProfile:
    return _DEFAULT_PROFILES_BY_TYPE["script_rewrite"]


class FakeCipher:
    """Simple reversible cipher for unit/contract tests (not for real encryption)."""

    def encrypt(self, plaintext: str) -> str:
        return f"enc::{plaintext}"

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext.startswith("enc::"):
            raise ValueError("Invalid ciphertext")
        return ciphertext.removeprefix("enc::")


class FakeConfigRepository:
    """In-memory ConfigRepository for RuntimeConfigStore."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(
                key=k,
                value=v,
                updated_at=now,
                updated_by="system_seed",
            )
            for k, v in (initial or DEFAULT_SERVICE_CONFIG).items()
        }

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self._entries:
                self._entries[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self._entries[key] = entry
        return entry


class RecordingAlertSink:
    """In-memory AlertSink recording emitted alerts."""

    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class FakeProviderRegistry(ProviderRegistry):
    """Concrete in-memory ProviderRegistry for tests."""

    def __init__(self, adapters: dict[ProviderName, LlmProviderAdapter]) -> None:
        super().__init__(adapters)

    def get(self, provider: ProviderName | str) -> LlmProviderAdapter:
        key = ProviderName(provider) if isinstance(provider, str) else provider
        return self._adapters[key]

    def registered_providers(self) -> frozenset[ProviderName]:
        return frozenset(self._adapters.keys())


@dataclass
class FakeLlmDb:
    """Shared in-memory state backing FakeLlmUnitOfWork."""

    task_profiles: dict[str, TaskProfile] = field(default_factory=dict)
    provider_keys: dict[ProviderName, ProviderKeyRecord] = field(default_factory=dict)
    usage_logs: list[LlmUsageLogRecord] = field(default_factory=list)
    budget_policies: dict[str, BudgetPolicy] = field(default_factory=dict)
    budget_counters: dict[tuple[str, str], BudgetCounter] = field(default_factory=dict)


class FakeTaskProfileRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def get_by_task_type(self, task_type: str) -> TaskProfile | None:
        return self._db.task_profiles.get(task_type)

    async def list_all(self) -> list[TaskProfile]:
        return list(self._db.task_profiles.values())

    async def upsert(self, profile: TaskProfile, *, updated_by: str) -> None:
        _ = updated_by
        self._db.task_profiles[profile.task_type] = profile


class FakeProviderKeyRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def get_by_provider(
        self, provider_name: ProviderName
    ) -> ProviderKeyRecord | None:
        return self._db.provider_keys.get(provider_name)

    async def list_all(self) -> list[ProviderKeyRecord]:
        return list(self._db.provider_keys.values())

    async def upsert(self, record: ProviderKeyRecord) -> ProviderKeyRecord:
        self._db.provider_keys[record.provider_name] = record
        return record

    async def update_status(
        self,
        provider_name: ProviderName,
        status: ProviderKeyStatus,
        *,
        updated_by: str,
        updated_at: datetime,
    ) -> ProviderKeyRecord | None:
        existing = self._db.provider_keys.get(provider_name)
        if existing is None:
            return None
        updated = replace(
            existing,
            status=status,
            updated_by=updated_by,
            updated_at=updated_at,
        )
        self._db.provider_keys[provider_name] = updated
        return updated


def _percentile(sorted_vals: list[int], q: float) -> int:
    if not sorted_vals:
        return 0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return sorted_vals[low]
    return round(
        sorted_vals[low] + (sorted_vals[high] - sorted_vals[low]) * (pos - low)
    )


class FakeUsageLogRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def insert(self, record: LlmUsageLogRecord) -> None:
        self._db.usage_logs.append(record)

    async def aggregate_metrics(
        self,
        *,
        window_hours: int,
        now: datetime,
    ) -> UsageMetricsAggregate:
        cutoff = now - timedelta(hours=window_hours)
        rows = [r for r in self._db.usage_logs if r.created_at >= cutoff]
        total_calls = len(rows)
        total_spend = sum(r.estimated_cost_usd_micros for r in rows)
        cache_hits = sum(1 for r in rows if r.from_cache)
        backup_calls = sum(1 for r in rows if r.used_backup)
        latencies = sorted(r.latency_ms for r in rows)

        by_task_counts: dict[str, list[int]] = {}
        by_status: dict[str, int] = {}
        for r in rows:
            by_task_counts.setdefault(r.task_type, [0, 0])
            by_task_counts[r.task_type][0] += 1
            by_task_counts[r.task_type][1] += r.estimated_cost_usd_micros
            by_status[r.status.value] = by_status.get(r.status.value, 0) + 1

        by_task_type = {
            t: TaskTypeMetrics(calls=vals[0], spend_usd_micros=vals[1])
            for t, vals in by_task_counts.items()
        }
        return UsageMetricsAggregate(
            window_hours=window_hours,
            total_calls=total_calls,
            total_spend_usd_micros=total_spend,
            cache_hit_rate=(cache_hits / total_calls) if total_calls > 0 else 0.0,
            backup_failover_rate=(
                (backup_calls / total_calls) if total_calls > 0 else 0.0
            ),
            latency_p50_ms=_percentile(latencies, 0.5),
            latency_p95_ms=_percentile(latencies, 0.95),
            by_task_type=by_task_type,
            by_status=by_status,
        )


class FakeBudgetRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def list_policies(self) -> list[BudgetPolicy]:
        return sorted(self._db.budget_policies.values(), key=lambda p: p.policy_id)

    async def upsert_policy(self, policy: BudgetPolicy) -> BudgetPolicy:
        for existing_id, existing in list(self._db.budget_policies.items()):
            if (
                existing.scope_type == policy.scope_type
                and existing.scope_value == policy.scope_value
                and existing.period_type == policy.period_type
                and existing_id != policy.policy_id
            ):
                updated = replace(policy, policy_id=existing_id)
                self._db.budget_policies[existing_id] = updated
                return updated
        self._db.budget_policies[policy.policy_id] = policy
        return policy

    def _matching_policies(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        now: datetime,
    ) -> list[tuple[BudgetPolicy, str]]:
        daily_key, monthly_key = compute_ist_period_keys(now)
        matched: list[tuple[BudgetPolicy, str]] = []
        for policy in sorted(
            self._db.budget_policies.values(), key=lambda p: p.policy_id
        ):
            if policy_matches_request(
                policy, execution_mode=execution_mode, source_tag=source_tag
            ):
                pkey = (
                    daily_key
                    if policy.period_type == BudgetPeriodType.DAILY
                    else monthly_key
                )
                matched.append((policy, pkey))
        return matched

    async def check_and_reserve_call(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        now: datetime,
    ) -> BudgetReservationResult:
        matched = self._matching_policies(
            execution_mode=execution_mode, source_tag=source_tag, now=now
        )
        blocked_policy_id: str | None = None
        hard_stop_alerts: list[BudgetAlertEvent] = []

        for policy, pkey in matched:
            counter = self._db.budget_counters.get((policy.policy_id, pkey))
            if counter is None:
                counter = BudgetCounter(
                    policy_id=policy.policy_id,
                    period_key=pkey,
                    updated_at=now,
                )
                self._db.budget_counters[(policy.policy_id, pkey)] = counter
            ev = evaluate_budget_state(policy, counter)
            if ev.hard_stop_exceeded:
                if blocked_policy_id is None:
                    blocked_policy_id = policy.policy_id
                if counter.hard_stop_alerted_at is None:
                    self._db.budget_counters[(policy.policy_id, pkey)] = replace(
                        counter,
                        hard_stop_alerted_at=now,
                        updated_at=now,
                    )
                    hard_stop_alerts.append(
                        BudgetAlertEvent.from_counter(
                            category="llm_budget_exceeded",
                            severity="critical",
                            policy=policy,
                            period_key=pkey,
                            spend_usd_micros=counter.spend_usd_micros,
                            call_count=counter.call_count,
                        )
                    )

        if blocked_policy_id is not None:
            return BudgetReservationResult(
                allowed=False,
                blocked_policy_id=blocked_policy_id,
                hard_stop_alerts=tuple(hard_stop_alerts),
            )

        for policy, pkey in matched:
            counter = self._db.budget_counters[(policy.policy_id, pkey)]
            self._db.budget_counters[(policy.policy_id, pkey)] = replace(
                counter,
                call_count=counter.call_count + 1,
                updated_at=now,
            )
        return BudgetReservationResult(allowed=True)

    async def add_spend_and_collect_warnings(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        spend_usd_micros: int,
        now: datetime,
    ) -> list[BudgetAlertEvent]:
        matched = self._matching_policies(
            execution_mode=execution_mode, source_tag=source_tag, now=now
        )
        alerts: list[BudgetAlertEvent] = []
        for policy, pkey in matched:
            counter = self._db.budget_counters.get((policy.policy_id, pkey))
            if counter is None:
                counter = BudgetCounter(
                    policy_id=policy.policy_id,
                    period_key=pkey,
                    updated_at=now,
                )
            if spend_usd_micros > 0:
                counter = replace(
                    counter,
                    spend_usd_micros=counter.spend_usd_micros + spend_usd_micros,
                    updated_at=now,
                )
            ev = evaluate_budget_state(policy, counter)
            if ev.trigger_warn_1:
                counter = replace(counter, warn_1_alerted_at=now, updated_at=now)
                alerts.append(
                    BudgetAlertEvent.from_counter(
                        category="llm_budget_warning_75",
                        severity="warning",
                        policy=policy,
                        period_key=pkey,
                        spend_usd_micros=counter.spend_usd_micros,
                        call_count=counter.call_count,
                    )
                )
            if ev.trigger_warn_2:
                counter = replace(counter, warn_2_alerted_at=now, updated_at=now)
                alerts.append(
                    BudgetAlertEvent.from_counter(
                        category="llm_budget_warning_90",
                        severity="critical",
                        policy=policy,
                        period_key=pkey,
                        spend_usd_micros=counter.spend_usd_micros,
                        call_count=counter.call_count,
                    )
                )
            self._db.budget_counters[(policy.policy_id, pkey)] = counter
        return alerts


class FakeLlmUnitOfWork:
    """In-memory async UnitOfWork implementing LlmUnitOfWork."""

    def __init__(self, db: FakeLlmDb) -> None:
        self.task_profiles = FakeTaskProfileRepo(db)
        self.provider_keys = FakeProviderKeyRepo(db)
        self.usage_logs = FakeUsageLogRepo(db)
        self.budgets = FakeBudgetRepo(db)
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self) -> FakeLlmUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


@dataclass
class LlmTestHarness:
    """Fully wired in-memory harness for GenerateUseCase & contract tests."""

    db: FakeLlmDb
    providers: dict[ProviderName, FakeProviderAdapter]
    registry: FakeProviderRegistry
    cipher: FakeCipher
    config_store: RuntimeConfigStore
    alert_sink: RecordingAlertSink
    kv_store: InMemoryKeyValueStore
    generate_use_case: GenerateUseCase
    manage_keys_use_case: ManageKeysUseCase
    admin_config_use_case: AdminConfigUseCase
    metrics_use_case: MetricsUseCase
    container: LlmContainer
    ready_flag: list[bool]
    _clock_utc: list[datetime]
    _clock_mono: list[float]

    def advance_time(self, seconds: float) -> None:
        """Advance both UTC wall clock and monotonic clock for deterministic tests."""
        self._clock_utc[0] = self._clock_utc[0] + timedelta(seconds=seconds)
        self._clock_mono[0] = self._clock_mono[0] + seconds

    @property
    def now_utc(self) -> datetime:
        return self._clock_utc[0]


def build_test_harness(
    *,
    profiles: list[TaskProfile] | None = None,
    api_keys: dict[ProviderName, str] | None = None,
    now_utc: datetime | None = None,
    budget_policies: list[BudgetPolicy] | None = None,
    service_config_overrides: dict[str, Any] | None = None,
) -> LlmTestHarness:
    clock_utc = [now_utc or datetime(2026, 12, 26, 10, 0, tzinfo=UTC)]
    clock_mono = [1000.0]
    db = FakeLlmDb()
    for profile in profiles or [
        make_chat_profile(),
        make_evaluation_profile(),
        make_paid_reading_profile(),
        make_script_rewrite_profile(),
    ]:
        db.task_profiles[profile.task_type] = profile
    for policy in budget_policies or []:
        db.budget_policies[policy.policy_id] = policy

    cipher = FakeCipher()
    default_keys = (
        {
            ProviderName.ANTHROPIC: "sk-ant-test-1111",
            ProviderName.OPENAI: "sk-oai-test-2222",
            ProviderName.GEMINI: "sk-gem-test-3333",
            ProviderName.GROQ: "sk-grq-test-4444",
            ProviderName.CEREBRAS: "sk-cbr-test-5555",
        }
        if api_keys is None
        else api_keys
    )
    for provider, raw_key in default_keys.items():
        db.provider_keys[provider] = ProviderKeyRecord(
            provider_name=provider,
            encrypted_api_key=cipher.encrypt(raw_key),
            key_fingerprint=f"...{raw_key[-4:]}",
            status=ProviderKeyStatus.ACTIVE,
            rotated_at=clock_utc[0],
            updated_by="system_seed",
            updated_at=clock_utc[0],
        )

    providers: dict[ProviderName, FakeProviderAdapter] = {
        ProviderName.ANTHROPIC: FakeProviderAdapter(
            ProviderName.ANTHROPIC, supports_prompt_reuse=True
        ),
        ProviderName.OPENAI: FakeProviderAdapter(ProviderName.OPENAI),
        ProviderName.GEMINI: FakeProviderAdapter(ProviderName.GEMINI),
        ProviderName.GROQ: FakeProviderAdapter(
            ProviderName.GROQ, supports_thinking_control=False
        ),
        ProviderName.CEREBRAS: FakeProviderAdapter(
            ProviderName.CEREBRAS, supports_thinking_control=False
        ),
    }
    registry = FakeProviderRegistry(dict(providers))
    initial_config = dict(DEFAULT_SERVICE_CONFIG)
    if service_config_overrides:
        initial_config.update(service_config_overrides)
    config_store = RuntimeConfigStore(
        FakeConfigRepository(initial=initial_config),
        defaults=DEFAULT_SERVICE_CONFIG,
    )
    alert_sink = RecordingAlertSink()
    kv_store = InMemoryKeyValueStore(clock=lambda: clock_mono[0])
    circuit_store = KvCircuitBreakerStore(kv_store)

    def uow_factory() -> FakeLlmUnitOfWork:
        return FakeLlmUnitOfWork(db)

    generate_uc = GenerateUseCase(
        uow_factory=uow_factory,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        kv_store=kv_store,
        circuit_store=circuit_store,
        now_fn=lambda: clock_utc[0],
        monotonic_fn=lambda: clock_mono[0],
    )
    manage_keys_uc = ManageKeysUseCase(
        uow_factory=uow_factory,
        cipher=cipher,
        now_fn=lambda: clock_utc[0],
    )
    admin_config_uc = AdminConfigUseCase(
        uow_factory=uow_factory,
        config_store=config_store,
        now_fn=lambda: clock_utc[0],
    )
    metrics_uc = MetricsUseCase(
        uow_factory=uow_factory,
        circuit_store=circuit_store,
        now_fn=lambda: clock_utc[0],
    )
    cache_cleanup_uc = CacheCleanupUseCase(kv_store)
    cleanup_worker = CacheCleanupWorker(cache_cleanup_uc)

    ready_flag = [True]

    async def _check_ready() -> bool:
        return ready_flag[0]

    async def _close() -> None:
        await cleanup_worker.stop()

    container = LlmContainer(
        settings=LlmSettings(
            internal_api_key="test-internal-key",
            admin_api_key="test-admin-key",
            llm_key_encryption_key="fake-test-key",
            llm_provider_mode="fake",
        ),
        generate_use_case=generate_uc,
        manage_keys_use_case=manage_keys_uc,
        admin_config_use_case=admin_config_uc,
        metrics_use_case=metrics_uc,
        cache_cleanup_use_case=cache_cleanup_uc,
        cleanup_worker=cleanup_worker,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        kv_store=kv_store,
        circuit_store=circuit_store,
        alert_sink=alert_sink,
        check_ready=_check_ready,
        close=_close,
    )
    return LlmTestHarness(
        db=db,
        providers=providers,
        registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        kv_store=kv_store,
        generate_use_case=generate_uc,
        manage_keys_use_case=manage_keys_uc,
        admin_config_use_case=admin_config_uc,
        metrics_use_case=metrics_uc,
        container=container,
        ready_flag=ready_flag,
        _clock_utc=clock_utc,
        _clock_mono=clock_mono,
    )
