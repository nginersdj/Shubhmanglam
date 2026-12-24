"""Contract tests for /v1/admin/config and /v1/admin/metrics (1.1b#8-1.1b#10)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.domain.entities import MediaRecord, TempAccessLink
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.main import create_app

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x22" * 32
VALID_PDF = b"%PDF-1.7\n%test-pdf-payload\n%%EOF"


def _internal_headers(*, idem_key: str | None = None) -> dict[str, str]:
    hdrs = {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "astrology-kundli",
        "X-Trace-Id": "trc_test_11b_admin",
    }
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


def _admin_headers(
    *,
    api_key: str | None = "test-admin-key",
    operator_id: str | None = "op_1",
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": "trc_test_11b_admin"}
    if api_key is not None:
        hdrs["X-Admin-Api-Key"] = api_key
    if operator_id is not None:
        hdrs["X-Operator-Id"] = operator_id
    return hdrs


def _seed_record(
    media_id: str,
    *,
    category: str = "chart_images",
    status: MediaLifecycleStatus = MediaLifecycleStatus.ACTIVE,
    size_bytes: int = len(VALID_PNG),
    created_at: datetime | None = None,
) -> MediaRecord:
    now = created_at or datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    return MediaRecord(
        media_id=media_id,
        category=category,
        status=status,
        file_type="image/png",
        size_bytes=size_bytes,
        sha256="b" * 64,
        storage_backend="fake",
        storage_key=f"{category}/2026/12/25/{media_id}.bin",
        source_mode="direct_upload",
        ttl_seconds=None,
        expires_at=None,
        created_at=now,
        deleted_at=now if status != MediaLifecycleStatus.ACTIVE else None,
        updated_at=now,
    )


async def test_1_1b_8_admin_config_toggles_and_storage_capacity_alerts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#8 (AT-MEDIA-011): Defaults, pause/maint toggles, I/O & capacity alerts."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=t0)
    rec = _seed_record("med_1", created_at=t0)
    harness.db.media_records["med_1"] = rec
    harness.storage.objects[rec.storage_key] = VALID_PNG
    app = create_app(harness.container)

    base_prefix = (
        f"{harness.container.settings.media_internal_base_url}/v1/internal/download/"
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) GET /v1/admin/config returns all v1 safe defaults
        r_cfg = await client.get("/v1/admin/config", headers=_admin_headers())
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()["data"]
        assert cfg["maintenance_mode"] is False
        assert cfg["writes_paused"] is False
        assert cfg["temp_link_base_sec"] == 300
        assert cfg["temp_link_extend_sec"] == 180
        assert cfg["capacity_warn_threshold_pct"] == 80
        assert cfg["capacity_critical_threshold_pct"] == 90
        assert set(cfg["categories"].keys()) == {
            "user_voice_notes",
            "generated_voice_replies",
            "chart_images",
        }

        # (b) writes_paused=true -> POST /v1/media 503; reads/download/metrics 200
        r_wp = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(),
            json={"writes_paused": True},
        )
        assert r_wp.status_code == 200
        assert r_wp.json()["data"]["writes_paused"] is True

        r_store_wp = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="wp-1"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_store_wp.status_code == 503
        assert r_store_wp.json()["status"] == "Service Disabled"

        r_info_wp = await client.get("/v1/media/med_1", headers=_internal_headers())
        assert r_info_wp.status_code == 200

        r_link_wp = await client.post(
            "/v1/media/med_1/temp-link", headers=_internal_headers()
        )
        assert r_link_wp.status_code == 200
        token = r_link_wp.json()["data"]["download_url"].removeprefix(base_prefix)

        r_dl_wp = await client.get(
            f"/v1/internal/download/{token}", headers=_internal_headers()
        )
        assert r_dl_wp.status_code == 200

        r_metrics_wp = await client.get("/v1/admin/metrics", headers=_admin_headers())
        assert r_metrics_wp.status_code == 200

        # (c) maintenance_mode=true -> media endpoints 503; /v1/admin/config 200
        r_mm = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(),
            json={"maintenance_mode": True},
        )
        assert r_mm.status_code == 200

        for resp in (
            await client.post(
                "/v1/media",
                headers=_internal_headers(idem_key="mm-1"),
                data={"category": "chart_images"},
                files={"file": ("a.png", VALID_PNG, "image/png")},
            ),
            await client.get("/v1/media/med_1", headers=_internal_headers()),
            await client.post("/v1/media/med_1/temp-link", headers=_internal_headers()),
            await client.get(
                f"/v1/internal/download/{token}", headers=_internal_headers()
            ),
            await client.delete(
                "/v1/media/med_1", headers=_internal_headers(idem_key="mm-del")
            ),
        ):
            assert resp.status_code == 503
            assert resp.json()["status"] == "Service Disabled"

        r_cfg_mm = await client.get("/v1/admin/config", headers=_admin_headers())
        assert r_cfg_mm.status_code == 200

        # (d) Re-enable writes; storage write failure & capacity alerts (80% / 90%)
        await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(),
            json={"maintenance_mode": False, "writes_paused": False},
        )
        harness.storage.fail_put = True
        r_io = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="io-write-1"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_io.status_code == 503
        assert r_io.json()["status"] == "Storage Unavailable"
        assert any(
            a.category == "storage_write_failed" for a in harness.alert_sink.alerts
        )
        r_metrics_err = await client.get("/v1/admin/metrics", headers=_admin_headers())
        assert r_metrics_err.json()["data"]["storage_error_count_24h"] == 1

        harness.storage.fail_put = False
        harness.storage.used_pct = 80.0
        r_warn = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="cap-warn-1"),
            data={"category": "chart_images"},
            files={"file": ("w.png", VALID_PNG, "image/png")},
        )
        assert r_warn.status_code == 200
        assert any(
            a.category == "storage_capacity_warning" for a in harness.alert_sink.alerts
        )

        harness.storage.used_pct = 90.0
        r_crit = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="cap-crit-1"),
            data={"category": "chart_images"},
            files={"file": ("c.png", VALID_PNG, "image/png")},
        )
        assert r_crit.status_code == 200
        assert any(
            a.category == "storage_capacity_critical" for a in harness.alert_sink.alerts
        )


async def test_1_1b_9_runtime_category_extensibility_and_invalid_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#9 (AT-MEDIA-012): Add paid_reports, PDF ok vs PNG 400, bad patch 400."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    harness = build_contract_harness()
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_init = await client.get("/v1/admin/config", headers=_admin_headers())
        assert r_init.status_code == 200
        categories = dict(r_init.json()["data"]["categories"])
        categories["paid_reports"] = {
            "enabled": True,
            "ttl_seconds": None,
            "allowed_mime_types": ["application/pdf"],
            "max_size_bytes": None,
        }

        # (a) PATCH adding paid_reports
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(),
            json={"categories": categories},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["status"] == "Success"
        assert "paid_reports" in r_patch.json()["data"]["categories"]

        # (b) Store valid PDF in paid_reports -> 200 (expires_at=null); PNG -> 400
        r_pdf = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="pdf-1"),
            data={"category": "paid_reports"},
            files={"file": ("report.pdf", VALID_PDF, "application/pdf")},
        )
        assert r_pdf.status_code == 200
        assert r_pdf.json()["status"] == "Success"
        assert r_pdf.json()["data"]["category"] == "paid_reports"
        assert r_pdf.json()["data"]["expires_at"] is None

        r_png = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="png-1"),
            data={"category": "paid_reports"},
            files={"file": ("chart.png", VALID_PNG, "image/png")},
        )
        assert r_png.status_code == 400
        assert r_png.json()["status"] == "Invalid File / Limit Exceeded"

        # (c) Invalid patch (temp_link_base_sec=0) -> 400 without mutating config
        r_bad = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(),
            json={"temp_link_base_sec": 0},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["status"] == "Invalid File / Limit Exceeded"

        r_after = await client.get("/v1/admin/config", headers=_admin_headers())
        assert r_after.json()["data"]["temp_link_base_sec"] == 300


async def test_1_1b_10_admin_metrics_auth_and_operator_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#10 (AT-MEDIA-011): Metrics totals, admin auth 401/403, updated_by."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=t0)

    # Seed active records across 2 categories + 1 deleted tombstone
    harness.db.media_records["med_c1"] = _seed_record(
        "med_c1", category="chart_images", size_bytes=100, created_at=t0
    )
    harness.db.media_records["med_c2"] = _seed_record(
        "med_c2", category="chart_images", size_bytes=250, created_at=t0
    )
    harness.db.media_records["med_v1"] = _seed_record(
        "med_v1", category="user_voice_notes", size_bytes=400, created_at=t0
    )
    harness.db.media_records["med_del"] = _seed_record(
        "med_del",
        category="chart_images",
        status=MediaLifecycleStatus.DELETED,
        size_bytes=999,
        created_at=t0,
    )

    # 1 active temp link + 1 expired temp link
    harness.db.temp_access_links["med_c1"] = TempAccessLink(
        media_id="med_c1",
        token="tok_active",
        issued_at=t0,
        expires_at=t0 + timedelta(minutes=5),
        last_extended_at=t0,
    )
    harness.db.temp_access_links["med_c2"] = TempAccessLink(
        media_id="med_c2",
        token="tok_expired",
        issued_at=t0 - timedelta(minutes=10),
        expires_at=t0 - timedelta(minutes=1),
        last_extended_at=t0 - timedelta(minutes=10),
    )

    app = create_app(harness.container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Trigger 1 storage write error so storage_error_count_24h == 1
        harness.storage.fail_put = True
        r_err = await client.post(
            "/v1/media",
            headers=_internal_headers(idem_key="err-metric-1"),
            data={"category": "chart_images"},
            files={"file": ("e.png", VALID_PNG, "image/png")},
        )
        assert r_err.status_code == 503
        harness.storage.fail_put = False

        # (a) GET /v1/admin/metrics
        r_m = await client.get("/v1/admin/metrics", headers=_admin_headers())
        assert r_m.status_code == 200
        body = r_m.json()
        assert body["status"] == "Success"
        data = body["data"]
        assert data["total_active_files"] == 3
        assert data["total_bytes"] == 750
        assert data["by_category"]["chart_images"] == {"count": 2, "bytes": 350}
        assert data["by_category"]["user_voice_notes"] == {"count": 1, "bytes": 400}
        assert data["active_temp_links"] == 1
        assert data["disk_usage"]["total_bytes"] > 0
        assert data["disk_usage"]["used_pct"] == pytest.approx(10.0)
        assert data["last_cleanup_run"] is None
        assert data["storage_error_count_24h"] == 1

        # (b) Admin auth checks on /v1/admin/config and /v1/admin/metrics
        for path in ("/v1/admin/config", "/v1/admin/metrics"):
            r_no_key = await client.get(path, headers=_admin_headers(api_key=None))
            r_internal_key = await client.get(
                path, headers=_admin_headers(api_key="test-internal-key")
            )
            r_no_op = await client.get(path, headers=_admin_headers(operator_id=None))
            assert r_no_key.status_code == 401
            assert r_internal_key.status_code == 401
            assert r_no_op.status_code == 403

        # (c) PATCH /v1/admin/config records updated_by="op_dev"
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(operator_id="op_dev"),
            json={"writes_paused": True},
        )
        assert r_patch.status_code == 200
        entry = await harness.config_store.get_entry("writes_paused")
        assert entry.updated_by == "op_dev"
