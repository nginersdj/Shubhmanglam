"""Deterministic FakeAstrologyEngine for unit, contract, and integration tests."""

from __future__ import annotations

from datetime import datetime

from astrology_kundli.domain.entities import (
    RawPlanetarySnapshot,
    RawPlanetPosition,
    RawTransitSnapshot,
)


def make_default_raw_snapshot(provider_name: str = "prokerala") -> RawPlanetarySnapshot:
    """Return a clean, non-cusp, non-stationary sidereal planetary snapshot."""
    return RawPlanetarySnapshot(
        provider_name=provider_name,
        lagna_longitude=225.41,
        planets={
            "Sun": RawPlanetPosition(name="Sun", longitude=118.42, speed=0.96),
            "Moon": RawPlanetPosition(name="Moon", longitude=345.18, speed=13.21),
            "Mars": RawPlanetPosition(name="Mars", longitude=165.80, speed=0.62),
            "Mercury": RawPlanetPosition(name="Mercury", longitude=142.33, speed=1.40),
            "Jupiter": RawPlanetPosition(name="Jupiter", longitude=221.70, speed=0.05),
            "Venus": RawPlanetPosition(name="Venus", longitude=116.12, speed=1.22),
            "Saturn": RawPlanetPosition(name="Saturn", longitude=329.40, speed=-0.06),
            "Rahu": RawPlanetPosition(name="Rahu", longitude=185.00, speed=-0.05),
            "Ketu": RawPlanetPosition(name="Ketu", longitude=5.00, speed=-0.05),
        },
    )


class FakeAstrologyEngine:
    """Test double for AstrologyCalculationEngine with call counters."""

    def __init__(
        self,
        provider_name: str = "prokerala",
        *,
        fail_with: Exception | None = None,
        snapshot_override: RawPlanetarySnapshot | None = None,
    ) -> None:
        self._provider_name = provider_name
        self._fail_with = fail_with
        self._snapshot_override = snapshot_override
        self.call_count: int = 0
        self.transit_call_count: int = 0

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def reset_counts(self) -> None:
        self.call_count = 0
        self.transit_call_count = 0

    async def calculate_planetary_positions(
        self,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str = "lahiri",
    ) -> RawPlanetarySnapshot:
        self.call_count += 1
        if self._fail_with is not None:
            raise self._fail_with
        if self._snapshot_override is not None:
            return self._snapshot_override
        return make_default_raw_snapshot(self._provider_name)

    async def calculate_transit_positions(
        self,
        target_utc: datetime,
        ayanamsa: str = "lahiri",
    ) -> RawTransitSnapshot:
        self.transit_call_count += 1
        if self._fail_with is not None:
            raise self._fail_with
        return RawTransitSnapshot(
            provider_name=self._provider_name,
            planets={
                "Jupiter": RawPlanetPosition(
                    name="Jupiter", longitude=75.25, speed=0.12
                ),
                "Saturn": RawPlanetPosition(
                    name="Saturn", longitude=335.40, speed=0.04
                ),
                "Rahu": RawPlanetPosition(name="Rahu", longitude=320.10, speed=-0.05),
                "Ketu": RawPlanetPosition(name="Ketu", longitude=140.10, speed=-0.05),
            },
        )
