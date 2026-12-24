"""Contract tests for sliding temp links and internal download (1.1b#4-1.1b#7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.domain.entities import MediaRecord, TempAccessLink
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.main import create_app

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x11" * 40


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "voice-speech",
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": "trc_test_11b"}
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    return hdrs


def _admin_headers() -> dict[str, str]:
    return {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": "op_test",
        "X-Trace-Id": "trc_test_11b",
    }


def _seed_record(
    media_id: str,
    *,
    status: MediaLifecycleStatus = MediaLifecycleStatus.ACTIVE,
    category: str = "chart_images",
    expires_at: datetime | None = None,
    deleted_at: datetime | None = None,
    created_at: datetime | None = None,
) -> MediaRecord:
    now = created_at or datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    return MediaRecord(
        media_id=media_id,
        category=category,
        status=status,
        file_type="image/png",
        size_bytes=len(VALID_PNG),
        sha256="a" * 64,
        storage_backend="fake",
        storage_key=f"{category}/2026/12/25/{media_id}.bin",
        source_mode="direct_upload",
        ttl_seconds=None,
        expires_at=expires_at,
        created_at=now,
        deleted_at=deleted_at,
        updated_at=now,
    )


async def test_1_1b_4_temp_link_issue_and_sliding_extension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#4 (AT-MEDIA-004): T=0 issues 5m link; T=4m reuses token, extends T=7m."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    clock = _MutableClock(t0)
    harness = build_contract_harness()
    harness.container.clock = clock
    rec = _seed_record("med_1", created_at=t0)
    harness.db.media_records["med_1"] = rec
    harness.storage.objects[rec.storage_key] = VALID_PNG
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_a = await client.post(
            "/v1/media/med_1/temp-link",
            headers=_headers(caller="voice-speech"),
        )
        assert r_a.status_code == 200
        body_a = r_a.json()
        assert body_a["status"] == "Success"
        data_a = body_a["data"]
        assert data_a["media_id"] == "med_1"
        base_prefix = (
            f"{harness.container.settings.media_internal_base_url}"
            "/v1/internal/download/"
        )
        assert data_a["download_url"].startswith(base_prefix)
        token_a = data_a["download_url"].removeprefix(base_prefix)
        assert len(token_a) >= 32
        assert datetime.fromisoformat(data_a["expires_at"]) == t0 + timedelta(minutes=5)
        assert data_a["file_type"] == "image/png"
        assert data_a["size_bytes"] == len(VALID_PNG)

        # Advance to T=4:00 -> Service B gets exact same URL/token, extended to T=7:00
        clock.now = t0 + timedelta(minutes=4)
        r_b = await client.post(
            "/v1/media/med_1/temp-link",
            headers=_headers(caller="messaging-gateway"),
        )
        assert r_b.status_code == 200
        body_b = r_b.json()
        assert body_b["status"] == "Success"
        assert body_b["data"]["download_url"] == data_a["download_url"]
        assert datetime.fromisoformat(body_b["data"]["expires_at"]) == t0 + timedelta(
            minutes=7
        )


async def test_1_1b_5_temp_link_no_accidental_shortening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#5 (AT-MEDIA-005): T=0:10 reuses token and preserves T=5:00 expiry."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    clock = _MutableClock(t0)
    harness = build_contract_harness()
    harness.container.clock = clock
    rec = _seed_record("med_1", created_at=t0)
    harness.db.media_records["med_1"] = rec
    harness.storage.objects[rec.storage_key] = VALID_PNG
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_a = await client.post(
            "/v1/media/med_1/temp-link",
            headers=_headers(caller="voice-speech"),
        )
        assert r_a.status_code == 200
        url_a = r_a.json()["data"]["download_url"]

        clock.now = t0 + timedelta(seconds=10)
        r_b = await client.post(
            "/v1/media/med_1/temp-link",
            headers=_headers(caller="messaging-gateway"),
        )
        assert r_b.status_code == 200
        data_b = r_b.json()["data"]
        assert data_b["download_url"] == url_a
        assert datetime.fromisoformat(data_b["expires_at"]) == t0 + timedelta(minutes=5)


async def test_1_1b_6_internal_download_valid_expired_reissued_unknown_and_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#6 (AT-MEDIA-006): Download, expired 404, re-issue, unknown, auth."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    clock = _MutableClock(t0)
    harness = build_contract_harness()
    harness.container.clock = clock
    rec = _seed_record("med_1", created_at=t0)
    harness.db.media_records["med_1"] = rec
    harness.storage.objects[rec.storage_key] = VALID_PNG
    app = create_app(harness.container)

    base_prefix = (
        f"{harness.container.settings.media_internal_base_url}/v1/internal/download/"
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_link = await client.post("/v1/media/med_1/temp-link", headers=_headers())
        assert r_link.status_code == 200
        token_1 = r_link.json()["data"]["download_url"].removeprefix(base_prefix)

        # (a) Valid download at T=1:00
        clock.now = t0 + timedelta(minutes=1)
        r_dl = await client.get(f"/v1/internal/download/{token_1}", headers=_headers())
        assert r_dl.status_code == 200
        assert r_dl.content == VALID_PNG
        assert r_dl.headers["content-type"].startswith("image/png")
        assert int(r_dl.headers["content-length"]) == len(VALID_PNG)
        assert r_dl.headers["cache-control"] == "no-store"
        assert harness.db.temp_access_links["med_1"].access_count == 1

        # (b) Expired download at T=5:01 -> 404 Expired / Deleted
        clock.now = t0 + timedelta(minutes=5, seconds=1)
        r_exp = await client.get(f"/v1/internal/download/{token_1}", headers=_headers())
        assert r_exp.status_code == 404
        assert r_exp.json()["status"] == "Expired / Deleted"

        # (c) Re-issue at T=5:02 mints fresh token valid 5m, download succeeds
        clock.now = t0 + timedelta(minutes=5, seconds=2)
        r_reissue = await client.post("/v1/media/med_1/temp-link", headers=_headers())
        assert r_reissue.status_code == 200
        token_2 = r_reissue.json()["data"]["download_url"].removeprefix(base_prefix)
        assert token_2 != token_1
        assert datetime.fromisoformat(
            r_reissue.json()["data"]["expires_at"]
        ) == clock.now + timedelta(minutes=5)

        r_dl2 = await client.get(f"/v1/internal/download/{token_2}", headers=_headers())
        assert r_dl2.status_code == 200
        assert r_dl2.content == VALID_PNG

        # (d) Unknown token -> 404 Not Found
        r_unknown = await client.get(
            "/v1/internal/download/unknown_token_xyz", headers=_headers()
        )
        assert r_unknown.status_code == 404
        assert r_unknown.json()["status"] == "Not Found"

        # (e) Missing/wrong API key -> 401, missing X-Caller-Service -> 403
        r_no_key = await client.get(
            f"/v1/internal/download/{token_2}", headers=_headers(api_key=None)
        )
        r_bad_key = await client.get(
            f"/v1/internal/download/{token_2}", headers=_headers(api_key="wrong-key")
        )
        r_no_caller = await client.get(
            f"/v1/internal/download/{token_2}", headers=_headers(caller=None)
        )
        assert r_no_key.status_code == 401
        assert r_bad_key.status_code == 401
        assert r_no_caller.status_code == 403


async def test_1_1b_7_temp_link_and_download_error_states_and_io_alert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#7: Missing/deleted/expired/lazy states & read failure alert + counter."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=t0)

    rec_del = _seed_record(
        "med_del",
        status=MediaLifecycleStatus.DELETED,
        deleted_at=t0 - timedelta(minutes=5),
    )
    rec_exp = _seed_record(
        "med_exp",
        status=MediaLifecycleStatus.EXPIRED,
        deleted_at=t0 - timedelta(minutes=5),
    )
    rec_lazy = _seed_record(
        "med_lazy",
        status=MediaLifecycleStatus.ACTIVE,
        expires_at=t0 - timedelta(seconds=1),
    )
    rec_io = _seed_record("med_io", status=MediaLifecycleStatus.ACTIVE)

    for rec in (rec_del, rec_exp, rec_lazy, rec_io):
        harness.db.media_records[rec.media_id] = rec

    # Seed temp links for med_lazy, med_del, and med_io (missing from storage)
    for mid, tok in (
        ("med_lazy", "tok_lazy"),
        ("med_del", "tok_del"),
        ("med_io", "tok_io"),
    ):
        harness.db.temp_access_links[mid] = TempAccessLink(
            media_id=mid,
            token=tok,
            issued_at=t0 - timedelta(minutes=1),
            expires_at=t0 + timedelta(minutes=4),
            last_extended_at=t0 - timedelta(minutes=1),
        )

    app = create_app(harness.container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # temp-link error statuses
        r_missing = await client.post(
            "/v1/media/med_missing/temp-link", headers=_headers()
        )
        assert r_missing.status_code == 404
        assert r_missing.json()["status"] == "Not Found"

        for mid in ("med_del", "med_exp", "med_lazy"):
            r_gone = await client.post(f"/v1/media/{mid}/temp-link", headers=_headers())
            assert r_gone.status_code == 410
            assert r_gone.json()["status"] == "Expired / Deleted"

        # download error statuses
        for tok in ("tok_lazy", "tok_del"):
            r_dl_gone = await client.get(
                f"/v1/internal/download/{tok}", headers=_headers()
            )
            assert r_dl_gone.status_code == 404
            assert r_dl_gone.json()["status"] == "Expired / Deleted"

        # Storage read failure -> 503 Storage Unavailable + alert + 24h counter
        r_io = await client.get("/v1/internal/download/tok_io", headers=_headers())
        assert r_io.status_code == 503
        assert r_io.json()["status"] == "Storage Unavailable"
        assert any(
            a.category == "storage_read_failed" for a in harness.alert_sink.alerts
        )

        r_metrics = await client.get("/v1/admin/metrics", headers=_admin_headers())
        assert r_metrics.status_code == 200
        assert r_metrics.json()["data"]["storage_error_count_24h"] == 1
