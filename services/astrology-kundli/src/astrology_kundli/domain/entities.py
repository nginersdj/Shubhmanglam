"""Pure domain entities for astrology-kundli."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

TimeAccuracy = Literal["Exact", "Approximate"]
MatchType = Literal["exact", "ambiguous"]


@dataclass(frozen=True)
class LocationCandidate:
    city: str
    district: str
    state: str
    latitude: float
    longitude: float
    timezone: str = "Asia/Kolkata"


@dataclass(frozen=True)
class LocationResolution:
    match_type: MatchType
    resolved: LocationCandidate | None
    candidates: list[LocationCandidate] = field(default_factory=list)


@dataclass(frozen=True)
class BirthInput:
    birth_date: date
    birth_time: str
    time_accuracy: TimeAccuracy
    latitude: float
    longitude: float
    timezone: str = "Asia/Kolkata"
    ayanamsa: str = "lahiri"


@dataclass(frozen=True)
class RawPlanetPosition:
    name: str
    longitude: float
    speed: float


@dataclass(frozen=True)
class RawPlanetarySnapshot:
    provider_name: str
    lagna_longitude: float
    planets: dict[str, RawPlanetPosition]


@dataclass(frozen=True)
class RawTransitSnapshot:
    provider_name: str
    planets: dict[str, RawPlanetPosition]


@dataclass(frozen=True)
class KundliSnapshotRecord:
    kundli_id: str
    birth_fingerprint: str
    birth_date: date
    birth_time: str
    time_accuracy: TimeAccuracy
    latitude: float
    longitude: float
    timezone: str
    ayanamsa: str
    source_provider: str
    boundary_caution: bool
    boundary_caution_reasons: list[str]
    raw_positions_json: dict[str, Any]
    chart_data_json: dict[str, Any]
    chart_image_media_id: str | None = None
    chart_image_version: int = 0
    chart_image_updated_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class QuotaCounterRecord:
    period_type: str
    period_key: str
    provider_name: str
    call_count: int = 0
    error_count: int = 0
    fallback_count: int = 0
    alert_75_sent: bool = False
    alert_90_sent: bool = False


@dataclass(frozen=True)
class TransitPlanetInfo:
    sign: str
    sign_number: int
    degree_in_sign: float
    is_retrograde: bool
    house_from_lagna: int
    house_from_moon: int


@dataclass(frozen=True)
class TransitWindowInfo:
    planet: Literal["Jupiter", "Saturn"]
    sign: str
    sign_number: int
    start_date: date
    end_date: date
    house_from_lagna: int
    house_from_moon: int


@dataclass(frozen=True)
class MarriageWindowInfo:
    start_date: date
    end_date: date
    score: int
    dasha_support: str
    double_transit_factors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TransitsResult:
    kundli_id: str
    reference_date: date
    current_transits: dict[str, TransitPlanetInfo]
    thirty_month_windows: list[TransitWindowInfo]
    marriage_windows_48m: list[MarriageWindowInfo] | None
    partial_result: bool = False


@dataclass(frozen=True)
class ChartImageResult:
    kundli_id: str
    media_id: str
    reused: bool


@dataclass(frozen=True)
class AdminMetricsResult:
    total_kundlis: int
    cache_hit_rate: float
    prokerala_calls_today: int
    prokerala_calls_month: int
    fallback_count_today: int
    fallback_rate_today: float
    provider_error_rate_today: float
    daily_transit_cache_date: date | None
