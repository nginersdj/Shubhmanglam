"""Built-in Swiss Ephemeris (pyswisseph) AstrologyCalculationEngine adapter."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path

import swisseph as swe  # type: ignore[import-not-found]

from astrology_kundli.domain.entities import (
    RawPlanetarySnapshot,
    RawPlanetPosition,
    RawTransitSnapshot,
)
from astrology_kundli.domain.errors import ProviderCalculationError

_SWE_LOCK = threading.Lock()

_PLANET_IDS: tuple[tuple[str, int], ...] = (
    ("Sun", int(swe.SUN)),
    ("Moon", int(swe.MOON)),
    ("Mars", int(swe.MARS)),
    ("Mercury", int(swe.MERCURY)),
    ("Jupiter", int(swe.JUPITER)),
    ("Venus", int(swe.VENUS)),
    ("Saturn", int(swe.SATURN)),
    ("Rahu", int(swe.MEAN_NODE)),
)

_TRANSIT_IDS: tuple[tuple[str, int], ...] = (
    ("Jupiter", int(swe.JUPITER)),
    ("Saturn", int(swe.SATURN)),
    ("Rahu", int(swe.MEAN_NODE)),
)


def _to_jd_ut(dt_utc: datetime) -> float:
    utc = dt_utc.astimezone(UTC)
    hour_float = (
        utc.hour
        + utc.minute / 60.0
        + utc.second / 3600.0
        + utc.microsecond / 3_600_000_000.0
    )
    return float(swe.julday(utc.year, utc.month, utc.day, hour_float))


class SwissEphEngine:
    """Independent built-in Vedic calculation engine using bundled Swiss Ephemeris."""

    def __init__(self, ephe_path: Path | str) -> None:
        self._ephe_path = Path(ephe_path)

    @property
    def provider_name(self) -> str:
        return "pyswisseph"

    def _compute_positions(
        self,
        *,
        target_utc: datetime,
        ayanamsa: str,
        body_ids: tuple[tuple[str, int], ...],
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> tuple[float | None, dict[str, RawPlanetPosition]]:
        if ayanamsa != "lahiri":
            raise ProviderCalculationError(f"Unsupported ayanamsa: {ayanamsa}")

        try:
            with _SWE_LOCK:
                swe.set_ephe_path(str(self._ephe_path))
                swe.set_sid_mode(swe.SIDM_LAHIRI)
                jd_ut = _to_jd_ut(target_utc)
                flags = int(swe.FLG_SWIEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED)

                lagna_lon: float | None = None
                if latitude is not None and longitude is not None:
                    _, ascmc = swe.houses_ex(
                        jd_ut, latitude, longitude, b"W", int(swe.FLG_SIDEREAL)
                    )
                    lagna_lon = float(ascmc[0]) % 360.0

                planets: dict[str, RawPlanetPosition] = {}
                for name, body_id in body_ids:
                    xx, _ = swe.calc_ut(jd_ut, body_id, flags)
                    planets[name] = RawPlanetPosition(
                        name=name,
                        longitude=float(xx[0]) % 360.0,
                        speed=float(xx[3]),
                    )

                rahu = planets["Rahu"]
                planets["Ketu"] = RawPlanetPosition(
                    name="Ketu",
                    longitude=(rahu.longitude + 180.0) % 360.0,
                    speed=rahu.speed,
                )
        except Exception as exc:
            raise ProviderCalculationError(
                f"SwissEph calculation failed: {exc}"
            ) from exc

        return lagna_lon, planets

    async def calculate_planetary_positions(
        self,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str = "lahiri",
    ) -> RawPlanetarySnapshot:
        lagna_lon, planets = self._compute_positions(
            target_utc=birth_utc,
            ayanamsa=ayanamsa,
            body_ids=_PLANET_IDS,
            latitude=latitude,
            longitude=longitude,
        )
        assert lagna_lon is not None
        return RawPlanetarySnapshot(
            provider_name=self.provider_name,
            lagna_longitude=lagna_lon,
            planets=planets,
        )

    async def calculate_transit_positions(
        self,
        target_utc: datetime,
        ayanamsa: str = "lahiri",
    ) -> RawTransitSnapshot:
        _, planets = self._compute_positions(
            target_utc=target_utc,
            ayanamsa=ayanamsa,
            body_ids=_TRANSIT_IDS,
        )
        return RawTransitSnapshot(provider_name=self.provider_name, planets=planets)
