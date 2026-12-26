"""Admin config validation and operational metrics use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from astrology_kundli.domain.entities import AdminMetricsResult
from astrology_kundli.domain.errors import InvalidInputError
from astrology_kundli.domain.validation import IST
from astrology_kundli.ports.repositories import ExtendedUnitOfWork
from astrology_kundli.settings import DEFAULT_RUNTIME_CONFIG

_BOOL_KEYS = frozenset(
    {
        "service_enabled",
        "backup_engine_enabled",
        "quota_fallback_on_cap",
        "transits_module_enabled",
        "marriage_windows_module_enabled",
        "chart_image_module_enabled",
    }
)
_POSITIVE_INT_KEYS = frozenset(
    {
        "prokerala_timeout_seconds",
        "prokerala_daily_limit",
        "prokerala_monthly_limit",
    }
)
_POSITIVE_FLOAT_KEYS = frozenset(
    {
        "planet_cusp_degrees",
        "ascendant_cusp_degrees",
    }
)
_BOUNDARY_MODES = frozenset({"pass-with-caution", "strict"})


def validate_admin_config_patch(patch: dict[str, Any]) -> dict[str, Any]:
    """Validate partial PATCH /v1/admin/config payload against allowed schema."""
    allowed = set(DEFAULT_RUNTIME_CONFIG.keys())
    unknown = set(patch.keys()) - allowed
    if unknown:
        raise InvalidInputError(
            f"Unknown config keys: {', '.join(sorted(unknown))}",
            code="unknown_config_key",
        )

    validated: dict[str, Any] = {}
    for key, value in patch.items():
        if key in _BOOL_KEYS:
            if not isinstance(value, bool):
                raise InvalidInputError(
                    f"Config key '{key}' must be a boolean",
                    code="invalid_config_value",
                )
        elif key in _POSITIVE_INT_KEYS:
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise InvalidInputError(
                    f"Config key '{key}' must be an integer >= 1",
                    code="invalid_config_value",
                )
        elif key in _POSITIVE_FLOAT_KEYS:
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or float(value) <= 0.0
            ):
                raise InvalidInputError(
                    f"Config key '{key}' must be a number > 0",
                    code="invalid_config_value",
                )
            value = float(value)
        elif key == "boundary_review_mode":
            if value not in _BOUNDARY_MODES:
                raise InvalidInputError(
                    "Config key 'boundary_review_mode' must be "
                    "'pass-with-caution' or 'strict'",
                    code="invalid_config_value",
                )
        elif key == "primary_provider" and (
            not isinstance(value, str) or not value.strip()
        ):
            raise InvalidInputError(
                "Config key 'primary_provider' must be a non-empty string",
                code="invalid_config_value",
            )
        validated[key] = value
    return validated


class GetAdminMetricsUseCase:
    """Aggregate operational metrics for GET /v1/admin/metrics."""

    def __init__(self, *, uow_factory: Callable[[], ExtendedUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(self) -> AdminMetricsResult:
        today_ist = datetime.now(IST).date()
        daily_key = today_ist.isoformat()
        monthly_key = today_ist.strftime("%Y-%m")

        async with self._uow_factory() as uow:
            total_kundlis = await uow.kundlis.count_total()
            daily_rows = await uow.quota_counters.list_for_period("daily", daily_key)
            monthly_rows = await uow.quota_counters.list_for_period(
                "monthly", monthly_key
            )
            latest_transit_date = await uow.daily_transits.get_latest_date()

        cache_calls = sum(
            r.call_count for r in daily_rows if r.provider_name == "cache"
        )
        prokerala_today = sum(
            r.call_count for r in daily_rows if r.provider_name == "prokerala"
        )
        prokerala_month = sum(
            r.call_count for r in monthly_rows if r.provider_name == "prokerala"
        )
        provider_calls_today = sum(
            r.call_count for r in daily_rows if r.provider_name != "cache"
        )
        fallback_count_today = sum(r.fallback_count for r in daily_rows)
        error_count_today = sum(
            r.error_count for r in daily_rows if r.provider_name != "cache"
        )

        total_lookups = cache_calls + provider_calls_today
        cache_hit_rate = (
            round(cache_calls / total_lookups, 4) if total_lookups > 0 else 0.0
        )
        fallback_rate_today = (
            round(fallback_count_today / provider_calls_today, 4)
            if provider_calls_today > 0
            else 0.0
        )
        error_denom = provider_calls_today + error_count_today
        provider_error_rate_today = (
            round(error_count_today / error_denom, 4) if error_denom > 0 else 0.0
        )

        return AdminMetricsResult(
            total_kundlis=total_kundlis,
            cache_hit_rate=cache_hit_rate,
            prokerala_calls_today=prokerala_today,
            prokerala_calls_month=prokerala_month,
            fallback_count_today=fallback_count_today,
            fallback_rate_today=fallback_rate_today,
            provider_error_rate_today=provider_error_rate_today,
            daily_transit_cache_date=latest_transit_date,
        )
