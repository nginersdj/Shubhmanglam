"""Contract tests for 1.2-fix1 request logging & idempotency (1.2-fix1#2, #3)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.adapters.providers.fake_source_fetcher import FakeSourceResponse
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.main import create_app
from shared.logging import configure_logging

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
VALID_OGG = b"OggS\x00\x02" + b"\x00" * 64

INTERNAL_SECRET = "super-secret-internal-key-fix1"
SOURCE_AUTH_SECRET = "Bearer super-secret-source-auth-fix1"


def _drain_json_logs(buf: io.StringIO) -> tuple[str, list[dict[str, Any]]]:
    raw = buf.getvalue()
    buf.seek(0)
    buf.truncate(0)
    records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    return raw, records


def _assert_route_logged(
    *,
    route_label: str,
    raw: str,
    records: list[dict[str, Any]],
    expected_trace_id: str,
    expected_turn_id: str,
    expected_caller: str,
) -> None:
    assert INTERNAL_SECRET not in raw, (
        f"{route_label}: X-Internal-Api-Key leaked into logs"
    )
    assert SOURCE_AUTH_SECRET not in raw, (
        f"{route_label}: source_auth_header leaked into logs"
    )
    assert "super-secret-source-auth-fix1" not in raw, (
        f"{route_label}: source_auth_header token leaked into logs"
    )

    matching = [
        rec
        for rec in records
        if rec.get("service") == "media-storage"
        and rec.get("trace_id") == expected_trace_id
        and rec.get("turn_id") == expected_turn_id
        and rec.get("caller_service") == expected_caller
        and rec.get("status") is not None
        and isinstance(rec.get("latency_ms"), (int, float))
        and not isinstance(rec.get("latency_ms"), bool)
        and rec["latency_ms"] >= 0
    ]
    assert matching, (
        f"{route_label}: expected structured log with service='media-storage', "
        f"trace_id={expected_trace_id!r}, turn_id={expected_turn_id!r}, "
        f"caller_service={expected_caller!r}, status, and latency_ms >= 0; "
        f"got records={records!r}"
    )


async def test_1_2_fix1_2_all_media_routes_emit_structured_request_logs_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.2-fix1#2: Every /v1/media* & download route logs full context & latency_ms."""
    monkeypatch.setenv("INTERNAL_API_KEY", INTERNAL_SECRET)
    buf = io.StringIO()
    configure_logging("media-storage", stream=buf)

    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    source_url = "https://93.184.216.34/wa/voice-fix1.ogg"
    harness.source_fetcher.register(
        source_url,
        FakeSourceResponse(
            body=VALID_OGG,
            content_type="audio/ogg",
            required_auth_header=SOURCE_AUTH_SECRET,
        ),
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. POST /v1/media (multipart)
        _drain_json_logs(buf)
        r_mp = await client.post(
            "/v1/media",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "astrology-kundli",
                "X-Trace-Id": "trc_fix1_mp",
                "X-Turn-Id": "trn_fix1_mp",
                "X-Idempotency-Key": "idem-fix1-mp",
            },
            data={"category": "chart_images"},
            files={"file": ("chart.png", VALID_PNG, "image/png")},
        )
        assert r_mp.status_code == 200
        media_id_1 = r_mp.json()["data"]["media_id"]
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="POST /v1/media (multipart)",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_mp",
            expected_turn_id="trn_fix1_mp",
            expected_caller="astrology-kundli",
        )

        # 2. POST /v1/media (JSON with source_auth_header)
        r_json = await client.post(
            "/v1/media",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "messaging-gateway",
                "X-Trace-Id": "trc_fix1_json",
                "X-Turn-Id": "trn_fix1_json",
                "X-Idempotency-Key": "idem-fix1-json",
            },
            json={
                "category": "user_voice_notes",
                "source_url": source_url,
                "source_auth_header": SOURCE_AUTH_SECRET,
            },
        )
        assert r_json.status_code == 200
        media_id_2 = r_json.json()["data"]["media_id"]
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="POST /v1/media (json)",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_json",
            expected_turn_id="trn_fix1_json",
            expected_caller="messaging-gateway",
        )

        # 3. GET /v1/media/{id}
        r_info = await client.get(
            f"/v1/media/{media_id_1}",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_fix1_info",
                "X-Turn-Id": "trn_fix1_info",
            },
        )
        assert r_info.status_code == 200
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="GET /v1/media/{id}",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_info",
            expected_turn_id="trn_fix1_info",
            expected_caller="conversation-brain",
        )

        # 4. POST /v1/media/{id}/temp-link
        r_link = await client.post(
            f"/v1/media/{media_id_1}/temp-link",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "voice-speech",
                "X-Trace-Id": "trc_fix1_link",
                "X-Turn-Id": "trn_fix1_link",
            },
        )
        assert r_link.status_code == 200
        download_url = r_link.json()["data"]["download_url"]
        token = download_url.rsplit("/", 1)[-1]
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="POST /v1/media/{id}/temp-link",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_link",
            expected_turn_id="trn_fix1_link",
            expected_caller="voice-speech",
        )

        # 5. GET /v1/internal/download/{token}
        r_dl = await client.get(
            f"/v1/internal/download/{token}",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "voice-speech",
                "X-Trace-Id": "trc_fix1_dl",
                "X-Turn-Id": "trn_fix1_dl",
            },
        )
        assert r_dl.status_code == 200
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="GET /v1/internal/download/{token}",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_dl",
            expected_turn_id="trn_fix1_dl",
            expected_caller="voice-speech",
        )

        # 6. DELETE /v1/media/{id}
        r_del = await client.delete(
            f"/v1/media/{media_id_1}",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_fix1_del",
                "X-Turn-Id": "trn_fix1_del",
                "X-Idempotency-Key": "idem-fix1-del",
            },
        )
        assert r_del.status_code == 200
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="DELETE /v1/media/{id}",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_del",
            expected_turn_id="trn_fix1_del",
            expected_caller="conversation-brain",
        )

        # 7. POST /v1/media/batch-delete
        r_bdel = await client.post(
            "/v1/media/batch-delete",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_fix1_bdel",
                "X-Turn-Id": "trn_fix1_bdel",
                "X-Idempotency-Key": "idem-fix1-bdel",
            },
            json={"media_ids": [media_id_2]},
        )
        assert r_bdel.status_code == 200
        raw, recs = _drain_json_logs(buf)
        _assert_route_logged(
            route_label="POST /v1/media/batch-delete",
            raw=raw,
            records=recs,
            expected_trace_id="trc_fix1_bdel",
            expected_turn_id="trn_fix1_bdel",
            expected_caller="conversation-brain",
        )


@pytest.mark.parametrize("bad_idem_key", ["   ", "\t\n"])
async def test_1_2_fix1_3_whitespace_idempotency_key_rejected_with_422(
    monkeypatch: pytest.MonkeyPatch,
    bad_idem_key: str,
) -> None:
    """1.2-fix1#3: Whitespace-only X-Idempotency-Key returns 422 with zero mutations."""
    monkeypatch.setenv("INTERNAL_API_KEY", INTERNAL_SECRET)
    harness = build_contract_harness(now_utc=datetime(2026, 12, 25, 10, 0, tzinfo=UTC))
    source_url = "https://93.184.216.34/wa/voice-ws.ogg"
    harness.source_fetcher.register(
        source_url,
        FakeSourceResponse(body=VALID_OGG, content_type="audio/ogg"),
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Seed one valid active record so DELETE & batch-delete target a real item
        seed_resp = await client.post(
            "/v1/media",
            headers={
                "X-Internal-Api-Key": INTERNAL_SECRET,
                "X-Caller-Service": "astrology-kundli",
                "X-Trace-Id": "trc_fix1_seed",
                "X-Idempotency-Key": "idem-fix1-seed",
            },
            data={"category": "chart_images"},
            files={"file": ("seed.png", VALID_PNG, "image/png")},
        )
        assert seed_resp.status_code == 200
        existing_id = seed_resp.json()["data"]["media_id"]

        initial_storage_keys = set(harness.storage.objects.keys())
        initial_media_ids = set(harness.db.media_records.keys())
        initial_idem_keys = set(harness.db.idempotency_records.keys())

        bad_headers = {
            "X-Internal-Api-Key": INTERNAL_SECRET,
            "X-Caller-Service": "astrology-kundli",
            "X-Trace-Id": "trc_fix1_ws",
            "X-Idempotency-Key": bad_idem_key,
        }

        # 1. POST /v1/media (multipart)
        r_mp = await client.post(
            "/v1/media",
            headers=bad_headers,
            data={"category": "chart_images"},
            files={"file": ("new.png", VALID_PNG, "image/png")},
        )
        # 2. POST /v1/media (JSON)
        r_json = await client.post(
            "/v1/media",
            headers=bad_headers,
            json={"category": "user_voice_notes", "source_url": source_url},
        )
        # 3. DELETE /v1/media/{id}
        r_del = await client.delete(
            f"/v1/media/{existing_id}",
            headers=bad_headers,
        )
        # 4. POST /v1/media/batch-delete
        r_bdel = await client.post(
            "/v1/media/batch-delete",
            headers=bad_headers,
            json={"media_ids": [existing_id]},
        )

    for label, resp in (
        ("POST /v1/media (multipart)", r_mp),
        ("POST /v1/media (json)", r_json),
        ("DELETE /v1/media/{id}", r_del),
        ("POST /v1/media/batch-delete", r_bdel),
    ):
        assert resp.status_code == 422, (
            f"{label}: expected 422, got {resp.status_code} ({resp.text})"
        )
        body = resp.json()
        assert body["status"] == "Invalid File / Limit Exceeded", (
            f"{label}: unexpected envelope status {body!r}"
        )
        assert body["data"] is None
        assert body["error"] is not None

    # Zero files stored, zero DB/idempotency rows written or mutated
    assert set(harness.storage.objects.keys()) == initial_storage_keys
    assert set(harness.db.media_records.keys()) == initial_media_ids
    assert set(harness.db.idempotency_records.keys()) == initial_idem_keys
    assert harness.db.media_records[existing_id].status == MediaLifecycleStatus.ACTIVE
