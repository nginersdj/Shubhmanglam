"""Pure-domain chart payload assembly composing D1/D9, Dasha, and 24 Yogas/Doshas."""

from __future__ import annotations

from datetime import date
from typing import Any

from astrology_kundli.domain.dasha import compute_vimshottari_dasha
from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawPlanetPosition
from astrology_kundli.domain.vedic_rules import build_d1_chart, build_d9_chart
from astrology_kundli.domain.yogas import (
    evaluate_all_yogas_and_doshas,
    evaluate_dynamic_doshas,
    evaluate_static_yogas,
)


def serialize_raw_positions(snapshot: RawPlanetarySnapshot) -> dict[str, Any]:
    """Serialize RawPlanetarySnapshot for JSONB persistence."""
    return {
        "provider_name": snapshot.provider_name,
        "lagna_longitude": snapshot.lagna_longitude,
        "planets": {
            name: {"longitude": pos.longitude, "speed": pos.speed}
            for name, pos in snapshot.planets.items()
        },
    }


def deserialize_raw_positions(payload: dict[str, Any]) -> RawPlanetarySnapshot:
    """Deserialize RawPlanetarySnapshot from raw_positions_json."""
    planets_raw = payload.get("planets", {})
    planets = {
        name: RawPlanetPosition(
            name=name,
            longitude=float(data["longitude"]),
            speed=float(data["speed"]),
        )
        for name, data in planets_raw.items()
    }
    return RawPlanetarySnapshot(
        provider_name=str(payload.get("provider_name", "unknown")),
        lagna_longitude=float(payload["lagna_longitude"]),
        planets=planets,
    )


def assemble_static_chart_data(
    snapshot: RawPlanetarySnapshot,
    birth_date: date,
) -> dict[str, Any]:
    """Assemble static chart payload (22 static yogas) for permanent DB storage."""
    d1 = build_d1_chart(snapshot)
    d9 = build_d9_chart(d1)
    moon_lon = snapshot.planets["Moon"].longitude
    dasha = compute_vimshottari_dasha(moon_lon, birth_date, birth_date)
    static_yogas = evaluate_static_yogas(d1, d9)
    return {
        "d1": d1,
        "d9": d9,
        "dasha": dasha,
        "yogas_and_doshas": static_yogas,
    }


def assemble_chart_data(
    snapshot: RawPlanetarySnapshot,
    birth_date: date,
    reference_date: date,
    *,
    saturn_transit_sign_number: int,
) -> dict[str, Any]:
    """Assemble complete contract-valid D1, D9, Dasha, and 24 Yogas/Doshas payload."""
    d1 = build_d1_chart(snapshot)
    d9 = build_d9_chart(d1)
    moon_lon = snapshot.planets["Moon"].longitude
    dasha = compute_vimshottari_dasha(moon_lon, birth_date, reference_date)
    yogas = evaluate_all_yogas_and_doshas(d1, d9, saturn_transit_sign_number)
    return {
        "d1": d1,
        "d9": d9,
        "dasha": dasha,
        "yogas_and_doshas": yogas,
    }


def merge_dynamic_chart_data(
    static_chart_data: dict[str, Any],
    moon_longitude: float,
    birth_date: date,
    reference_date: date,
    *,
    saturn_transit_sign_number: int,
) -> dict[str, Any]:
    """Attach reference-date Dasha & Saturn doshas to precomputed static chart data."""
    d1 = static_chart_data["d1"]
    moon = next(p for p in d1["planets"] if p["name"] == "Moon")
    dasha = compute_vimshottari_dasha(moon_longitude, birth_date, reference_date)
    dynamic_yogas = evaluate_dynamic_doshas(
        int(moon["sign_number"]), saturn_transit_sign_number
    )
    return {
        "d1": d1,
        "d9": static_chart_data["d9"],
        "dasha": dasha,
        "yogas_and_doshas": [*static_chart_data["yogas_and_doshas"], *dynamic_yogas],
    }
