"""Unit tests for STT core, limits, quality, dedup, media errors & PII (2.3a#1-9,13)."""

from __future__ import annotations

import io
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
import structlog
from shared.logging import configure_logging
from voice_speech.adapters.db.fake_uow import build_voice_test_harness
from voice_speech.domain.entities import SttCacheEntry
from voice_speech.domain.state_machine import VoiceStatus
from voice_speech.domain.transcript_rules import (
    is_needs_clarification,
    normalize_transcript,
)
from voice_speech.main import create_app
from voice_speech.ports.clients import MediaStorageError
from voice_speech.ports.providers import ProviderSttOutput


def _headers(*, trace_id: str = "trc_23a_unit") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "messaging-gateway",
        "X-Trace-Id": trace_id,
    }


async def test_2_3a_1_stt_happy_path_and_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#1: Valid 8s Hinglish voice note -> 200 Success & persisted state."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=8.0)
    harness.media_client.put("med_019a", b"OggS" + b"\x00" * 512, file_type="audio/ogg")
    harness.stt_provider.enqueue(
        ProviderSttOutput(
            transcript="Meri shaadi kab hogi",
            detected_language="hinglish",
            audio_duration_sec=8.0,
            estimated_cost_usd_micros=1333,
        )
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/stt",
            headers=_headers(trace_id="trc_23a_1"),
            json={
                "audio_media_id": "med_019a",
                "language_hint": "hinglish",
                "turn_id": "trn_01",
                "part_index": 0,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["error"] is None
    assert body["trace_id"] == "trc_23a_1"

    data = body["data"]
    assert data["transcript"] == "Meri shaadi kab hogi"
    assert data["detected_language"] == "hinglish"
    assert data["audio_duration_sec"] == 8.0
    assert data["from_cache"] is False
    assert data["turn_id"] == "trn_01"
    assert data["part_index"] == 0
    assert "audio_bytes" not in data
    assert "temp_url" not in data

    # Provider received noise_filter=True
    assert len(harness.stt_provider.calls) == 1
    assert harness.stt_provider.calls[0].noise_filter is True

    # Cache, daily counter, and usage log persisted
    assert "med_019a" in harness.store.stt_cache
    cached = harness.store.stt_cache["med_019a"]
    assert cached.status == VoiceStatus.SUCCESS
    assert cached.transcript == "Meri shaadi kab hogi"

    today_ist = harness.clock.today_ist()
    counter = harness.store.counters[today_ist]
    assert counter.stt_seconds_used == Decimal("8.0")
    assert counter.stt_requests_count == 1

    assert len(harness.store.usage_logs) == 1
    log = harness.store.usage_logs[0]
    assert log.operation == "stt"
    assert log.status == VoiceStatus.SUCCESS
    assert log.from_cache is False
    assert log.turn_id == "trn_01"
    assert log.part_index == 0


async def test_2_3a_2_supported_languages_validation_and_runtime_extensibility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#2: Unsupported language -> 422; runtime 'marathi' addition -> 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=5.0)
    harness.media_client.put("med_lang1", b"OggS" + b"\x00" * 128)
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) french not in supported_languages -> 422, 0 media/provider calls
        r_reject = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_lang1", "language_hint": "french"},
        )
        assert r_reject.status_code == 422
        assert r_reject.json()["status"] == "Invalid Input / Limit Exceeded"
        assert len(harness.media_client.temp_link_calls) == 0
        assert len(harness.stt_provider.calls) == 0

        # (b) runtime config adds marathi -> succeeds without code changes
        await harness.config_store.set(
            "supported_languages",
            ["hindi", "hinglish", "english", "marathi"],
            updated_by="ops_test",
        )
        harness.stt_provider.enqueue(
            ProviderSttOutput(
                transcript="Majhe lagna kadhi hoil",
                detected_language="marathi",
                audio_duration_sec=5.0,
            )
        )
        r_ok = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_lang1", "language_hint": "marathi"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "Success"
        assert r_ok.json()["data"]["detected_language"] == "marathi"


async def test_2_3a_3_stt_max_file_bytes_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#3: 6 MB + 1 rejected 422 with 0 STT calls; exact 6 MB accepted 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=10.0)
    six_mb = 6 * 1024 * 1024
    harness.media_client.put("med_too_big", b"x" * (six_mb + 1))
    harness.media_client.put("med_exact_6mb", b"x" * six_mb)
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_over = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_too_big"},
        )
        assert r_over.status_code == 422
        assert r_over.json()["status"] == "Invalid Input / Limit Exceeded"
        assert len(harness.stt_provider.calls) == 0

        r_ok = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_exact_6mb"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "Success"
        assert len(harness.stt_provider.calls) == 1


async def test_2_3a_4_stt_duration_and_corrupt_audio_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#4: >180s or None (corrupt) -> 422 with 0 STT calls; exact 180.0s -> 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.media_client.put("med_180_1", b"OggS" + b"\x00" * 64)
    harness.media_client.put("med_corrupt", b"not-valid-audio")
    harness.media_client.put("med_180_0", b"OggS" + b"\x00" * 64)
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) 180.1s -> 422
        harness.audio_processor.duration_sec = 180.1
        r_long = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_180_1"},
        )
        assert r_long.status_code == 422
        assert r_long.json()["status"] == "Invalid Input / Limit Exceeded"
        assert len(harness.stt_provider.calls) == 0

        # (b) None (corrupt/unprobeable) -> 422
        harness.audio_processor.duration_sec = None
        r_corrupt = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_corrupt"},
        )
        assert r_corrupt.status_code == 422
        assert r_corrupt.json()["status"] == "Invalid Input / Limit Exceeded"
        assert len(harness.stt_provider.calls) == 0

        # (c) exact 180.0s -> 200
        harness.audio_processor.duration_sec = 180.0
        r_ok = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_180_0"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "Success"
        assert len(harness.stt_provider.calls) == 1


async def test_2_3a_5_stt_transcript_max_chars_boundary_and_no_cache_on_overflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#5: 3,001-char transcript rejected 422 & not cached; exact 3,000 succeeds."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=30.0)
    harness.media_client.put("med_3001", b"OggS" + b"\x00" * 64)
    harness.media_client.put("med_3000", b"OggS" + b"\x00" * 64)
    # Use varied words so transcript_rules does not flag repetition
    base_phrase = "namaste pandit ji meri kundli dekho "
    text_3001 = (base_phrase * 90)[:3001]
    text_3000 = (base_phrase * 90)[:3000]
    assert len(text_3001) == 3001
    assert len(text_3000) == 3000

    harness.stt_provider.enqueue(
        ProviderSttOutput(transcript=text_3001, detected_language="hinglish")
    )
    harness.stt_provider.enqueue(
        ProviderSttOutput(transcript=text_3000, detected_language="hinglish")
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_over = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_3001"},
        )
        assert r_over.status_code == 422
        assert r_over.json()["status"] == "Invalid Input / Limit Exceeded"
        assert "med_3001" not in harness.store.stt_cache

        r_ok = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_3000"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "Success"
        assert len(r_ok.json()["data"]["transcript"]) == 3000
        assert "med_3000" in harness.store.stt_cache


async def test_2_3a_6_needs_clarification_rules_and_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#6: 0-byte, empty, 1-char, noise -> Needs Clarification; 'ji' -> 200."""
    # Direct domain/transcript_rules checks
    assert normalize_transcript("  hello   world \n ") == "hello world"
    assert is_needs_clarification("") is True
    assert is_needs_clarification("   ") is True
    assert is_needs_clarification("a") is True
    assert is_needs_clarification("haan haan haan haan haan haan") is True
    assert is_needs_clarification("ji") is False

    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=3.0)
    harness.media_client.put("med_empty_bytes", b"")
    harness.media_client.put("med_blank_tx", b"OggS" + b"\x00" * 64)
    harness.media_client.put("med_1char", b"OggS" + b"\x00" * 64)
    harness.media_client.put("med_repeat", b"OggS" + b"\x00" * 64)
    harness.media_client.put("med_ji", b"OggS" + b"\x00" * 64)

    harness.stt_provider.enqueue(
        ProviderSttOutput(transcript="   ", detected_language="hindi")
    )
    harness.stt_provider.enqueue(
        ProviderSttOutput(transcript="a", detected_language="hindi")
    )
    harness.stt_provider.enqueue(
        ProviderSttOutput(
            transcript="haan haan haan haan haan haan",
            detected_language="hinglish",
        )
    )
    harness.stt_provider.enqueue(
        ProviderSttOutput(transcript="ji", detected_language="hindi")
    )

    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) 0-byte audio
        r_zero = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_empty_bytes"},
        )
        assert r_zero.status_code == 200
        assert r_zero.json()["status"] == "Needs Clarification"
        assert r_zero.json()["data"]["transcript"] == ""
        assert len(harness.stt_provider.calls) == 0

        # (b) empty/whitespace transcript, (c) 1-char, (d) repetition
        for mid in ("med_blank_tx", "med_1char", "med_repeat"):
            r = await client.post(
                "/v1/stt",
                headers=_headers(),
                json={"audio_media_id": mid},
            )
            assert r.status_code == 200
            assert r.json()["status"] == "Needs Clarification"
            assert r.json()["data"]["transcript"] == ""

        # Verify noise_filter=True was passed on every provider call
        assert len(harness.stt_provider.calls) == 3
        assert all(c.noise_filter is True for c in harness.stt_provider.calls)

        # (e) valid 2-char transcript "ji"
        r_ji = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_ji"},
        )
        assert r_ji.status_code == 200
        assert r_ji.json()["status"] == "Success"
        assert r_ji.json()["data"]["transcript"] == "ji"


async def test_2_3a_7_stt_dedup_cache_hit_zero_provider_and_zero_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#7: Cached med_019a returns from_cache=true, 0 media/provider/budget cost."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=8.0)
    now = harness.clock.now_utc()
    harness.store.stt_cache["med_019a"] = SttCacheEntry(
        audio_media_id="med_019a",
        status=VoiceStatus.SUCCESS,
        transcript="Meri shaadi kab hogi",
        detected_language="hinglish",
        audio_duration_sec=Decimal("8.00"),
        provider_id="navana_stt",
        expires_at=now + timedelta(days=30),
        created_at=now,
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/stt",
            headers=_headers(trace_id="trc_23a_7"),
            json={
                "audio_media_id": "med_019a",
                "turn_id": "trn_02",
                "part_index": 1,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "Success"
    assert body["data"]["from_cache"] is True
    assert body["data"]["transcript"] == "Meri shaadi kab hogi"
    assert body["data"]["turn_id"] == "trn_02"
    assert body["data"]["part_index"] == 1

    assert len(harness.media_client.temp_link_calls) == 0
    assert len(harness.media_client.download_calls) == 0
    assert len(harness.stt_provider.calls) == 0
    today_counter = harness.store.counters.get(harness.clock.today_ist())
    assert today_counter is None or today_counter.stt_seconds_used == Decimal("0")

    assert len(harness.store.usage_logs) == 1
    log = harness.store.usage_logs[0]
    assert log.from_cache is True
    assert log.estimated_cost_usd_micros == 0
    assert log.turn_id == "trn_02"
    assert log.part_index == 1


async def test_2_3a_8_expired_cache_row_treated_as_miss_and_refreshed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#8: Expired stt_transcript_cache row -> miss & 30-day refresh."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=6.0)
    now = harness.clock.now_utc()
    harness.store.stt_cache["med_exp1"] = SttCacheEntry(
        audio_media_id="med_exp1",
        status=VoiceStatus.SUCCESS,
        transcript="Old expired transcript",
        detected_language="hindi",
        audio_duration_sec=Decimal("6.00"),
        provider_id="navana_stt",
        expires_at=now - timedelta(seconds=1),
        created_at=now - timedelta(days=31),
    )
    harness.media_client.put("med_exp1", b"OggS" + b"\x00" * 128)
    harness.stt_provider.enqueue(
        ProviderSttOutput(
            transcript="Fresh transcript after expiry",
            detected_language="hinglish",
            audio_duration_sec=6.0,
        )
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/stt",
            headers=_headers(),
            json={"audio_media_id": "med_exp1"},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["from_cache"] is False
    assert data["transcript"] == "Fresh transcript after expiry"
    assert len(harness.stt_provider.calls) == 1

    refreshed = harness.store.stt_cache["med_exp1"]
    assert refreshed.transcript == "Fresh transcript after expiry"
    assert refreshed.expires_at >= now + timedelta(days=29, hours=23)


async def test_2_3a_9_media_storage_error_mapping_and_ops_alerts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#9: Map media-storage errors to 422/503 and emit ops alerts."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.media_client.fail_media("med_nf", MediaStorageError("Not Found"))
    harness.media_client.fail_media("med_exp", MediaStorageError("Expired / Deleted"))
    harness.media_client.fail_media("med_dis", MediaStorageError("Service Disabled"))
    harness.media_client.fail_media(
        "med_unavail", MediaStorageError("Storage Unavailable")
    )
    harness.media_client.fail_media("med_net", httpx.ConnectError("connection refused"))
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for mid in ("med_nf", "med_exp"):
            r = await client.post(
                "/v1/stt", headers=_headers(), json={"audio_media_id": mid}
            )
            assert r.status_code == 422
            assert r.json()["status"] == "Invalid Input / Limit Exceeded"

        assert len(harness.alert_sink.alerts) == 0

        r_dis = await client.post(
            "/v1/stt", headers=_headers(), json={"audio_media_id": "med_dis"}
        )
        assert r_dis.status_code == 503
        assert r_dis.json()["status"] == "Service Disabled"
        assert any(
            a.category == "media_storage_unavailable" for a in harness.alert_sink.alerts
        )

        alerts_before = len(harness.alert_sink.alerts)
        for mid in ("med_unavail", "med_net"):
            r = await client.post(
                "/v1/stt", headers=_headers(), json={"audio_media_id": mid}
            )
            assert r.status_code == 503
            assert r.json()["status"] == "Provider Failed / Retry Exhausted"

        new_alerts = harness.alert_sink.alerts[alerts_before:]
        assert (
            sum(1 for a in new_alerts if a.category == "media_storage_unavailable") >= 2
        )

    assert len(harness.stt_provider.calls) == 0


async def test_2_3a_13_pii_and_temp_link_token_redacted_from_logs_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#13: Sensitive transcript & temp-link token redacted from logs/usage."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    log_buffer = io.StringIO()
    configure_logging("voice-speech", stream=log_buffer)

    harness = build_voice_test_harness(duration_sec=7.0)
    secret_token = "tok_secret_xyz"
    sensitive_transcript = "Ramesh Sharma DOB 15-08-1995"
    harness.media_client.put(
        "med_pii_1",
        b"OggS" + b"\x00" * 128,
        temp_url=f"http://media-storage:8007/v1/media/download/{secret_token}",
    )
    harness.stt_provider.enqueue(
        ProviderSttOutput(
            transcript=sensitive_transcript,
            detected_language="hinglish",
            audio_duration_sec=7.0,
        )
    )
    app = create_app(harness.container)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/stt",
                headers=_headers(trace_id="trc_pii_13"),
                json={
                    "audio_media_id": "med_pii_1",
                    "turn_id": "trn_pii_13",
                    "part_index": 2,
                },
            )
        assert resp.status_code == 200
        assert resp.json()["data"]["transcript"] == sensitive_transcript

        raw_logs = log_buffer.getvalue()
        assert sensitive_transcript not in raw_logs
        assert "Ramesh Sharma" not in raw_logs
        assert secret_token not in raw_logs
        assert "trc_pii_13" in raw_logs
        assert "trn_pii_13" in raw_logs

        assert len(harness.store.usage_logs) == 1
        usage = harness.store.usage_logs[0]
        assert usage.log_id.startswith("vlg_")
        assert usage.operation == "stt"
        assert usage.status == VoiceStatus.SUCCESS
        assert usage.from_cache is False
        assert usage.trace_id == "trc_pii_13"
        assert usage.turn_id == "trn_pii_13"
        assert usage.part_index == 2
        assert usage.latency_ms >= 0
        usage_repr = repr(usage)
        assert sensitive_transcript not in usage_repr
        assert secret_token not in usage_repr
    finally:
        structlog.reset_defaults()
