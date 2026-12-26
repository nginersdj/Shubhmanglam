"""Integration tests for full Vedic chart assembly, fallback, ref date, and strict cusp.

Covers approved cases: 2.1b#18, 2.1b#19, 2.1b#20.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from astrology_kundli.adapters.providers.fake_engine import FakeAstrologyEngine
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawPlanetPosition
from astrology_kundli.domain.errors import ProviderCalculationError
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from shared.alerts import AlertPayload
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]
TEST_INTERNAL_KEY = "test-astro-int-21b-key"
TEST_ADMIN_KEY = "test-astro-int-21b-admin"

HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_0196000000007000800000000000021c",
}


def _make_settings(db_url: str) -> AstrologySettings:
    return AstrologySettings(
        database_url=db_url,
        internal_api_key=TEST_INTERNAL_KEY,
        admin_api_key=TEST_ADMIN_KEY,
        prokerala_mode="fake",
        swisseph_ephe_path=str(SERVICE_ROOT / "data" / "ephe"),
        gazetteer_path=str(SERVICE_ROOT / "data" / "indian_gazetteer.json"),
        fonts_dir=str(SERVICE_ROOT / "data" / "fonts"),
    )


async def _clean_and_seed(db_url: str, upgrade_fn: Callable[[str], None]) -> None:
    upgrade_fn(db_url)
    engine = create_async_engine(db_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE kundli_snapshots, daily_transit_cache, "
                    "api_quota_counters, service_config RESTART IDENTITY CASCADE"
                )
            )
        await seed_defaults(engine)
    finally:
        await engine.dispose()


class _FailingPrimaryEngine(FakeAstrologyEngine):
    async def calculate_planetary_positions(
        self,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str = "lahiri",
    ) -> RawPlanetarySnapshot:
        self.call_count += 1
        raise ProviderCalculationError("Prokerala timed out")


class _RecordingAlertSink:
    def __init__(self) -> None:
        self.events: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.events.append(alert)


async def test_2_1b_18_primary_failure_falls_back_to_swisseph_with_full_chart_and_alert(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1b#18 (AT-ASTRO-05): fallback to SwissEphEngine, full 24 yogas, alert."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    failing = _FailingPrimaryEngine(provider_name="prokerala")
    swe = SwissEphEngine(ephe_path=SERVICE_ROOT / "data" / "ephe")
    alerts = _RecordingAlertSink()

    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=failing,
        backup_engine_override=swe,
        alert_sink_override=alerts,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        resp = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={
                "birth_date": "1995-08-15",
                "birth_time": "14:30:00",
                "time_accuracy": "Exact",
                "latitude": 26.9124,
                "longitude": 75.7873,
                "timezone": "Asia/Kolkata",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "Success"
        data = body["data"]
        assert data["d1"]["lagna_sign"] == "Scorpio"
        assert data["d1"]["moon_sign"] == "Pisces"
        assert len(data["d9"]["planets"]) == 9
        assert len(data["dasha"]["next_antardashas"]) == 8
        assert len(data["yogas_and_doshas"]) == 24

    # Verify DB persisted source_provider="pyswisseph" and fallback_count incremented
    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.connect() as conn:
            src = (
                await conn.execute(
                    text("SELECT source_provider FROM kundli_snapshots LIMIT 1")
                )
            ).scalar_one()
            assert src == "pyswisseph"

            fb = (
                await conn.execute(
                    text(
                        "SELECT COALESCE(SUM(fallback_count), 0) "
                        "FROM api_quota_counters"
                    )
                )
            ).scalar_one()
            assert fb >= 1
    finally:
        await engine.dispose()

    assert any(ev.category == "astrology_provider_fallback" for ev in alerts.events), (
        f"Expected astrology_provider_fallback alert, got {alerts.events}"
    )


async def test_2_1b_19_get_kundli_recomputes_dasha_and_sade_sati_for_reference_date(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1b#19 (AT-ASTRO-04/06): reference_date recomputes with 0 calls."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    primary = FakeAstrologyEngine(provider_name="prokerala")
    swe = SwissEphEngine(ephe_path=SERVICE_ROOT / "data" / "ephe")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=primary,
        backup_engine_override=swe,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_create = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={
                "birth_date": "1995-08-15",
                "birth_time": "14:30:00",
                "time_accuracy": "Exact",
                "latitude": 26.9124,
                "longitude": 75.7873,
                "timezone": "Asia/Kolkata",
            },
        )
        assert r_create.status_code == 200
        knd_id = r_create.json()["data"]["kundli_id"]
        primary.reset_counts()

        r_2030 = await client.get(
            f"/v1/kundlis/{knd_id}",
            headers=HEADERS,
            params={"reference_date": "2030-01-01"},
        )
        assert r_2030.status_code == 200
        d = r_2030.json()["data"]
        assert d["dasha"]["active_mahadasha"]["start_date"] <= "2030-01-01"
        assert d["dasha"]["active_mahadasha"]["end_date"] >= "2030-01-01"
        assert len(d["dasha"]["next_antardashas"]) == 8
        yogas = {y["name"]: y for y in d["yogas_and_doshas"]}
        assert "Sade Sati" in yogas
        assert "Shani Dhaiya" in yogas
        assert primary.call_count == 0
        assert primary.transit_call_count == 0

        r_bad = await client.get(
            f"/v1/kundlis/{knd_id}",
            headers=HEADERS,
            params={"reference_date": "1994-01-01"},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["status"] == "Invalid Input"


async def test_2_1b_20_cusp_pass_with_caution_vs_strict_and_invalid_bounds(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1b#20 (AT-ASTRO-10): pass-with-caution vs strict mode + bounds checks."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    cusp_snap = RawPlanetarySnapshot(
        provider_name="prokerala",
        lagna_longitude=225.0,
        planets={
            "Sun": RawPlanetPosition("Sun", 118.0, 0.96),
            "Moon": RawPlanetPosition("Moon", 345.0, 12.73),
            "Mars": RawPlanetPosition("Mars", 29.99, 0.63),  # within 0.025° cusp!
            "Mercury": RawPlanetPosition("Mercury", 135.0, 1.67),
            "Jupiter": RawPlanetPosition("Jupiter", 221.0, 0.04),
            "Venus": RawPlanetPosition("Venus", 116.0, 1.24),
            "Saturn": RawPlanetPosition("Saturn", 320.0, -0.06),
            "Rahu": RawPlanetPosition("Rahu", 185.0, -0.05),
            "Ketu": RawPlanetPosition("Ketu", 5.0, -0.05),
        },
    )
    cusp_engine = FakeAstrologyEngine(
        provider_name="prokerala", snapshot_override=cusp_snap
    )
    base_payload = {
        "birth_date": "1995-08-15",
        "birth_time": "14:30:00",
        "time_accuracy": "Exact",
        "latitude": 26.9124,
        "longitude": 75.7873,
        "timezone": "Asia/Kolkata",
    }

    # (a) Default pass-with-caution -> 200 Success, boundary_caution=True, persists row
    app_default = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=cusp_engine,
        backup_engine_override=cusp_engine,
    )
    async with (
        app_default.router.lifespan_context(app_default),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_default), base_url="http://test"
        ) as client,
    ):
        r_ok = await client.post("/v1/kundlis", headers=HEADERS, json=base_payload)
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "Success"
        assert r_ok.json()["data"]["boundary_caution"] is True

        # Future date -> 400 Invalid Input
        r_future = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={**base_payload, "birth_date": "2099-01-01"},
        )
        assert r_future.status_code == 400
        assert r_future.json()["status"] == "Invalid Input"

        # Out-of-India coords -> 422 Needs Location / Boundary Review
        r_oob = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={**base_payload, "latitude": 51.5074, "longitude": -0.1278},
        )
        assert r_oob.status_code == 422
        assert r_oob.json()["status"] == "Needs Location / Boundary Review"

    # (b) strict mode -> 422 boundary_cusp_strict & persists 0 rows
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)
    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE service_config SET value_json = '\"strict\"'::jsonb "
                    "WHERE key = 'boundary_review_mode'"
                )
            )
    finally:
        await engine.dispose()

    app_strict = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=cusp_engine,
        backup_engine_override=cusp_engine,
    )
    async with (
        app_strict.router.lifespan_context(app_strict),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_strict), base_url="http://test"
        ) as client,
    ):
        r_strict = await client.post("/v1/kundlis", headers=HEADERS, json=base_payload)
        assert r_strict.status_code == 422
        body_s = r_strict.json()
        assert body_s["status"] == "Needs Location / Boundary Review"
        assert body_s["error"]["code"] == "boundary_cusp_strict"

    engine2 = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine2.connect() as conn:
            cnt = (
                await conn.execute(text("SELECT COUNT(*) FROM kundli_snapshots"))
            ).scalar_one()
            assert cnt == 0
    finally:
        await engine2.dispose()
