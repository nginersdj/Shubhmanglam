"""Contract tests for POST /v1/media store & idempotency (1.1a#7-1.1a#11)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import structlog.testing
from media_storage.adapters.db.fake_uow import (
    DEFAULT_RUNTIME_CONFIG,
    build_contract_harness,
)
from media_storage.adapters.providers.fake_source_fetcher import FakeSourceResponse
from media_storage.domain.errors import SourceDownloadFailedError
from media_storage.main import create_app

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
VALID_OGG = b"OggS\x00\x02" + b"\x00" * 64


def _headers(
    *,
    caller: str = "astrology-kundli",
    idem_key: str | None = "idem-key-1",
    trace_id: str = "trc_test_11a",
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": caller,
        "X-Trace-Id": trace_id,
    }
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


async def test_1_1a_7_store_media_multipart_png_chart_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#7: Multipart PNG upload to chart_images returns 200 Success, No Expiry."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness(now_utc=datetime(2026, 12, 24, 10, 0, tzinfo=UTC))
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/media",
            headers=_headers(
                caller="astrology-kundli",
                idem_key="idem-11a-7",
                trace_id="trc_11a_7",
            ),
            data={"category": "chart_images"},
            files={"file": ("kundli.png", VALID_PNG, "image/png")},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["error"] is None
    assert body["trace_id"] == "trc_11a_7"

    data = body["data"]
    assert data["media_id"].startswith("med_")
    assert data["category"] == "chart_images"
    assert data["file_type"] == "image/png"
    assert data["size_bytes"] == len(VALID_PNG)
    assert data["expires_at"] is None
    assert len(harness.storage.objects) == 1
    assert data["media_id"] in harness.db.media_records


async def test_1_1a_8_store_media_source_url_auth_hygiene_and_30d_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#8: JSON source_url passes auth header, sets 30d TTL, never logs secret."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    now = datetime(2026, 12, 24, 10, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    source_url = "https://93.184.216.34/wa/voice.ogg"
    harness.source_fetcher.register(
        source_url,
        FakeSourceResponse(
            body=VALID_OGG,
            content_type="audio/ogg",
            required_auth_header="Bearer secret-token",
        ),
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    with structlog.testing.capture_logs() as captured_logs:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/media",
                headers=_headers(
                    caller="messaging-gateway",
                    idem_key="idem-11a-8",
                    trace_id="trc_11a_8",
                ),
                json={
                    "category": "user_voice_notes",
                    "source_url": source_url,
                    "source_auth_header": "Bearer secret-token",
                },
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "Success"
    data = body["data"]
    created_at = datetime.fromisoformat(data["created_at"])
    expires_at = datetime.fromisoformat(data["expires_at"])
    assert expires_at - created_at == timedelta(days=30)

    # SourceFetcher received the auth header
    assert len(harness.source_fetcher.calls) == 1
    assert harness.source_fetcher.calls[0][1] == "Bearer secret-token"

    # Secret must not appear in DB records, idempotency records, or logs
    for rec in harness.db.media_records.values():
        assert "secret-token" not in repr(rec)
    for idem in harness.db.idempotency_records.values():
        assert "secret-token" not in json.dumps(idem.response_json)
        assert "secret-token" not in repr(idem)
    for log_entry in captured_logs:
        assert "secret-token" not in repr(log_entry)


async def test_1_1a_9_store_media_rejects_empty_bad_magic_and_oversized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#9: Empty, bad magic bytes, and oversized uploads return 400 cleanly."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    # Configure a category with max_size_bytes=16
    categories = {
        **DEFAULT_RUNTIME_CONFIG["categories"],
        "tiny_images": {
            "enabled": True,
            "ttl_seconds": None,
            "max_size_bytes": 16,
            "allowed_mime_types": [],
        },
    }
    await harness.config_store.set("categories", categories, updated_by="op_test")
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) 0-byte upload
        r_empty = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-9a"),
            data={"category": "chart_images"},
            files={"file": ("empty.png", b"", "image/png")},
        )
        # (b) Non-PNG bytes declared as image/png
        r_magic = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-9b"),
            data={"category": "chart_images"},
            files={"file": ("fake.png", b"NOT_A_REAL_PNG_FILE", "image/png")},
        )
        # (c) 32-byte upload exceeding max_size_bytes=16
        r_size = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-9c"),
            data={"category": "tiny_images"},
            files={
                "file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 24, "image/png")
            },
        )

    for resp in (r_empty, r_magic, r_size):
        assert resp.status_code == 400
        assert resp.json()["status"] == "Invalid File / Limit Exceeded"

    assert len(harness.storage.objects) == 0
    assert len(harness.db.media_records) == 0


async def test_1_1a_10_store_media_source_download_failed_502(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#10: SourceDownloadFailedError (410/timeout) returns 502 with no state."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    harness.source_fetcher.register(
        "https://93.184.216.34/gone.ogg",
        FakeSourceResponse(error=SourceDownloadFailedError("HTTP 410 Gone")),
    )
    harness.source_fetcher.register(
        "https://93.184.216.34/timeout.ogg",
        FakeSourceResponse(error=SourceDownloadFailedError("Timed out after 30s")),
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_gone = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-10a"),
            json={
                "category": "user_voice_notes",
                "source_url": "https://93.184.216.34/gone.ogg",
            },
        )
        r_timeout = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-10b"),
            json={
                "category": "user_voice_notes",
                "source_url": "https://93.184.216.34/timeout.ogg",
            },
        )

    for resp in (r_gone, r_timeout):
        assert resp.status_code == 502
        assert resp.json()["status"] == "Source Download Failed"

    assert len(harness.storage.objects) == 0
    assert len(harness.db.media_records) == 0


async def test_1_1a_11_idempotency_replay_conflict_and_missing_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#11: Same key replays 200 (1 write); mismatch 409; missing key 422."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_contract_harness()
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) First call + identical replay
        r1 = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-11"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        r2 = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-11"),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r2.json() == r1.json()
        assert len(harness.storage.put_calls) == 1

        # (b) Same key with different category -> 409
        r_conflict = await client.post(
            "/v1/media",
            headers=_headers(idem_key="idem-11a-11"),
            data={"category": "user_voice_notes"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["status"] == "Invalid File / Limit Exceeded"

        # (c) Missing X-Idempotency-Key on all 3 mutation endpoints -> 422
        r_no_key_store = await client.post(
            "/v1/media",
            headers=_headers(idem_key=None),
            data={"category": "chart_images"},
            files={"file": ("a.png", VALID_PNG, "image/png")},
        )
        r_no_key_del = await client.delete(
            f"/v1/media/{r1.json()['data']['media_id']}",
            headers=_headers(idem_key=None),
        )
        r_no_key_batch = await client.post(
            "/v1/media/batch-delete",
            headers=_headers(idem_key=None),
            json={"media_ids": [r1.json()["data"]["media_id"]]},
        )

    for resp in (r_no_key_store, r_no_key_del, r_no_key_batch):
        assert resp.status_code == 422
        assert resp.json()["status"] == "Invalid File / Limit Exceeded"
