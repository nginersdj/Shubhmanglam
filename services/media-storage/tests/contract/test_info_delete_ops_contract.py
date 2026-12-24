"""Contract tests for info, delete, batch-delete, ops & health (1.1a#12-1.1a#16)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.domain.entities import MediaRecord, TempAccessLink
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.main import create_app

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "conversation-brain",
    idem_key: str | None = None,
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": "trc_test_11a"}
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


def _seed_record(
    media_id: str,
    *,
    status: MediaLifecycleStatus = MediaLifecycleStatus.ACTIVE,
    category: str = "chart_images",
    expires_at: datetime | None = None,
    deleted_at: datetime | None = None,
) -> MediaRecord:
    now = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    return MediaRecord(
        media_id=media_id,
        category=category,
        status=status,
        file_type="image/png",
        size_bytes=len(VALID_PNG),
        sha256="0" * 64,
        storage_backend="fake",
        storage_key=f"{category}/2026/12/24/{media_id}.bin",
        source_mode="direct_upload",
        ttl_seconds=None,
        expires_at=expires_at,
        created_at=now,
        deleted_at=deleted_at,
        updated_at=now,
    )


async def test_1_1a_12_get_media_info_active_missing_deleted_and_lazy_expired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#12: GET /v1/media/{id} returns Active (no temp link), 404, or 410."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    harness.db.media_records["med_1"] = _seed_record("med_1")
    harness.db.media_records["med_2"] = _seed_record(
        "med_2", status=MediaLifecycleStatus.DELETED, deleted_at=now
    )
    harness.db.media_records["med_3"] = _seed_record(
        "med_3",
        status=MediaLifecycleStatus.ACTIVE,
        expires_at=now - timedelta(seconds=10),
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_active = await client.get("/v1/media/med_1", headers=_headers())
        r_missing = await client.get("/v1/media/med_missing", headers=_headers())
        r_deleted = await client.get("/v1/media/med_2", headers=_headers())
        r_lazy_exp = await client.get("/v1/media/med_3", headers=_headers())

    assert r_active.status_code == 200
    body = r_active.json()
    assert body["status"] == "Success"
    assert body["data"]["media_id"] == "med_1"
    assert body["data"]["availability"] == "Active"
    assert body["data"]["category"] == "chart_images"
    assert body["data"]["file_type"] == "image/png"
    assert body["data"]["size_bytes"] == len(VALID_PNG)
    assert len(harness.db.temp_access_links) == 0

    assert r_missing.status_code == 404
    assert r_missing.json()["status"] == "Not Found"

    assert r_deleted.status_code == 410
    assert r_deleted.json()["status"] == "Expired / Deleted"

    assert r_lazy_exp.status_code == 410
    assert r_lazy_exp.json()["status"] == "Expired / Deleted"


async def test_1_1a_13_delete_media_invalidates_link_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#13: Single DELETE removes object/link, keeps terminal state, 404 unknown."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    past = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)

    rec1 = _seed_record("med_1")
    rec_exp = _seed_record(
        "med_exp", status=MediaLifecycleStatus.EXPIRED, deleted_at=past
    )
    harness.db.media_records["med_1"] = rec1
    harness.db.media_records["med_exp"] = rec_exp
    harness.storage.objects[rec1.storage_key] = VALID_PNG
    harness.db.temp_access_links["med_1"] = TempAccessLink(
        media_id="med_1",
        token="tok_active_1",
        issued_at=now,
        expires_at=now + timedelta(minutes=5),
        last_extended_at=now,
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_del = await client.delete(
            "/v1/media/med_1", headers=_headers(idem_key="del-1")
        )
        assert r_del.status_code == 200
        assert r_del.json()["status"] == "Success"
        assert r_del.json()["data"] == {
            "media_id": "med_1",
            "deleted": True,
            "link_invalidated": True,
        }
        assert rec1.storage_key not in harness.storage.objects
        assert "med_1" not in harness.db.temp_access_links
        first_deleted_at = harness.db.media_records["med_1"].deleted_at
        assert first_deleted_at is not None

        r_info_after = await client.get("/v1/media/med_1", headers=_headers())
        assert r_info_after.status_code == 410
        assert r_info_after.json()["status"] == "Expired / Deleted"

        # Repeat delete with new key returns 200 Success without mutating deleted_at
        r_repeat = await client.delete(
            "/v1/media/med_1", headers=_headers(idem_key="del-2")
        )
        assert r_repeat.status_code == 200
        assert r_repeat.json()["status"] == "Success"
        assert harness.db.media_records["med_1"].deleted_at == first_deleted_at

        # Delete of already-expired record preserves EXPIRED & deleted_at
        r_exp = await client.delete(
            "/v1/media/med_exp", headers=_headers(idem_key="del-3")
        )
        assert r_exp.status_code == 200
        assert r_exp.json()["status"] == "Success"
        exp_record = harness.db.media_records["med_exp"]
        assert exp_record.status == MediaLifecycleStatus.EXPIRED
        assert exp_record.deleted_at == past

        # Unknown ID -> 404 Not Found
        r_missing = await client.delete(
            "/v1/media/med_missing", headers=_headers(idem_key="del-4")
        )
        assert r_missing.status_code == 404
        assert r_missing.json()["status"] == "Not Found"


async def test_1_1a_14_batch_delete_dedup_partial_failure_retry_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#14: Batch delete dedups, commits per item, retries error, checks bounds."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    rec1 = _seed_record("med_1")
    rec2 = _seed_record("med_2")
    harness.db.media_records["med_1"] = rec1
    harness.db.media_records["med_2"] = rec2
    harness.storage.objects[rec1.storage_key] = VALID_PNG
    harness.storage.objects[rec2.storage_key] = VALID_PNG
    harness.storage.fail_delete_once_keys.add(rec2.storage_key)

    app = create_app(harness.container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Attempt 1: med_1 succeeds, med_2 fails transiently, med_missing not found
        r1 = await client.post(
            "/v1/media/batch-delete",
            headers=_headers(idem_key="batch-1"),
            json={"media_ids": ["med_1", "med_1", "med_2", "med_missing"]},
        )
        assert r1.status_code == 200
        assert r1.json()["status"] == "Success"
        assert r1.json()["data"]["results"] == [
            {"media_id": "med_1", "status": "Success"},
            {"media_id": "med_2", "status": "Storage Unavailable"},
            {"media_id": "med_missing", "status": "Not Found"},
        ]
        assert harness.db.media_records["med_1"].status == MediaLifecycleStatus.DELETED
        assert harness.db.media_records["med_2"].status == MediaLifecycleStatus.ACTIVE
        # Must NOT cache idempotency when any item returned Storage Unavailable
        assert "batch-1" not in harness.db.idempotency_records

        # Attempt 2 with same key: med_2 now succeeds & result is cached
        r2 = await client.post(
            "/v1/media/batch-delete",
            headers=_headers(idem_key="batch-1"),
            json={"media_ids": ["med_1", "med_1", "med_2", "med_missing"]},
        )
        assert r2.status_code == 200
        assert r2.json()["data"]["results"] == [
            {"media_id": "med_1", "status": "Success"},
            {"media_id": "med_2", "status": "Success"},
            {"media_id": "med_missing", "status": "Not Found"},
        ]
        rec2_after_retry = harness.db.media_records["med_2"]
        assert rec2_after_retry.status == MediaLifecycleStatus.DELETED
        assert "batch-1" in harness.db.idempotency_records

        # Empty list and 101 IDs -> 422 Invalid File / Limit Exceeded
        r_empty = await client.post(
            "/v1/media/batch-delete",
            headers=_headers(idem_key="batch-empty"),
            json={"media_ids": []},
        )
        r_over = await client.post(
            "/v1/media/batch-delete",
            headers=_headers(idem_key="batch-over"),
            json={"media_ids": [f"med_{i}" for i in range(101)]},
        )
        assert r_empty.status_code == 422
        assert r_empty.json()["status"] == "Invalid File / Limit Exceeded"
        assert r_over.status_code == 422
        assert r_over.json()["status"] == "Invalid File / Limit Exceeded"


async def test_1_1a_15_maintenance_writes_paused_storage_errors_and_compensation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#15: Maintenance, writes_paused, storage I/O alerts, commit compensation."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    rec1 = _seed_record("med_1")
    harness.db.media_records["med_1"] = rec1
    harness.storage.objects[rec1.storage_key] = VALID_PNG
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) maintenance_mode=True blocks store, info, and delete
        await harness.config_store.set("maintenance_mode", True, updated_by="op_1")
        r_m_store = await client.post(
            "/v1/media",
            headers=_headers(idem_key="maint-store"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        r_m_info = await client.get("/v1/media/med_1", headers=_headers())
        r_m_del = await client.delete(
            "/v1/media/med_1", headers=_headers(idem_key="maint-del")
        )
        for resp in (r_m_store, r_m_info, r_m_del):
            assert resp.status_code == 503
            assert resp.json()["status"] == "Service Disabled"

        # (b) writes_paused=True blocks store, allows info & delete
        await harness.config_store.set("maintenance_mode", False, updated_by="op_1")
        await harness.config_store.set("writes_paused", True, updated_by="op_1")
        r_wp_store = await client.post(
            "/v1/media",
            headers=_headers(idem_key="wp-store"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_wp_store.status_code == 503
        assert r_wp_store.json()["status"] == "Service Disabled"

        r_wp_info = await client.get("/v1/media/med_1", headers=_headers())
        assert r_wp_info.status_code == 200
        assert r_wp_info.json()["status"] == "Success"

        r_wp_del = await client.delete(
            "/v1/media/med_1", headers=_headers(idem_key="wp-del")
        )
        assert r_wp_del.status_code == 200
        assert r_wp_del.json()["status"] == "Success"

        # (c) Storage write & delete I/O failures -> 503 Storage Unavailable + alerts
        await harness.config_store.set("writes_paused", False, updated_by="op_1")
        harness.storage.fail_put = True
        r_put_err = await client.post(
            "/v1/media",
            headers=_headers(idem_key="io-put"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_put_err.status_code == 503
        assert r_put_err.json()["status"] == "Storage Unavailable"
        assert any(
            a.category == "storage_write_failed" for a in harness.alert_sink.alerts
        )
        harness.storage.fail_put = False

        rec2 = _seed_record("med_2")
        harness.db.media_records["med_2"] = rec2
        harness.storage.objects[rec2.storage_key] = VALID_PNG
        harness.storage.fail_delete_keys.add(rec2.storage_key)
        r_del_err = await client.delete(
            "/v1/media/med_2", headers=_headers(idem_key="io-del")
        )
        assert r_del_err.status_code == 503
        assert r_del_err.json()["status"] == "Storage Unavailable"
        assert any(
            a.category == "storage_delete_failed" for a in harness.alert_sink.alerts
        )
        harness.storage.fail_delete_keys.clear()

        # (d) DB commit fails after put_stream -> compensation deletes orphan object
        harness.storage.objects.clear()
        harness.storage.delete_calls.clear()
        harness.db.fail_next_commit = True
        r_comp = await client.post(
            "/v1/media",
            headers=_headers(idem_key="comp-1"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_comp.status_code >= 500
        assert len(harness.storage.objects) == 0
        assert len(harness.storage.delete_calls) == 1


async def test_1_1a_16_auth_enforcement_and_health_endpoints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#16: Missing/wrong key -> 401, missing caller -> 403, /healthz & /readyz."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    harness.db.media_records["med_1"] = _seed_record("med_1")
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_no_key = await client.get("/v1/media/med_1", headers=_headers(api_key=None))
        r_bad_key = await client.get(
            "/v1/media/med_1", headers=_headers(api_key="wrong-key")
        )
        r_no_caller = await client.get("/v1/media/med_1", headers=_headers(caller=None))

        assert r_no_key.status_code == 401
        assert r_no_key.json()["status"] == "Unauthorized"
        assert r_bad_key.status_code == 401
        assert r_bad_key.json()["status"] == "Unauthorized"
        assert r_no_caller.status_code == 403
        assert r_no_caller.json()["status"] == "Forbidden"

        # /healthz unauthenticated
        r_health = await client.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json() == {"status": "ok"}

        # /readyz healthy
        r_ready_ok = await client.get("/readyz")
        assert r_ready_ok.status_code == 200

        # /readyz DB unhealthy -> 503
        harness.db_healthy = False
        r_ready_db = await client.get("/readyz")
        assert r_ready_db.status_code == 503
        harness.db_healthy = True

        # /readyz storage unhealthy -> 503
        harness.storage.healthy = False
        r_ready_storage = await client.get("/readyz")
        assert r_ready_storage.status_code == 503
