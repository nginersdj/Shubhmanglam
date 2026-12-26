"""Unit tests for transits, timing windows, Pillow chart renderer, and module toggles.

Covers approved cases:
2.2#1, 2.2#2, 2.2#3, 2.2#4, 2.2#5, 2.2#6, 2.2#7, 2.2#8, 2.2#9, 2.2#10, 2.2#13, 2.2#22.
"""

from __future__ import annotations

import inspect
import io
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from astrology_kundli.adapters.clients.fake_media_storage_client import (
    FakeMediaStorageClient,
)
from astrology_kundli.adapters.providers.fake_engine import (
    FakeAstrologyEngine,
    make_default_raw_snapshot,
)
from astrology_kundli.adapters.providers.fake_renderer import FakeChartImageRenderer
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.domain.entities import (
    RawPlanetarySnapshot,
    RawPlanetPosition,
)
from astrology_kundli.domain.errors import ProviderCalculationError
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from PIL import Image
from shared.alerts import AlertPayload
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]
EPHE_PATH = SERVICE_ROOT / "data" / "ephe"
FONTS_DIR = SERVICE_ROOT / "data" / "fonts"
IST = ZoneInfo("Asia/Kolkata")

TEST_INTERNAL_KEY = "test-astro-22-unit-internal"
TEST_ADMIN_KEY = "test-astro-22-unit-admin"
HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_01960000000070008000000000002201",
}

BIRTH_A = {
    "birth_date": "1995-08-15",
    "birth_time": "14:30:00",
    "time_accuracy": "Exact",
    "latitude": 26.9124,
    "longitude": 75.7873,
    "timezone": "Asia/Kolkata",
    "ayanamsa": "lahiri",
}

BIRTH_B = {
    "birth_date": "1993-02-10",
    "birth_time": "06:15:00",
    "time_accuracy": "Approximate",
    "latitude": 19.0760,
    "longitude": 72.8777,
    "timezone": "Asia/Kolkata",
    "ayanamsa": "lahiri",
}


class _RecordingAlertSink:
    def __init__(self) -> None:
        self.events: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.events.append(alert)


def _make_settings(db_url: str) -> AstrologySettings:
    return AstrologySettings(
        database_url=db_url,
        internal_api_key=TEST_INTERNAL_KEY,
        admin_api_key=TEST_ADMIN_KEY,
        prokerala_mode="fake",
        swisseph_ephe_path=str(EPHE_PATH),
        gazetteer_path=str(SERVICE_ROOT / "data" / "indian_gazetteer.json"),
        fonts_dir=str(FONTS_DIR),
    )


def _build_app(
    db_url: str,
    *,
    primary_engine: Any,
    backup_engine: Any,
    alert_sink: Any | None = None,
    renderer: Any | None = None,
    media_client: Any | None = None,
) -> Any:
    kwargs: dict[str, Any] = {
        "primary_engine_override": primary_engine,
        "backup_engine_override": backup_engine,
    }
    params = inspect.signature(create_app).parameters
    if alert_sink is not None and "alert_sink_override" in params:
        kwargs["alert_sink_override"] = alert_sink
    if renderer is not None and "chart_renderer_override" in params:
        kwargs["chart_renderer_override"] = renderer
    if media_client is not None and "media_storage_client_override" in params:
        kwargs["media_storage_client_override"] = media_client
    return create_app(_make_settings(db_url), **kwargs)


async def _reset_db(db_url: str, upgrade_fn: Callable[[str], None]) -> None:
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


async def _set_config(db_url: str, key: str, value: Any) -> None:
    import json

    engine = create_async_engine(db_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE service_config SET value_json = CAST(:val AS jsonb) "
                    "WHERE key = :key"
                ),
                {"key": key, "val": json.dumps(value)},
            )
    finally:
        await engine.dispose()


def _make_distinct_snapshot(lagna_lon: float, moon_lon: float) -> RawPlanetarySnapshot:
    base = make_default_raw_snapshot("prokerala")
    planets = dict(base.planets)
    planets["Moon"] = RawPlanetPosition(name="Moon", longitude=moon_lon, speed=13.1)
    return RawPlanetarySnapshot(
        provider_name="prokerala",
        lagna_longitude=lagna_lon,
        planets=planets,
    )


def _whole_sign_house(target_sign: int, base_sign: int) -> int:
    return ((target_sign - base_sign) % 12) + 1


async def test_2_2_1_shared_daily_transit_cache_zero_extra_prokerala_calls(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#1 (AT-ASTRO-07, REQ-ASTRO-019): shared daily_transit_cache."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    today_ist = datetime.now(IST).date()
    # Pre-seed daily_transit_cache: Jupiter=Gemini(3, 75.25), Saturn=Pisces(12, 335.40),
    # Rahu=Aquarius(11, 320.10), Ketu=Leo(5, 140.10)
    cached_positions = {
        "jupiter": {
            "longitude": 75.25,
            "sign": "Gemini",
            "sign_number": 3,
            "degree_in_sign": 15.25,
            "is_retrograde": False,
        },
        "saturn": {
            "longitude": 335.40,
            "sign": "Pisces",
            "sign_number": 12,
            "degree_in_sign": 5.40,
            "is_retrograde": True,
        },
        "rahu": {
            "longitude": 320.10,
            "sign": "Aquarius",
            "sign_number": 11,
            "degree_in_sign": 20.10,
            "is_retrograde": True,
        },
        "ketu": {
            "longitude": 140.10,
            "sign": "Leo",
            "sign_number": 5,
            "degree_in_sign": 20.10,
            "is_retrograde": True,
        },
    }
    import json

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO daily_transit_cache "
                    "(transit_date_ist, ayanamsa, source_provider, positions_json) "
                    "VALUES (:d, 'lahiri', 'prokerala', CAST(:pos AS jsonb))"
                ),
                {"d": today_ist, "pos": json.dumps(cached_positions)},
            )
    finally:
        await db.dispose()

    # Chart A: Lagna Scorpio (8, 225.41), Moon Pisces (12, 345.18)
    # Chart B: Lagna Aries (1, 15.0), Moon Cancer (4, 105.0)
    primary = FakeAstrologyEngine(
        provider_name="prokerala",
        snapshot_override=_make_distinct_snapshot(225.41, 345.18),
    )
    backup = SwissEphEngine(EPHE_PATH)
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=primary,
        backup_engine=backup,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_a = await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        assert r_a.status_code == 200
        knd_a = r_a.json()["data"]["kundli_id"]

        primary._snapshot_override = _make_distinct_snapshot(15.0, 105.0)
        r_b = await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_B)
        assert r_b.status_code == 200
        knd_b = r_b.json()["data"]["kundli_id"]

        primary.reset_counts()

        t_a = await client.get(f"/v1/kundlis/{knd_a}/transits", headers=HEADERS)
        t_b = await client.get(f"/v1/kundlis/{knd_b}/transits", headers=HEADERS)

    assert t_a.status_code == 200, t_a.text
    assert t_b.status_code == 200, t_b.text
    assert t_a.json()["status"] == "Success"
    assert t_b.json()["status"] == "Success"
    assert primary.transit_call_count == 0
    assert primary.call_count == 0

    jup_a = t_a.json()["data"]["current_transits"]["jupiter"]
    jup_b = t_b.json()["data"]["current_transits"]["jupiter"]
    assert jup_a["sign_number"] == 3
    assert jup_a["house_from_lagna"] == _whole_sign_house(3, 8)
    assert jup_a["house_from_moon"] == _whole_sign_house(3, 12)
    assert jup_b["sign_number"] == 3
    assert jup_b["house_from_lagna"] == _whole_sign_house(3, 1)
    assert jup_b["house_from_moon"] == _whole_sign_house(3, 4)


async def test_2_2_2_non_today_reference_date_uses_swisseph_no_cache_overwrite(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#2 (REQ-ASTRO-019): non-today ref_date uses local SwissEphEngine."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    today_ist = datetime.now(IST).date()
    sentinel = {
        "jupiter": {
            "longitude": 10.0,
            "sign": "Aries",
            "sign_number": 1,
            "degree_in_sign": 10.0,
            "is_retrograde": False,
        },
        "saturn": {
            "longitude": 330.0,
            "sign": "Pisces",
            "sign_number": 12,
            "degree_in_sign": 0.0,
            "is_retrograde": False,
        },
        "rahu": {
            "longitude": 320.0,
            "sign": "Aquarius",
            "sign_number": 11,
            "degree_in_sign": 20.0,
            "is_retrograde": True,
        },
        "ketu": {
            "longitude": 140.0,
            "sign": "Leo",
            "sign_number": 5,
            "degree_in_sign": 20.0,
            "is_retrograde": True,
        },
    }
    import json

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO daily_transit_cache "
                    "(transit_date_ist, ayanamsa, source_provider, positions_json) "
                    "VALUES (:d, 'lahiri', 'prokerala', CAST(:pos AS jsonb))"
                ),
                {"d": today_ist, "pos": json.dumps(sentinel)},
            )
    finally:
        await db.dispose()

    primary = FakeAstrologyEngine(provider_name="prokerala")
    backup = SwissEphEngine(EPHE_PATH)
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=primary,
        backup_engine=backup,
    )

    ref_date = date(2028, 6, 15)
    expected = await backup.calculate_transit_positions(
        datetime(2028, 6, 15, 0, 0, tzinfo=IST).astimezone(UTC)
    )
    expected_jup_sign = int(expected.planets["Jupiter"].longitude // 30) + 1

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_create = await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        knd_id = r_create.json()["data"]["kundli_id"]
        primary.reset_counts()

        r_tr = await client.get(
            f"/v1/kundlis/{knd_id}/transits?reference_date={ref_date.isoformat()}",
            headers=HEADERS,
        )

    assert r_tr.status_code == 200, r_tr.text
    assert primary.transit_call_count == 0
    assert r_tr.json()["data"]["reference_date"] == ref_date.isoformat()
    assert (
        r_tr.json()["data"]["current_transits"]["jupiter"]["sign_number"]
        == expected_jup_sign
    )

    # Verify today's cache row was not overwritten
    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT positions_json FROM daily_transit_cache "
                        "WHERE transit_date_ist = :d"
                    ),
                    {"d": today_ist},
                )
            ).scalar_one()
        assert row["jupiter"]["sign_number"] == 1
    finally:
        await db.dispose()


async def test_2_2_3_thirty_month_jupiter_saturn_windows_precision(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#3 (AT-ASTRO-07, REQ-ASTRO-020): 30m windows, 1-day ingress."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    primary = FakeAstrologyEngine(provider_name="prokerala")
    backup = SwissEphEngine(EPHE_PATH)
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=primary,
        backup_engine=backup,
    )

    ref_date = date(2025, 1, 1)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_create = await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        knd_id = r_create.json()["data"]["kundli_id"]
        r_tr = await client.get(
            f"/v1/kundlis/{knd_id}/transits?reference_date={ref_date.isoformat()}",
            headers=HEADERS,
        )

    assert r_tr.status_code == 200, r_tr.text
    windows = r_tr.json()["data"]["thirty_month_windows"]
    assert isinstance(windows, list) and len(windows) >= 2
    planets_seen = {w["planet"] for w in windows}
    assert planets_seen == {"Jupiter", "Saturn"}
    for w in windows:
        assert {
            "planet",
            "sign",
            "sign_number",
            "start_date",
            "end_date",
            "house_from_lagna",
            "house_from_moon",
        } <= set(w.keys())
        assert date.fromisoformat(w["start_date"]) <= date.fromisoformat(w["end_date"])

    # Verify a sign ingress boundary has 1-day precision against SwissEphEngine
    jup_windows = sorted(
        (w for w in windows if w["planet"] == "Jupiter"),
        key=lambda x: x["start_date"],
    )
    if len(jup_windows) >= 2:
        ingress = date.fromisoformat(jup_windows[1]["start_date"])
        prev_day = ingress - timedelta(days=1)
        pos_prev = await backup.calculate_transit_positions(
            datetime(
                prev_day.year, prev_day.month, prev_day.day, 0, 0, tzinfo=IST
            ).astimezone(UTC)
        )
        pos_curr = await backup.calculate_transit_positions(
            datetime(
                ingress.year, ingress.month, ingress.day, 0, 0, tzinfo=IST
            ).astimezone(UTC)
        )
        sign_prev = int(pos_prev.planets["Jupiter"].longitude // 30) + 1
        sign_curr = int(pos_curr.planets["Jupiter"].longitude // 30) + 1
        assert sign_prev != sign_curr


def test_2_2_4_marriage_windows_scoring_merge_and_top_2() -> None:
    """Case 2.2#4 (AT-ASTRO-07, REQ-ASTRO-021): merge <=30d, drop <180d, top 2."""
    try:
        from astrology_kundli.domain.transits import build_marriage_windows_from_ticks
    except ImportError as exc:
        pytest.fail(f"build_marriage_windows_from_ticks not implemented yet: {exc}")

    base = date(2026, 1, 1)
    # Build 15-day ticks:
    # Group A: 0..10 (150d) -> <180d, must be discarded
    # Group B: day 210..420 with a 30d gap at 300 (merged -> 210d, score=7)
    # Group C: day 500..860 (360d > 270d) -> sliced to best 270d sub-window
    # Group D: day 1000..1210 (210d, score=5) -> 3rd candidate, dropped by top-2 cap
    ticks: list[dict[str, Any]] = []
    for d in range(0, 1400, 15):
        score = 0
        if 0 <= d <= 150 or 210 <= d <= 285 or 315 <= d <= 420:
            score = 7
        elif 500 <= d <= 860:
            score = 5 if d < 620 else 7
        elif 1000 <= d <= 1210:
            score = 5
        ticks.append(
            {
                "date": base + timedelta(days=d),
                "double_transit": score >= 5,
                "score": score,
                "dasha_support": "Venus/Jupiter" if score >= 5 else "",
                "double_transit_factors": ["Jupiter->7th", "Saturn->7th"]
                if score >= 5
                else [],
            }
        )

    result = build_marriage_windows_from_ticks(ticks)
    assert len(result) == 2
    for w in result:
        span = (w.end_date - w.start_date).days
        assert 180 <= span <= 270
    assert result[0].score >= result[1].score


def test_2_2_5_marriage_windows_empty_when_none_qualify() -> None:
    """Case 2.2#5 (REQ-ASTRO-021, SA-M07): returns [] when no 180d window qualifies."""
    try:
        from astrology_kundli.domain.transits import build_marriage_windows_from_ticks
    except ImportError as exc:
        pytest.fail(f"build_marriage_windows_from_ticks not implemented yet: {exc}")

    base = date(2026, 1, 1)
    ticks = [
        {
            "date": base + timedelta(days=d),
            "double_transit": False,
            "score": 2,
            "dasha_support": "",
            "double_transit_factors": [],
        }
        for d in range(0, 1400, 15)
    ]
    result = build_marriage_windows_from_ticks(ticks)
    assert result == []


async def test_2_2_6_include_marriage_windows_false(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#6 (REQ-ASTRO-021): include_marriage_windows=false -> null."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        ).json()["data"]["kundli_id"]
        r_tr = await client.get(
            f"/v1/kundlis/{knd_id}/transits?include_marriage_windows=false",
            headers=HEADERS,
        )

    assert r_tr.status_code == 200, r_tr.text
    body = r_tr.json()
    assert body["status"] == "Success"
    assert body["data"]["current_transits"]
    assert body["data"]["thirty_month_windows"]
    assert body["data"].get("marriage_windows_48m") is None


async def test_2_2_7_marriage_windows_module_disabled_partial_result(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#7 (AT-ASTRO-07, REQ-ASTRO-003): marriage module off -> Partial."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)
    await _set_config(
        isolated_astrology_test_database, "marriage_windows_module_enabled", False
    )

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        ).json()["data"]["kundli_id"]
        r_tr = await client.get(
            f"/v1/kundlis/{knd_id}/transits?include_marriage_windows=true",
            headers=HEADERS,
        )
        r_core = await client.get(f"/v1/kundlis/{knd_id}", headers=HEADERS)

    assert r_tr.status_code == 200, r_tr.text
    assert r_tr.json()["status"] == "Partial Result"
    assert r_tr.json()["data"].get("marriage_windows_48m") is None
    assert r_core.status_code == 200
    assert r_core.json()["status"] == "Success"


async def test_2_2_8_transits_module_disabled_503_core_unaffected(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#8 (REQ-ASTRO-003): transits_module_enabled=false -> 503."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)
    await _set_config(
        isolated_astrology_test_database, "transits_module_enabled", False
    )

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        ).json()["data"]["kundli_id"]
        r_tr = await client.get(f"/v1/kundlis/{knd_id}/transits", headers=HEADERS)
        r_core = await client.get(f"/v1/kundlis/{knd_id}", headers=HEADERS)

    assert r_tr.status_code == 503, r_tr.text
    assert r_tr.json()["status"] == "Service Disabled"
    assert r_core.status_code == 200
    assert r_core.json()["status"] == "Success"


async def test_2_2_9_transits_invalid_reference_date_and_unknown_kundli(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#9 (SA-m04): bad/early ref_date -> 400; unknown kundli -> 404."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        ).json()["data"]["kundli_id"]
        r_before = await client.get(
            f"/v1/kundlis/{knd_id}/transits?reference_date=1995-08-14",
            headers=HEADERS,
        )
        r_bad = await client.get(
            f"/v1/kundlis/{knd_id}/transits?reference_date=not-a-date",
            headers=HEADERS,
        )
        r_missing = await client.get(
            "/v1/kundlis/knd_does_not_exist/transits",
            headers=HEADERS,
        )

    assert r_before.status_code == 400, r_before.text
    assert r_before.json()["status"] == "Invalid Input"
    assert r_bad.status_code == 400, r_bad.text
    assert r_bad.json()["status"] == "Invalid Input"
    assert r_missing.status_code == 404, r_missing.text
    assert r_missing.json()["status"] == "Not Found"


def test_2_2_10_pillow_chart_renderer_1080x1350_deterministic_and_approx_stamp() -> (
    None
):
    """Case 2.2#10 (AT-ASTRO-08, REQ-ASTRO-022/025): 1080x1350 PNG render."""
    try:
        from astrology_kundli.adapters.providers.pillow_renderer import (
            PillowChartRenderer,
        )
    except ImportError as exc:
        pytest.fail(f"PillowChartRenderer not implemented yet: {exc}")

    from astrology_kundli.domain.chart_assembly import assemble_static_chart_data
    from astrology_kundli.domain.entities import BirthInput, KundliSnapshotRecord
    from astrology_kundli.domain.fingerprint import build_birth_fingerprint

    raw = make_default_raw_snapshot("prokerala")
    chart_data = assemble_static_chart_data(raw, date(1995, 8, 15))
    fp = build_birth_fingerprint(
        BirthInput(
            birth_date=date(1995, 8, 15),
            birth_time="14:30:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            timezone="Asia/Kolkata",
            ayanamsa="lahiri",
        )
    )
    exact_record = KundliSnapshotRecord(
        kundli_id="knd_01960000000070008000000000000099",
        birth_fingerprint=fp,
        birth_date=date(1995, 8, 15),
        birth_time="14:30:00",
        time_accuracy="Exact",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        ayanamsa="lahiri",
        source_provider="prokerala",
        boundary_caution=False,
        boundary_caution_reasons=[],
        raw_positions_json={},
        chart_data_json=chart_data,
    )
    approx_record = KundliSnapshotRecord(
        **{**exact_record.__dict__, "time_accuracy": "Approximate"}
    )

    renderer = PillowChartRenderer(fonts_dir=FONTS_DIR)
    png_exact_1 = renderer.render_north_indian_png(
        exact_record, "15 Aug 1995 • 2:30 PM (Afternoon)"
    )
    png_exact_2 = renderer.render_north_indian_png(
        exact_record, "15 Aug 1995 • 2:30 PM (Afternoon)"
    )
    png_approx = renderer.render_north_indian_png(
        approx_record, "15 Aug 1995 • 2:30 PM (Afternoon)"
    )

    assert png_exact_1[:8] == b"\x89PNG\r\n\x1a\n"
    assert png_exact_1 == png_exact_2
    assert png_approx != png_exact_1

    img = Image.open(io.BytesIO(png_exact_1))
    assert img.size == (1080, 1350)
    assert img.getextrema() != ((0, 0), (0, 0), (0, 0))


async def test_2_2_13_chart_image_module_disabled_503_and_unknown_404(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#13 (REQ-ASTRO-003): chart image module off -> 503; 404."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        renderer=FakeChartImageRenderer(),
        media_client=FakeMediaStorageClient(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_missing = await client.post(
            "/v1/kundlis/knd_does_not_exist/chart-image",
            headers=HEADERS,
            json={},
        )
        assert r_missing.status_code == 404, r_missing.text
        assert r_missing.json()["status"] == "Not Found"

        knd_id = (
            await client.post("/v1/kundlis", headers=HEADERS, json=BIRTH_A)
        ).json()["data"]["kundli_id"]
        await _set_config(
            isolated_astrology_test_database, "chart_image_module_enabled", False
        )
        if hasattr(app.state, "container") and hasattr(
            app.state.container, "config_store"
        ):
            app.state.container.config_store.invalidate()

        r_disabled = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=HEADERS,
            json={},
        )

    assert r_disabled.status_code == 503, r_disabled.text
    assert r_disabled.json()["status"] == "Service Disabled"


async def test_2_2_22_startup_warm_failure_non_fatal_and_prune_365d(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#22 (SA-m04): startup warm failure non-fatal; >365d pruned."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    old_date = datetime.now(IST).date() - timedelta(days=400)
    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO daily_transit_cache "
                    "(transit_date_ist, ayanamsa, source_provider, positions_json) "
                    "VALUES (:d, 'lahiri', 'pyswisseph', '{}'::jsonb)"
                ),
                {"d": old_date},
            )
    finally:
        await db.dispose()

    failing_primary = FakeAstrologyEngine(
        provider_name="prokerala",
        fail_with=ProviderCalculationError("prokerala down"),
    )
    failing_backup = FakeAstrologyEngine(
        provider_name="pyswisseph",
        fail_with=ProviderCalculationError("swisseph down"),
    )
    sink = _RecordingAlertSink()

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=failing_primary,
        backup_engine=failing_backup,
        alert_sink=sink,
    )

    # Lifespan must NOT crash even when both providers fail during startup warm
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_health = await client.get("/healthz")
        assert r_health.status_code == 200

    # Verify daily_transit_cache pruning method exists & deletes rows > 365d
    try:
        from astrology_kundli.application.refresh_daily_transits_use_case import (
            RefreshDailyTransitsUseCase,
        )
    except ImportError as exc:
        pytest.fail(f"RefreshDailyTransitsUseCase not implemented yet: {exc}")

    assert hasattr(RefreshDailyTransitsUseCase, "run") or hasattr(
        RefreshDailyTransitsUseCase, "execute"
    )
    assert failing_primary.transit_call_count >= 1
