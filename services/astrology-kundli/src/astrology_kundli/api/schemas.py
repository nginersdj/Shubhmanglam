"""Pydantic v2 HTTP schemas matching docs/tech/contracts/api/astrology-kundli.yaml."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LocationResolveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = Field(..., min_length=1)
    state_hint: str | None = None


class LocationCandidateResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    city: str
    district: str
    state: str
    latitude: float
    longitude: float
    timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"


class LocationResolveDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    match_type: Literal["exact", "ambiguous"]
    resolved: LocationCandidateResponse | None = None
    candidates: list[LocationCandidateResponse] = Field(default_factory=list)


class CreateKundliRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    birth_date: date
    birth_time: str
    time_accuracy: Literal["Exact", "Approximate"]
    latitude: float
    longitude: float
    timezone: str
    ayanamsa: str = "lahiri"


class PlanetDetailResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    sign: str
    sign_number: int
    degree_in_sign: float
    longitude: float
    house: int
    nakshatra: str
    nakshatra_pada: int
    is_retrograde: bool
    is_stationary: bool
    is_combust: bool
    dignity: str
    aspects_houses: list[int]


class D1ChartResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    lagna_sign: str
    lagna_sign_number: int
    lagna_degree: float
    moon_sign: str
    moon_nakshatra: str
    darakaraka: str
    planets: list[PlanetDetailResponse]


class D9PlanetResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    sign: str
    sign_number: int
    house: int


class D9ChartResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    lagna_sign: str
    lagna_sign_number: int
    seventh_house_sign: str
    lagna_lord: str
    seventh_lord: str
    lagna_vargottama: bool
    chandra_vargottama: bool
    planets: list[D9PlanetResponse]


class ActiveMahadashaResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    lord: str
    start_date: str
    end_date: str


class DashaPeriodResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mahadasha_lord: str
    antardasha_lord: str
    start_date: str
    end_date: str


class DashaDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    birth_balance_lord: str
    birth_balance_years: float
    active_mahadasha: ActiveMahadashaResponse
    active_antardasha: DashaPeriodResponse
    next_antardashas: list[DashaPeriodResponse]


class YogaDoshaItemResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    category: Literal["yoga", "dosha"]
    present: bool
    severity: str | None = None
    phase: str | None = None
    cancellation_reasons: list[str] = Field(default_factory=list)


class KundliDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kundli_id: str
    cache_hit: bool
    approximate_time: bool
    boundary_caution: bool
    chart_image_media_id: str | None = None
    d1: D1ChartResponse
    d9: D9ChartResponse
    dasha: DashaDataResponse
    yogas_and_doshas: list[YogaDoshaItemResponse]


class TransitPlanetResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sign: str
    sign_number: int
    degree_in_sign: float
    is_retrograde: bool
    house_from_lagna: int
    house_from_moon: int


class TransitWindowResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    planet: Literal["Jupiter", "Saturn"]
    sign: str
    sign_number: int
    start_date: str
    end_date: str
    house_from_lagna: int
    house_from_moon: int


class MarriageWindowResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    start_date: str
    end_date: str
    score: int
    dasha_support: str
    double_transit_factors: list[str] = Field(default_factory=list)


class TransitsDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kundli_id: str
    reference_date: str
    current_transits: dict[str, TransitPlanetResponse]
    thirty_month_windows: list[TransitWindowResponse]
    marriage_windows_48m: list[MarriageWindowResponse] | None = None


class ChartImageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    display_birth_label: str | None = None
    force_regenerate: bool = False


class ChartImageDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kundli_id: str
    media_id: str
    reused: bool


class AdminMetricsDataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    total_kundlis: int
    cache_hit_rate: float
    prokerala_calls_today: int
    prokerala_calls_month: int
    fallback_count_today: int
    fallback_rate_today: float
    provider_error_rate_today: float
    daily_transit_cache_date: str | None = None
