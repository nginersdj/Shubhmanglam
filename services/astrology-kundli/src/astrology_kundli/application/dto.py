"""Application layer command and result DTOs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from astrology_kundli.domain.entities import KundliSnapshotRecord


@dataclass(frozen=True)
class ResolveLocationCommand:
    query: str
    state_hint: str | None = None


@dataclass(frozen=True)
class GetOrCreateKundliCommand:
    birth_date: date | str
    birth_time: str
    time_accuracy: str
    latitude: float
    longitude: float
    timezone: str = "Asia/Kolkata"
    ayanamsa: str = "lahiri"


@dataclass(frozen=True)
class GetKundliCommand:
    kundli_id: str
    reference_date: date | None = None


@dataclass(frozen=True)
class KundliResult:
    kundli_id: str
    cache_hit: bool
    approximate_time: bool
    boundary_caution: bool
    boundary_caution_reasons: list[str]
    source_provider: str
    chart_image_media_id: str | None
    d1: dict[str, Any]
    d9: dict[str, Any]
    dasha: dict[str, Any]
    yogas_and_doshas: list[dict[str, Any]]


def build_kundli_result(
    record: KundliSnapshotRecord,
    chart_data: dict[str, Any],
    *,
    cache_hit: bool,
) -> KundliResult:
    """Map a persisted KundliSnapshotRecord + assembled chart data into KundliResult."""
    return KundliResult(
        kundli_id=record.kundli_id,
        cache_hit=cache_hit,
        approximate_time=record.time_accuracy == "Approximate",
        boundary_caution=record.boundary_caution,
        boundary_caution_reasons=list(record.boundary_caution_reasons),
        source_provider=record.source_provider,
        chart_image_media_id=record.chart_image_media_id,
        d1=chart_data["d1"],
        d9=chart_data["d9"],
        dasha=chart_data["dasha"],
        yogas_and_doshas=chart_data["yogas_and_doshas"],
    )
