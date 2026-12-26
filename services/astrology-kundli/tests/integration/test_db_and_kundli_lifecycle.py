"""Integration tests for db_astrology schema, dedup, concurrency, and GET /v1/kundlis.

Covers approved cases: 2.1a#05, 2.1a#06, 2.1a#07, 2.1a#13.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from astrology_kundli.adapters.providers.fake_engine import FakeAstrologyEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.main import create_app
from astrology_kundli.settings import DEFAULT_RUNTIME_CONFIG, AstrologySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]
TEST_INTERNAL_KEY = "test-astro-int-key-123"
TEST_ADMIN_KEY = "test-astro-admin-key-456"

HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_01960000000070008000000000000010",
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


async def test_2_1a_13_alembic_schema_constraints_zero_pii_and_idempotent_seed(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
) -> None:
    """Case 2.1a#13: 4 tables, constraints, zero PII cols, idempotent seed_defaults."""
    upgrade_astrology_db(isolated_astrology_test_database)

    engine = create_async_engine(isolated_astrology_test_database)
    try:
        await seed_defaults(engine)
        await seed_defaults(engine)

        async with engine.connect() as conn:
            tables = {
                row[0]
                for row in (
                    await conn.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = 'public'"
                        )
                    )
                ).all()
            }
            expected_tables = {
                "kundli_snapshots",
                "daily_transit_cache",
                "api_quota_counters",
                "service_config",
            }
            assert expected_tables.issubset(tables)

            # Zero PII columns on any table
            cols = (
                await conn.execute(
                    text(
                        "SELECT table_name, column_name "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public'"
                    )
                )
            ).all()
            forbidden_pii = {"user_id", "phone", "name", "email"}
            for table_name, col_name in cols:
                assert col_name.lower() not in forbidden_pii, (
                    f"Forbidden PII column {col_name} found on {table_name}"
                )

            # Check constraints & unique index on kundli_snapshots
            constraints = (
                await conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(c.oid) "
                        "FROM pg_constraint c "
                        "JOIN pg_class t ON c.conrelid = t.oid "
                        "WHERE t.relname = 'kundli_snapshots'"
                    )
                )
            ).all()
            defs = " ".join(row[0] for row in constraints)
            assert "birth_fingerprint" in defs
            assert "birth_date" in defs
            assert "latitude" in defs
            assert "longitude" in defs
            assert "time_accuracy" in defs

            # Verify all 13 documented service_config defaults seeded idempotently
            cfg_rows = (
                await conn.execute(text("SELECT key, value_json FROM service_config"))
            ).all()
            cfg_map = {row[0]: row[1] for row in cfg_rows}
            assert len(DEFAULT_RUNTIME_CONFIG) == 13
            for k, v in DEFAULT_RUNTIME_CONFIG.items():
                assert k in cfg_map, f"Missing seeded config key {k}"
                assert cfg_map[k] == v
    finally:
        await engine.dispose()


async def test_2_1a_05_kundli_dedup_immutability_and_cache_counter(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#05 (AT-ASTRO-03): HH:MM dedup, cache counter, and immutability."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    fake_engine = FakeAstrologyEngine(provider_name="prokerala")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=fake_engine,
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Call 1: HH:MM format
        r1 = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={
                "birth_date": "1995-08-15",
                "birth_time": "14:30",
                "time_accuracy": "Exact",
                "latitude": 26.9124,
                "longitude": 75.7873,
                "timezone": "Asia/Kolkata",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()["data"]
        knd_1 = d1["kundli_id"]
        assert knd_1.startswith("knd_")
        assert d1["cache_hit"] is False
        assert d1["approximate_time"] is False
        assert fake_engine.call_count == 1

        # Call 2: equivalent HH:MM:SS -> cache hit, same kundli_id, no extra engine call
        r2 = await client.post(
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
        assert r2.status_code == 200
        d2 = r2.json()["data"]
        assert d2["kundli_id"] == knd_1
        assert d2["cache_hit"] is True
        assert fake_engine.call_count == 1

        # Call 3: edited time + Approximate -> new kundli_id, snapshot 1 untouched
        r3 = await client.post(
            "/v1/kundlis",
            headers=HEADERS,
            json={
                "birth_date": "1995-08-15",
                "birth_time": "14:45:00",
                "time_accuracy": "Approximate",
                "latitude": 26.9124,
                "longitude": 75.7873,
                "timezone": "Asia/Kolkata",
            },
        )
        assert r3.status_code == 200
        d3 = r3.json()["data"]
        assert d3["kundli_id"] != knd_1
        assert d3["approximate_time"] is True
        assert fake_engine.call_count == 2

    # Check cache counter incremented and snapshot 1 immutable
    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.connect() as conn:
            cache_sum = (
                await conn.execute(
                    text(
                        "SELECT COALESCE(SUM(call_count), 0) "
                        "FROM api_quota_counters WHERE provider_name = 'cache'"
                    )
                )
            ).scalar_one()
            assert cache_sum >= 1

            snap1 = (
                await conn.execute(
                    text(
                        "SELECT birth_time, time_accuracy FROM kundli_snapshots "
                        "WHERE kundli_id = :kid"
                    ),
                    {"kid": knd_1},
                )
            ).first()
            assert snap1 is not None
            assert str(snap1[0]) == "14:30:00"
            assert snap1[1] == "Exact"
    finally:
        await engine.dispose()


async def test_2_1a_06_concurrent_kundli_creation_idempotency(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#06: 5 concurrent POST /v1/kundlis yield 1 row & same knd_id."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    payload = {
        "birth_date": "1992-03-21",
        "birth_time": "08:15:00",
        "time_accuracy": "Exact",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "timezone": "Asia/Kolkata",
    }

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        responses = await asyncio.gather(
            *[
                client.post("/v1/kundlis", headers=HEADERS, json=payload)
                for _ in range(5)
            ]
        )

    assert all(r.status_code == 200 for r in responses)
    ids = {r.json()["data"]["kundli_id"] for r in responses}
    assert len(ids) == 1
    assert next(iter(ids)).startswith("knd_")

    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.connect() as conn:
            row_count = (
                await conn.execute(text("SELECT COUNT(*) FROM kundli_snapshots"))
            ).scalar_one()
            assert row_count == 1
    finally:
        await engine.dispose()


async def test_2_1a_07_get_kundli_zero_external_calls_and_reference_date(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#07 (AT-ASTRO-04): GET /v1/kundlis/{id} 0 external calls & ref date."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _clean_and_seed(isolated_astrology_test_database, upgrade_astrology_db)

    fake_engine = FakeAstrologyEngine(provider_name="prokerala")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=fake_engine,
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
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

        fake_engine.reset_counts()

        # (a) Default reference_date
        r_a = await client.get(f"/v1/kundlis/{knd_id}", headers=HEADERS)
        assert r_a.status_code == 200
        body_a = r_a.json()
        assert body_a["status"] == "Success"
        assert body_a["data"]["kundli_id"] == knd_id
        for key in ("d1", "d9", "dasha", "yogas_and_doshas"):
            assert key in body_a["data"]
        assert fake_engine.call_count == 0
        assert fake_engine.transit_call_count == 0

        # (b) Future reference_date=2030-01-01
        r_b = await client.get(
            f"/v1/kundlis/{knd_id}",
            headers=HEADERS,
            params={"reference_date": "2030-01-01"},
        )
        assert r_b.status_code == 200
        assert r_b.json()["status"] == "Success"
        assert r_b.json()["data"]["kundli_id"] == knd_id
        assert fake_engine.call_count == 0
        assert fake_engine.transit_call_count == 0

        # (c) reference_date < birth_date -> 400 Invalid Input
        r_c = await client.get(
            f"/v1/kundlis/{knd_id}",
            headers=HEADERS,
            params={"reference_date": "1990-01-01"},
        )
        assert r_c.status_code == 400
        assert r_c.json()["status"] == "Invalid Input"

        # (d) Missing kundli_id -> 404 Not Found
        r_d = await client.get("/v1/kundlis/knd_missing", headers=HEADERS)
        assert r_d.status_code == 404
        assert r_d.json()["status"] == "Not Found"
