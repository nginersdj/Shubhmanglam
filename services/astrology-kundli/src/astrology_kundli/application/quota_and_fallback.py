"""Shared quota-counter and threshold-alert helpers for astrology use cases."""

from __future__ import annotations

from shared.alerts import AlertPayload

from astrology_kundli.domain.entities import QuotaCounterRecord
from astrology_kundli.ports.repositories import UnitOfWork


async def increment_both_periods(
    uow: UnitOfWork,
    *,
    daily_key: str,
    monthly_key: str,
    provider_name: str,
    call_delta: int = 0,
    error_delta: int = 0,
    fallback_delta: int = 0,
) -> tuple[QuotaCounterRecord, QuotaCounterRecord]:
    """Atomically increment daily and monthly quota counters for provider_name."""
    daily = await uow.quota_counters.increment(
        "daily",
        daily_key,
        provider_name,
        call_delta=call_delta,
        error_delta=error_delta,
        fallback_delta=fallback_delta,
    )
    monthly = await uow.quota_counters.increment(
        "monthly",
        monthly_key,
        provider_name,
        call_delta=call_delta,
        error_delta=error_delta,
        fallback_delta=fallback_delta,
    )
    return daily, monthly


async def collect_quota_threshold_alerts(
    uow: UnitOfWork,
    *,
    period_type: str,
    period_key: str,
    provider_name: str,
    call_count: int,
    limit: int,
) -> list[AlertPayload]:
    """Flip alert_75_sent / alert_90_sent once per period and return new alerts."""
    if limit <= 0:
        return []
    pending: list[AlertPayload] = []
    ratio = call_count / limit
    for threshold, fraction in ((75, 0.75), (90, 0.90)):
        if ratio >= fraction:
            flipped = await uow.quota_counters.mark_alert_sent(
                period_type,
                period_key,
                provider_name,
                threshold=threshold,
            )
            if flipped:
                pending.append(
                    AlertPayload(
                        service="astrology-kundli",
                        severity="warning",
                        category="prokerala_quota_threshold",
                        message=(
                            f"{provider_name} {period_type} quota "
                            f"reached {threshold}% ({call_count}/{limit})"
                        ),
                        context={
                            "provider": provider_name,
                            "period_type": period_type,
                            "period_key": period_key,
                            "threshold_percent": threshold,
                            "call_count": call_count,
                            "limit": limit,
                        },
                    )
                )
    return pending
