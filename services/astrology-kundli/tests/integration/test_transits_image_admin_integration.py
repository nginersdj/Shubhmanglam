"""Integration tests for chart-image lifecycle, quotas, admin, worker & media.

Covers approved cases:
2.2#11, 2.2#12, 2.2#14, 2.2#15, 2.2#16, 2.2#17, 2.2#18, 2.2#19, 2.2#20, 2.2#21, 2.2#25.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import os
from collections.abc import Callable
from datetime import datetime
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
from astrology_kundli.domain.errors import ProviderCalculationError
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from shared.alerts import AlertPayload
from shared.logging import configure_logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]
EPHE_PATH = SERVICE_ROOT / "data" / "ephe"
FONTS_DIR = SERVICE_ROOT / "data" / "fonts"
IST = ZoneInfo("Asia/Kolkata")

TEST_INTERNAL_KEY = "test-astro-22-int-internal"
TEST_ADMIN_KEY = "test-astro-22-int-admin"

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_01960000000070008000000000002211",
}
ADMIN_HEADERS = {
    "X-Admin-Api-Key": TEST_ADMIN_KEY,
    "X-Operator-Id": "ops_admin_42",
    "X-Trace-Id": "trc_01960000000070008000000000002219",
}


def _birth_payload(minute: int = 30, hour: int = 14) -> dict[str, Any]:
    return {
        "birth_date": "1995-08-15",
        "birth_time": f"{hour:02d}:{minute:02d}:00",
        "time_accuracy": "Approximate",
        "latitude": 26.9124,
        "longitude": 75.7873,
        "timezone": "Asia/Kolkata",
        "ayanamsa": "lahiri",
    }


class _RecordingAlertSink:
    def __init__(self) -> None:
        self.events: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.events.append(alert)


def _build_app(
    db_url: str,
    *,
    primary_engine: Any,
    backup_engine: Any,
    alert_sink: Any | None = None,
    renderer: Any | None = None,
    media_client: Any | None = None,
    media_storage_base_url: str = "http://media-storage:8007",
    prokerala_secret: str = "top-secret-pk-value",
) -> Any:
    settings = AstrologySettings(
        database_url=db_url,
        internal_api_key=TEST_INTERNAL_KEY,
        admin_api_key=TEST_ADMIN_KEY,
        media_storage_base_url=media_storage_base_url,
        prokerala_mode="fake",
        prokerala_client_id="pk-client-id-hidden",
        prokerala_client_secret=prokerala_secret,
        swisseph_ephe_path=str(EPHE_PATH),
        gazetteer_path=str(SERVICE_ROOT / "data" / "indian_gazetteer.json"),
        fonts_dir=str(FONTS_DIR),
    )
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
    return create_app(settings, **kwargs)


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


async def test_2_2_11_chart_image_create_reuse_and_force_regenerate(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#11 (AT-ASTRO-08, REQ-ASTRO-022/023): render, reuse, force_regen."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    renderer = FakeChartImageRenderer()
    media = FakeMediaStorageClient()
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        renderer=renderer,
        media_client=media,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]

        r1 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={"force_regenerate": False},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()["data"]
        assert d1["reused"] is False
        med1 = d1["media_id"]
        assert med1.startswith("med_")
        assert renderer.call_count == 1
        assert media.call_count == 1
        assert media.uploads[0].category == "chart_images"
        assert media.uploads[0].idempotency_key == f"chart:{knd_id}:1"

        # Call 2: reuse existing med_*
        r2 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={"force_regenerate": False},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["data"]["media_id"] == med1
        assert r2.json()["data"]["reused"] is True
        assert renderer.call_count == 1
        assert media.call_count == 1

        # Call 3: force_regenerate=true -> version 2
        r3 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={"force_regenerate": True},
        )
        assert r3.status_code == 200, r3.text
        d3 = r3.json()["data"]
        assert d3["reused"] is False
        assert d3["media_id"] != med1
        assert renderer.call_count == 2
        assert media.call_count == 2
        assert media.uploads[1].idempotency_key == f"chart:{knd_id}:2"

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT chart_image_media_id, chart_image_version "
                        "FROM kundli_snapshots WHERE kundli_id = :id"
                    ),
                    {"id": knd_id},
                )
            ).one()
        assert row[0] == d3["media_id"]
        assert row[1] == 2
    finally:
        await db.dispose()


async def test_2_2_12_media_storage_failure_502_alert_and_snapshot_unchanged(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#12 (AT-ASTRO-09, REQ-ASTRO-024): 502 Image Storage Failed."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    media = FakeMediaStorageClient()
    sink = _RecordingAlertSink()
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        renderer=FakeChartImageRenderer(),
        media_client=media,
        alert_sink=sink,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]

        # Unlinked failure
        media.set_failure(RuntimeError("Storage Unavailable"))
        r_fail1 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={},
        )
        assert r_fail1.status_code == 502, r_fail1.text
        assert r_fail1.json()["status"] == "Image Storage Failed"
        assert any(e.category == "chart_image_storage_failed" for e in sink.events)

        # Core chart still healthy
        r_core = await client.get(f"/v1/kundlis/{knd_id}", headers=INTERNAL_HEADERS)
        assert r_core.status_code == 200
        assert r_core.json()["data"]["chart_image_media_id"] is None

        # Link succeeds, then force_regenerate fails -> keeps med_old
        media.set_failure(None)
        r_ok = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={},
        )
        assert r_ok.status_code == 200
        med_old = r_ok.json()["data"]["media_id"]

        media.set_failure(RuntimeError("timeout"))
        r_fail2 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={"force_regenerate": True},
        )
        assert r_fail2.status_code == 502
        assert r_fail2.json()["status"] == "Image Storage Failed"

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT chart_image_media_id, chart_image_version "
                        "FROM kundli_snapshots WHERE kundli_id = :id"
                    ),
                    {"id": knd_id},
                )
            ).one()
        assert row[0] == med_old
        assert row[1] == 1
    finally:
        await db.dispose()


async def test_2_2_14_concurrent_chart_image_serialized_single_upload(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#14 (SA-M07): concurrent chart-image calls serialize via FOR UPDATE."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    renderer = FakeChartImageRenderer()
    media = FakeMediaStorageClient()
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        renderer=renderer,
        media_client=media,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]

        r1, r2 = await asyncio.gather(
            client.post(
                f"/v1/kundlis/{knd_id}/chart-image", headers=INTERNAL_HEADERS, json={}
            ),
            client.post(
                f"/v1/kundlis/{knd_id}/chart-image", headers=INTERNAL_HEADERS, json={}
            ),
        )

    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["data"]["media_id"] == r2.json()["data"]["media_id"]
    assert sorted([r1.json()["data"]["reused"], r2.json()["data"]["reused"]]) == [
        False,
        True,
    ]
    assert renderer.call_count == 1
    assert media.call_count == 1


async def test_2_2_15_display_birth_label_never_persisted_or_logged(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#15 (REQ-ASTRO-002): display_birth_label never persisted or logged."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    buf = io.StringIO()
    configure_logging("astrology-kundli", stream=buf)
    secret_label = "Secret Name 1995"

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
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]
        r_img = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=INTERNAL_HEADERS,
            json={"display_birth_label": secret_label},
        )
        assert r_img.status_code == 200, r_img.text

    assert secret_label not in buf.getvalue()

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            raw_row = (
                await conn.execute(
                    text(
                        "SELECT row_to_json(k)::text FROM kundli_snapshots k "
                        "WHERE kundli_id = :id"
                    ),
                    {"id": knd_id},
                )
            ).scalar_one()
        assert secret_label not in raw_row
    finally:
        await db.dispose()


async def test_2_2_16_quota_cap_without_fallback_returns_429(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#16 (AT-ASTRO-11, REQ-ASTRO-029, D-024): cap without fallback -> 429."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    # Pre-seed today's daily_transit_cache so lifespan startup warm does not
    # consume the 1-call Prokerala daily quota before r1 runs (D-047).
    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO daily_transit_cache "
                    "(transit_date_ist, ayanamsa, source_provider, positions_json) "
                    "VALUES (:d, 'lahiri', 'prokerala', '{}'::jsonb)"
                ),
                {"d": datetime.now(IST).date()},
            )
    finally:
        await db.dispose()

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
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={
                "prokerala_daily_limit": 1,
                "quota_fallback_on_cap": False,
                "backup_engine_enabled": True,
            },
        )
        assert r_patch.status_code == 200, r_patch.text

        r1 = await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=10)
        )
        r2 = await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=20)
        )

    assert r1.status_code == 200
    assert r2.status_code == 429, r2.text
    assert r2.json()["status"] == "Quota / Budget Exceeded"


async def test_2_2_17_quota_cap_with_fallback_uses_swisseph_and_alerts(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#17 (REQ-ASTRO-029, D-024): cap with fallback -> swisseph + alert."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    sink = _RecordingAlertSink()
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        alert_sink=sink,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={
                "prokerala_daily_limit": 1,
                "quota_fallback_on_cap": True,
                "backup_engine_enabled": True,
            },
        )
        assert r_patch.status_code == 200, r_patch.text

        r1 = await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=11)
        )
        r2 = await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=22)
        )
        r_met = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r_met.status_code == 200
    assert r_met.json()["data"]["fallback_count_today"] >= 1
    assert any(
        e.category == "astrology_provider_fallback" and e.severity == "warning"
        for e in sink.events
    )


async def test_2_2_18_quota_threshold_alerts_75_and_90_deduplicated(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#18 (REQ-ASTRO-029): 75% and 90% alerts fire once each."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    sink = _RecordingAlertSink()
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        alert_sink=sink,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={"prokerala_daily_limit": 10},
        )
        assert r_patch.status_code == 200, r_patch.text

        for i in range(10):
            r = await client.post(
                "/v1/kundlis",
                headers=INTERNAL_HEADERS,
                json=_birth_payload(minute=i, hour=10),
            )
            assert r.status_code == 200

    threshold_alerts = [
        e for e in sink.events if e.category == "prokerala_quota_threshold"
    ]
    assert len(threshold_alerts) == 2


async def test_2_2_19_admin_pause_disables_all_5_endpoints_and_hides_secrets(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#19 (AT-ASTRO-11, REQ-ASTRO-004): service_enabled=false -> 503."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    secret = "ultra-secret-prokerala-key-999"
    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        prokerala_secret=secret,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]

        r_patch = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={"service_enabled": False},
        )
        assert r_patch.status_code == 200, r_patch.text
        assert r_patch.json()["data"]["service_enabled"] is False

        r_get = await client.get("/v1/admin/config", headers=ADMIN_HEADERS)
        assert r_get.status_code == 200
        assert r_get.json()["data"]["service_enabled"] is False
        assert secret not in r_get.text
        assert TEST_INTERNAL_KEY not in r_get.text
        assert TEST_ADMIN_KEY not in r_get.text

        calls = [
            await client.post(
                "/v1/locations/resolve",
                headers=INTERNAL_HEADERS,
                json={"query": "Jaipur"},
            ),
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=55)
            ),
            await client.get(f"/v1/kundlis/{knd_id}", headers=INTERNAL_HEADERS),
            await client.get(
                f"/v1/kundlis/{knd_id}/transits", headers=INTERNAL_HEADERS
            ),
            await client.post(
                f"/v1/kundlis/{knd_id}/chart-image", headers=INTERNAL_HEADERS, json={}
            ),
        ]
        for resp in calls:
            assert resp.status_code == 503, resp.text
            assert resp.json()["status"] == "Service Disabled"

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            updated_by = (
                await conn.execute(
                    text(
                        "SELECT updated_by FROM service_config "
                        "WHERE key = 'service_enabled'"
                    )
                )
            ).scalar_one()
        assert updated_by == "ops_admin_42"
    finally:
        await db.dispose()


async def test_2_2_20_admin_metrics_accuracy(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#20 (AT-ASTRO-11, REQ-ASTRO-029): admin metrics exact values."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(
            provider_name="prokerala",
            snapshot_override=make_default_raw_snapshot("prokerala"),
        ),
        backup_engine=SwissEphEngine(EPHE_PATH),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1 miss + 1 hit
        await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=30)
        )
        await client.post(
            "/v1/kundlis", headers=INTERNAL_HEADERS, json=_birth_payload(minute=30)
        )
        r_met = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)

    assert r_met.status_code == 200, r_met.text
    m = r_met.json()["data"]
    assert m["total_kundlis"] == 1
    assert m["prokerala_calls_today"] >= 1
    assert m["prokerala_calls_month"] >= 1
    assert 0.0 <= m["cache_hit_rate"] <= 1.0
    assert m["fallback_count_today"] == 0
    assert m["fallback_rate_today"] == 0.0
    assert m["provider_error_rate_today"] == 0.0


async def test_2_2_21_refresh_daily_transits_healthy_and_fallback(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
) -> None:
    """Case 2.2#21 (REQ-ASTRO-019, SA-m04): daily transit refresh + fallback."""
    try:
        from astrology_kundli.application.refresh_daily_transits_use_case import (
            RefreshDailyTransitsUseCase,
        )
    except ImportError as exc:
        pytest.fail(f"RefreshDailyTransitsUseCase not implemented yet: {exc}")

    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)
    today_ist = datetime.now(IST).date()

    healthy_primary = FakeAstrologyEngine(provider_name="prokerala")
    backup = SwissEphEngine(EPHE_PATH)
    sink = _RecordingAlertSink()

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=healthy_primary,
        backup_engine=backup,
        alert_sink=sink,
    )
    async with app.router.lifespan_context(app):
        assert isinstance(
            app.state.container.refresh_daily_transits_use_case,
            RefreshDailyTransitsUseCase,
        )
        uc = app.state.container.refresh_daily_transits_use_case
        await uc.execute(today_ist)

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT source_provider, positions_json "
                        "FROM daily_transit_cache WHERE transit_date_ist = :d"
                    ),
                    {"d": today_ist},
                )
            ).one()
        assert row[0] == "prokerala"
        assert set(row[1].keys()) == {"jupiter", "saturn", "rahu", "ketu"}
    finally:
        await db.dispose()

    # Now test fallback when Prokerala fails
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)
    failing_primary = FakeAstrologyEngine(
        provider_name="prokerala",
        fail_with=ProviderCalculationError("timeout"),
    )
    sink2 = _RecordingAlertSink()
    app2 = _build_app(
        isolated_astrology_test_database,
        primary_engine=failing_primary,
        backup_engine=backup,
        alert_sink=sink2,
    )
    async with app2.router.lifespan_context(app2):
        await app2.state.container.refresh_daily_transits_use_case.execute(today_ist)

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.connect() as conn:
            provider = (
                await conn.execute(
                    text(
                        "SELECT source_provider FROM daily_transit_cache "
                        "WHERE transit_date_ist = :d"
                    ),
                    {"d": today_ist},
                )
            ).scalar_one()
        assert provider == "pyswisseph"
        assert any(e.category == "astrology_provider_fallback" for e in sink2.events)
    finally:
        await db.dispose()


async def test_2_2_25_real_media_storage_upload_and_reuse(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#25 (AT-ASTRO-08): real local media-storage PNG upload & reuse."""
    media_url = os.environ.get(
        "MEDIA_STORAGE_TEST_URL", "http://localhost:8007"
    ).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.0) as probe:
            r_health = await probe.get(f"{media_url}/healthz")
            if r_health.status_code != 200:
                pytest.skip(
                    f"media-storage not healthy at {media_url}: {r_health.status_code}"
                )
    except Exception as exc:
        pytest.skip(f"real local media-storage not running at {media_url}: {exc}")

    media_internal_key = os.environ.get(
        "MEDIA_STORAGE_INTERNAL_API_KEY",
        os.environ.get("INTERNAL_API_KEY", "change-me-internal-api-key"),
    )
    media_headers = {
        **INTERNAL_HEADERS,
        "X-Internal-Api-Key": media_internal_key,
    }
    monkeypatch.setenv("INTERNAL_API_KEY", media_internal_key)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(
        isolated_astrology_test_database,
        primary_engine=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine=SwissEphEngine(EPHE_PATH),
        media_storage_base_url=media_url,
    )
    app.state.container.media_client._internal_api_key = media_internal_key

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=media_headers, json=_birth_payload()
            )
        ).json()["data"]["kundli_id"]

        r1 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=media_headers,
            json={},
        )
        assert r1.status_code == 200, r1.text
        med_id = r1.json()["data"]["media_id"]
        assert r1.json()["data"]["reused"] is False

        async with httpx.AsyncClient(timeout=5.0) as media_probe:
            r_info = await media_probe.get(
                f"{media_url}/v1/media/{med_id}",
                headers=media_headers,
            )
            assert r_info.status_code == 200, r_info.text
            assert r_info.json()["data"]["category"] == "chart_images"
            assert r_info.json()["data"]["expires_at"] is None

        r2 = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image",
            headers=media_headers,
            json={},
        )
        assert r2.status_code == 200
        assert r2.json()["data"]["media_id"] == med_id
        assert r2.json()["data"]["reused"] is True
