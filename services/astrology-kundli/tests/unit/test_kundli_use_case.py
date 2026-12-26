"""Unit tests for GetOrCreateKundliUseCase failover, quotas, and boundary caution.

Covers approved cases: 2.1a#10, 2.1a#11, 2.1a#12.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import TracebackType
from typing import Any

import pytest
from astrology_kundli.adapters.providers.fake_engine import (
    FakeAstrologyEngine,
    make_default_raw_snapshot,
)
from astrology_kundli.application.dto import GetOrCreateKundliCommand
from astrology_kundli.application.get_or_create_kundli_use_case import (
    GetOrCreateKundliUseCase,
)
from astrology_kundli.domain.entities import (
    KundliSnapshotRecord,
    QuotaCounterRecord,
    RawPlanetarySnapshot,
    RawPlanetPosition,
)
from astrology_kundli.domain.errors import (
    AllProvidersFailedError,
    BoundaryReviewError,
    ProviderCalculationError,
    QuotaExceededError,
)
from astrology_kundli.domain.validation import detect_boundary_cautions
from astrology_kundli.settings import DEFAULT_RUNTIME_CONFIG
from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry, RuntimeConfigStore


class InMemoryConfigRepo:
    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime.now(UTC)
        merged = {**DEFAULT_RUNTIME_CONFIG, **(initial or {})}
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="test")
            for k, v in merged.items()
        }

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self, defaults: dict[str, Any], *, updated_by: str = "system"
    ) -> None:
        now = datetime.now(UTC)
        for k, v in defaults.items():
            if k not in self._entries:
                self._entries[k] = ConfigEntry(
                    key=k, value=v, updated_at=now, updated_by=updated_by
                )

    async def upsert(self, key: str, value: Any, *, updated_by: str) -> ConfigEntry:
        entry = ConfigEntry(
            key=key, value=value, updated_at=datetime.now(UTC), updated_by=updated_by
        )
        self._entries[key] = entry
        return entry


class RecordingAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class InMemoryKundliRepo:
    def __init__(self) -> None:
        self.by_id: dict[str, KundliSnapshotRecord] = {}
        self.by_fp: dict[str, KundliSnapshotRecord] = {}

    async def get_by_fingerprint(
        self, birth_fingerprint: str
    ) -> KundliSnapshotRecord | None:
        return self.by_fp.get(birth_fingerprint)

    async def get_by_id(self, kundli_id: str) -> KundliSnapshotRecord | None:
        return self.by_id.get(kundli_id)

    async def insert_if_absent(
        self, record: KundliSnapshotRecord
    ) -> tuple[KundliSnapshotRecord, bool]:
        existing = self.by_fp.get(record.birth_fingerprint)
        if existing is not None:
            return existing, False
        self.by_fp[record.birth_fingerprint] = record
        self.by_id[record.kundli_id] = record
        return record, True


class InMemoryDailyTransitRepo:
    def __init__(self) -> None:
        self.by_date: dict[date, dict[str, Any]] = {}

    async def get_by_date(self, transit_date_ist: date) -> dict[str, Any] | None:
        return self.by_date.get(transit_date_ist)

    async def upsert(
        self,
        transit_date_ist: date,
        source_provider: str,
        positions_json: dict[str, Any],
        ayanamsa: str = "lahiri",
    ) -> None:
        self.by_date[transit_date_ist] = positions_json


class InMemoryQuotaRepo:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, str], QuotaCounterRecord] = {}

    async def get_counter(
        self, period_type: str, period_key: str, provider_name: str
    ) -> QuotaCounterRecord:
        key = (period_type, period_key, provider_name)
        return self.rows.get(
            key,
            QuotaCounterRecord(
                period_type=period_type,
                period_key=period_key,
                provider_name=provider_name,
            ),
        )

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
        cur = await self.get_counter(period_type, period_key, provider_name)
        updated = QuotaCounterRecord(
            period_type=period_type,
            period_key=period_key,
            provider_name=provider_name,
            call_count=cur.call_count + call_delta,
            error_count=cur.error_count + error_delta,
            fallback_count=cur.fallback_count + fallback_delta,
            alert_75_sent=cur.alert_75_sent,
            alert_90_sent=cur.alert_90_sent,
        )
        self.rows[(period_type, period_key, provider_name)] = updated
        return updated

    async def mark_alert_sent(
        self,
        period_type: str,
        period_key: str,
        provider_name: str,
        *,
        threshold: int,
    ) -> bool:
        cur = await self.get_counter(period_type, period_key, provider_name)
        if threshold == 75:
            if cur.alert_75_sent:
                return False
            self.rows[(period_type, period_key, provider_name)] = QuotaCounterRecord(
                period_type=cur.period_type,
                period_key=cur.period_key,
                provider_name=cur.provider_name,
                call_count=cur.call_count,
                error_count=cur.error_count,
                fallback_count=cur.fallback_count,
                alert_75_sent=True,
                alert_90_sent=cur.alert_90_sent,
            )
            return True
        if threshold == 90:
            if cur.alert_90_sent:
                return False
            self.rows[(period_type, period_key, provider_name)] = QuotaCounterRecord(
                period_type=cur.period_type,
                period_key=cur.period_key,
                provider_name=cur.provider_name,
                call_count=cur.call_count,
                error_count=cur.error_count,
                fallback_count=cur.fallback_count,
                alert_75_sent=cur.alert_75_sent,
                alert_90_sent=True,
            )
            return True
        return False


class FakeUnitOfWork:
    def __init__(
        self,
        kundlis: InMemoryKundliRepo,
        daily_transits: InMemoryDailyTransitRepo,
        quota_counters: InMemoryQuotaRepo,
    ) -> None:
        self.kundlis = kundlis
        self.daily_transits = daily_transits
        self.quota_counters = quota_counters

    async def __aenter__(self) -> FakeUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _make_cmd(day: int = 15) -> GetOrCreateKundliCommand:
    return GetOrCreateKundliCommand(
        birth_date=f"1995-08-{day:02d}",
        birth_time="14:30:00",
        time_accuracy="Exact",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        ayanamsa="lahiri",
    )


async def test_2_1a_10_provider_failover_and_alerts() -> None:
    """Case 2.1a#10: primary fail -> backup fallback, disabled backup, both failing."""
    # (a) Primary fails, backup enabled -> auto-fallback + warning alert
    kundlis = InMemoryKundliRepo()
    transits = InMemoryDailyTransitRepo()
    quotas = InMemoryQuotaRepo()
    alerts = RecordingAlertSink()
    config = RuntimeConfigStore(
        InMemoryConfigRepo({"backup_engine_enabled": True}),
        DEFAULT_RUNTIME_CONFIG,
    )
    primary = FakeAstrologyEngine(
        provider_name="prokerala",
        fail_with=ProviderCalculationError("Prokerala 500"),
    )
    backup = FakeAstrologyEngine(provider_name="pyswisseph")

    use_case = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(kundlis, transits, quotas),
        primary_engine=primary,
        backup_engine=backup,
        config_store=config,
        alert_sink=alerts,
    )
    result = await use_case.execute(_make_cmd(15))
    assert result.source_provider == "pyswisseph"
    assert kundlis.by_id[result.kundli_id].source_provider == "pyswisseph"
    assert any(row.fallback_count >= 1 for row in quotas.rows.values()), (
        "Expected fallback_count incremented"
    )
    assert any(
        a.severity == "warning" and a.category == "astrology_provider_fallback"
        for a in alerts.alerts
    )

    # (b) Primary fails, backup_engine_enabled=False -> AllProvidersFailedError (503)
    config_no_backup = RuntimeConfigStore(
        InMemoryConfigRepo({"backup_engine_enabled": False}),
        DEFAULT_RUNTIME_CONFIG,
    )
    backup_unused = FakeAstrologyEngine(provider_name="pyswisseph")
    use_case_no_backup = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            InMemoryKundliRepo(), InMemoryDailyTransitRepo(), InMemoryQuotaRepo()
        ),
        primary_engine=FakeAstrologyEngine(
            provider_name="prokerala",
            fail_with=ProviderCalculationError("timeout"),
        ),
        backup_engine=backup_unused,
        config_store=config_no_backup,
        alert_sink=RecordingAlertSink(),
    )
    with pytest.raises(AllProvidersFailedError) as exc_b:
        await use_case_no_backup.execute(_make_cmd(16))
    assert exc_b.value.http_status == 503
    assert exc_b.value.domain_status == "All Providers Failed"
    assert backup_unused.call_count == 0

    # (c) Both primary and backup fail -> critical alert + AllProvidersFailedError
    alerts_both = RecordingAlertSink()
    use_case_both_fail = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            InMemoryKundliRepo(), InMemoryDailyTransitRepo(), InMemoryQuotaRepo()
        ),
        primary_engine=FakeAstrologyEngine(
            provider_name="prokerala",
            fail_with=ProviderCalculationError("primary down"),
        ),
        backup_engine=FakeAstrologyEngine(
            provider_name="pyswisseph",
            fail_with=ProviderCalculationError("backup down"),
        ),
        config_store=config,
        alert_sink=alerts_both,
    )
    with pytest.raises(AllProvidersFailedError):
        await use_case_both_fail.execute(_make_cmd(17))
    assert any(
        a.severity == "critical" and a.category == "astrology_all_providers_failed"
        for a in alerts_both.alerts
    )


async def test_2_1a_11_prokerala_quota_thresholds_and_cap_policy() -> None:
    """Case 2.1a#11: 75%/90% alerts deduplicated; cap with quota_fallback_on_cap."""
    kundlis = InMemoryKundliRepo()
    transits = InMemoryDailyTransitRepo()
    quotas = InMemoryQuotaRepo()
    alerts = RecordingAlertSink()
    config_repo = InMemoryConfigRepo(
        {
            "prokerala_daily_limit": 4,
            "prokerala_monthly_limit": 100,
            "backup_engine_enabled": True,
            "quota_fallback_on_cap": False,
        }
    )
    config = RuntimeConfigStore(config_repo, DEFAULT_RUNTIME_CONFIG)
    primary = FakeAstrologyEngine(provider_name="prokerala")
    backup = FakeAstrologyEngine(provider_name="pyswisseph")

    use_case = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(kundlis, transits, quotas),
        primary_engine=primary,
        backup_engine=backup,
        config_store=config,
        alert_sink=alerts,
    )

    # Calls 1..4 consume 25%, 50%, 75%, 100% of daily limit=4
    for day in (1, 2, 3, 4):
        res = await use_case.execute(_make_cmd(day))
        assert res.source_provider == "prokerala"

    quota_alerts = [
        a for a in alerts.alerts if a.category == "prokerala_quota_threshold"
    ]
    assert len(quota_alerts) == 2
    assert all(a.severity == "warning" for a in quota_alerts)

    # (b) Call 5 hits cap with quota_fallback_on_cap=False -> 429 QuotaExceededError
    with pytest.raises(QuotaExceededError) as exc_cap:
        await use_case.execute(_make_cmd(5))
    assert exc_cap.value.http_status == 429
    assert exc_cap.value.domain_status == "Quota / Budget Exceeded"
    assert backup.call_count == 0

    # (c) Toggle quota_fallback_on_cap=True -> falls back to backup + alert
    await config.set("quota_fallback_on_cap", True, updated_by="test")
    res_fallback = await use_case.execute(_make_cmd(6))
    assert res_fallback.source_provider == "pyswisseph"
    assert backup.call_count == 1
    assert any(row.fallback_count >= 1 for row in quotas.rows.values())
    assert any(
        a.severity == "warning" and a.category == "astrology_provider_fallback"
        for a in alerts.alerts
    )


async def test_2_1a_12_boundary_caution_pass_with_caution_and_strict() -> None:
    """Case 2.1a#12: cusp/stationary detection under pass-with-caution vs strict."""
    base = make_default_raw_snapshot("prokerala")
    planets_cusp = dict(base.planets)
    planets_cusp["Mars"] = RawPlanetPosition(name="Mars", longitude=29.99, speed=0.6)
    planets_cusp["Saturn"] = RawPlanetPosition(
        name="Saturn", longitude=320.5, speed=0.0005
    )
    cusp_snapshot = RawPlanetarySnapshot(
        provider_name="prokerala",
        lagna_longitude=0.05,
        planets=planets_cusp,
    )

    reasons = detect_boundary_cautions(
        cusp_snapshot, planet_cusp_degrees=0.025, ascendant_cusp_degrees=0.1
    )
    assert len(reasons) >= 3

    # (a) Default pass-with-caution: persists snapshot with boundary_caution=True
    kundlis_pass = InMemoryKundliRepo()
    use_case_pass = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            kundlis_pass, InMemoryDailyTransitRepo(), InMemoryQuotaRepo()
        ),
        primary_engine=FakeAstrologyEngine(
            provider_name="prokerala", snapshot_override=cusp_snapshot
        ),
        backup_engine=FakeAstrologyEngine(provider_name="pyswisseph"),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepo({"boundary_review_mode": "pass-with-caution"}),
            DEFAULT_RUNTIME_CONFIG,
        ),
        alert_sink=RecordingAlertSink(),
    )
    res_pass = await use_case_pass.execute(_make_cmd(20))
    assert res_pass.boundary_caution is True
    assert len(res_pass.boundary_caution_reasons) >= 1
    assert res_pass.kundli_id in kundlis_pass.by_id
    assert kundlis_pass.by_id[res_pass.kundli_id].boundary_caution is True

    # (b) strict mode: raises 422 BoundaryReviewError without persisting
    kundlis_strict = InMemoryKundliRepo()
    use_case_strict = GetOrCreateKundliUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            kundlis_strict, InMemoryDailyTransitRepo(), InMemoryQuotaRepo()
        ),
        primary_engine=FakeAstrologyEngine(
            provider_name="prokerala", snapshot_override=cusp_snapshot
        ),
        backup_engine=FakeAstrologyEngine(provider_name="pyswisseph"),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepo({"boundary_review_mode": "strict"}),
            DEFAULT_RUNTIME_CONFIG,
        ),
        alert_sink=RecordingAlertSink(),
    )
    with pytest.raises(BoundaryReviewError) as exc_strict:
        await use_case_strict.execute(_make_cmd(21))
    assert exc_strict.value.http_status == 422
    assert exc_strict.value.domain_status == "Needs Location / Boundary Review"
    assert exc_strict.value.code == "boundary_cusp_strict"
    assert len(kundlis_strict.by_id) == 0
