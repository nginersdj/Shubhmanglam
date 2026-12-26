"""Unit tests for TTS core, meaning_guard, limits, personas, media & LLM."""

from __future__ import annotations

import io
import json
from decimal import Decimal

import httpx
import pytest
import structlog
from shared.logging import configure_logging
from voice_speech.adapters.clients.llm_client import HttpLlmClient
from voice_speech.adapters.db.fake_uow import build_voice_test_harness
from voice_speech.domain.entities import (
    DEFAULT_PANDIT_JI_PERSONA,
    PersonaProfile,
)
from voice_speech.domain.state_machine import VoiceStatus
from voice_speech.main import create_app
from voice_speech.ports.clients import (
    LlmRewriteResult,
    MediaStorageError,
    MediaUploadResult,
)


def _headers(*, trace_id: str = "trc_23b_unit") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }


async def test_2_3b_1_tts_happy_path_include_final_script_and_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#1: Valid script -> 200 Success, med_*, media upload args & usage log."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.llm_client.enqueue(
        LlmRewriteResult(status="Success", text="Namaste Ramesh ji.")
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_1"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hinglish",
                "priority": "paid",
                "include_final_script": True,
                "turn_id": "trn_02",
                "part_index": 1,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["trace_id"] == "trc_23b_1"
    data = body["data"]
    assert data["audio_media_id"].startswith("med_")
    assert data["audio_duration_sec"] > 0
    assert data["final_spoken_script"]
    assert data["turn_id"] == "trn_02"
    assert data["part_index"] == 1
    assert "audio_bytes" not in data

    assert len(harness.media_client.upload_calls) == 1
    upload = harness.media_client.upload_calls[0]
    assert upload.category == "generated_voice_replies"
    assert upload.file_type == "audio/ogg; codecs=opus"
    assert upload.idempotency_key.startswith("tts-upload:")

    assert len(harness.store.usage_logs) == 1
    log = harness.store.usage_logs[0]
    assert log.operation == "tts"
    assert log.chars_billed == len(data["final_spoken_script"])
    assert log.priority == "paid"
    assert log.status == VoiceStatus.SUCCESS


async def test_2_3b_2_tts_omits_final_script_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#2: include_final_script defaults to false -> None/omitted."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.llm_client.enqueue(
        LlmRewriteResult(status="Success", text="Namaste Ramesh ji.")
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_2"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hinglish",
                "priority": "paid",
            },
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["audio_media_id"].startswith("med_")
    assert data.get("final_spoken_script") is None


async def test_2_3b_4_rewrite_before_verbalization_and_meaning_guard_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#4: script_rewrite sees digits; meaning_guard retries dropped 'nahi'."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    source = (
        "Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
        "kya aap samjhe Ramesh ji?"
    )
    # Attempt 1 drops "nahi"
    harness.llm_client.enqueue(
        LlmRewriteResult(
            status="Success",
            text=(
                "Aapki shaadi 2027 mein hogi, lagbhag 2028 mein ho sakti hai, "
                "kya aap samjhe Ramesh ji?"
            ),
        )
    )
    # Attempt 2 preserves everything
    harness.llm_client.enqueue(
        LlmRewriteResult(
            status="Success",
            text=(
                "Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
                "kya aap samjhe Ramesh ji?"
            ),
        )
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_4"),
            json={
                "text": source,
                "language": "hinglish",
                "protected_terms": ["Ramesh"],
            },
        )

    assert resp.status_code == 200
    assert resp.json()["status"] == "Success"
    assert len(harness.llm_client.calls) == 2
    # Must see exact digits BEFORE verbalization
    assert "2027" in harness.llm_client.calls[0].source_text
    assert "2028" in harness.llm_client.calls[0].source_text


async def test_2_3b_6_chunking_concurrency_and_sentence_split_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#6: >1,200 chars chunked concurrently (<=3); sentence-split on 2nd fail."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.llm_client.delay_sec = 0.02

    p1 = ("Pehla bhag aapke career ke baare mein hai. " * 22).strip()
    p2 = ("Doosra bhag aapke parivar aur vivah ke baare mein hai. " * 18).strip()
    p3 = ("Teesra bhag aapke swasthya aur dhan ke baare mein hai. " * 18).strip()
    full_text = f"{p1}\n\n{p2}\n\n{p3}"
    assert len(full_text) > 2400

    app = create_app(harness.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_chunk = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_6_chunk"),
            json={"text": full_text, "language": "hinglish"},
        )

    assert r_chunk.status_code == 200
    assert r_chunk.json()["status"] == "Success"
    assert len(harness.llm_client.calls) >= 3
    assert all(len(c.source_text) <= 1200 for c in harness.llm_client.calls)
    assert harness.llm_client.max_in_flight <= 3

    # Sentence-split fallback after 2nd paragraph meaning_guard failure
    harness2 = build_voice_test_harness()
    s_text = (
        "Aapki shaadi 2027 mein nahi hogi. "
        "Kya aap 2028 mein parivartan dekhna chahte hain?"
    )
    # 1st attempt fails (drops negation)
    harness2.llm_client.enqueue(
        LlmRewriteResult(status="Success", text="bad rewrite 1")
    )
    # 2nd attempt fails (drops negation) -> triggers sentence split
    harness2.llm_client.enqueue(
        LlmRewriteResult(status="Success", text="bad rewrite 2")
    )
    # Sentence 1 & sentence 2 succeed
    harness2.llm_client.enqueue(
        LlmRewriteResult(status="Success", text="Aapki shaadi 2027 mein nahi hogi.")
    )
    harness2.llm_client.enqueue(
        LlmRewriteResult(
            status="Success",
            text="Kya aap 2028 mein parivartan dekhna chahte hain?",
        )
    )
    app2 = create_app(harness2.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url="http://test"
    ) as client:
        r_sent = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_6_sent"),
            json={"text": s_text, "language": "hinglish"},
        )

    assert r_sent.status_code == 200
    assert r_sent.json()["status"] == "Success"
    assert len(harness2.llm_client.calls) == 4


@pytest.mark.parametrize(
    "llm_outcome",
    [
        LlmRewriteResult(status="All Providers Failed", error_message="down"),
        LlmRewriteResult(status="Budget Exceeded", error_message="cap"),
        LlmRewriteResult(
            status="Refused / Blocked by Provider", error_message="refused"
        ),
        LlmRewriteResult(status="Service Disabled", error_message="disabled"),
        LlmRewriteResult(status="Formatting Error", error_message="bad"),
        httpx.ReadTimeout("timeout"),
    ],
)
async def test_2_3b_7_llm_failure_fails_cleanly_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
    llm_outcome: LlmRewriteResult | Exception,
) -> None:
    """2.3b#7: Any llm failure -> 503 Provider Failed, alert, 0 TTS/media calls."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.llm_client.enqueue(llm_outcome)
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_7"),
            json={"text": "Namaste Ramesh ji.", "language": "hinglish"},
        )

    assert resp.status_code == 503
    assert resp.json()["status"] == "Provider Failed / Retry Exhausted"
    assert any(
        a.category == "voice_script_rewrite_failed" for a in harness.alert_sink.alerts
    )
    assert len(harness.tts_provider.calls) == 0
    assert len(harness.media_client.upload_calls) == 0


async def test_2_3b_8_english_and_pure_devanagari_skip_llm_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#8: Pure English and pure Devanagari Hindi skip LlmClient.rewrite_script."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_en = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_8_en"),
            json={
                "text": "Your Jupiter period looks favourable.",
                "language": "english",
            },
        )
        r_hi = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_23b_8_hi"),
            json={"text": "नमस्ते रमेश जी, आपका समय शुभ है।", "language": "hindi"},
        )

    assert r_en.status_code == 200
    assert r_en.json()["status"] == "Success"
    assert r_hi.status_code == 200
    assert r_hi.json()["status"] == "Success"
    assert len(harness.llm_client.calls) == 0


async def test_2_3b_9_tts_script_char_limits_standard_and_extended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#9: 4,000/4,001 standard and 4,500/12,000/12,001 extended char boundaries."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for length, ext, expected in [
            (4000, False, 200),
            (4001, False, 422),
            (4500, True, 200),
            (12000, True, 200),
            (12001, True, 422),
        ]:
            harness.llm_client.calls.clear()
            harness.tts_provider.calls.clear()
            harness.media_client.upload_calls.clear()
            resp = await client.post(
                "/v1/tts",
                headers=_headers(),
                json={
                    "text": "a" * length,
                    "language": "english",
                    "extended_mode": ext,
                },
            )
            assert resp.status_code == expected
            if expected == 422:
                assert resp.json()["status"] == "Invalid Input / Limit Exceeded"
                assert len(harness.llm_client.calls) == 0
                assert len(harness.tts_provider.calls) == 0
                assert len(harness.media_client.upload_calls) == 0
            else:
                assert resp.json()["status"] == "Success"


async def test_2_3b_10_persona_selection_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#10: Default updated pace 0.90, active v2, inactive/missing -> 422."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    harness.store.personas["pandit_ji_v1"] = PersonaProfile(
        **{
            **DEFAULT_PANDIT_JI_PERSONA.__dict__,
            "speaking_pace": Decimal("0.90"),
        }
    )
    harness.store.personas["pandit_ji_v2"] = PersonaProfile(
        persona_id="pandit_ji_v2",
        display_name="Pandit Ji V2",
        is_default=False,
        is_active=True,
        tone_description="Gentle tone",
        speaking_pace=Decimal("0.95"),
        pronunciation_dict_json={},
        pause_timings_json=DEFAULT_PANDIT_JI_PERSONA.pause_timings_json,
        provider_voice_map_json={"navana_tts": "voice_v2"},
    )
    harness.store.personas["old_v0"] = PersonaProfile(
        persona_id="old_v0",
        display_name="Old Persona",
        is_default=False,
        is_active=False,
        tone_description="Retired",
        speaking_pace=Decimal("0.80"),
        pronunciation_dict_json={},
        pause_timings_json=DEFAULT_PANDIT_JI_PERSONA.pause_timings_json,
    )
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) omitted -> default pandit_ji_v1 with updated 0.90 pace
        r_a = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={"text": "Hello Ramesh.", "language": "english"},
        )
        assert r_a.status_code == 200
        assert harness.tts_provider.calls[-1].speaking_pace == pytest.approx(0.90)

        # (b) secondary active pandit_ji_v2
        r_b = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={
                "text": "Hello Ramesh.",
                "language": "english",
                "persona_profile_id": "pandit_ji_v2",
            },
        )
        assert r_b.status_code == 200
        assert harness.tts_provider.calls[-1].speaking_pace == pytest.approx(0.95)
        assert harness.tts_provider.calls[-1].voice_id == "voice_v2"

        # (c) inactive & (d) missing -> 422
        for bad_pid in ("old_v0", "missing_id"):
            r_bad = await client.post(
                "/v1/tts",
                headers=_headers(),
                json={
                    "text": "Hello Ramesh.",
                    "language": "english",
                    "persona_profile_id": bad_pid,
                },
            )
            assert r_bad.status_code == 422
            assert r_bad.json()["status"] == "Invalid Input / Limit Exceeded"


async def test_2_3b_11_media_upload_retry_idempotency_and_error_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#11: Retry once reusing same tts-upload:* idempotency_key; map 422/503."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) transient failure then success with identical idempotency_key
        harness.media_client.enqueue_upload(MediaStorageError("Storage Unavailable"))
        harness.media_client.enqueue_upload(
            MediaUploadResult(
                media_id="med_retry_ok", file_type="audio/ogg; codecs=opus"
            )
        )
        r_retry = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={"text": "Hello.", "language": "english"},
        )
        assert r_retry.status_code == 200
        assert r_retry.json()["data"]["audio_media_id"] == "med_retry_ok"
        assert len(harness.media_client.upload_calls) == 2
        k1 = harness.media_client.upload_calls[0].idempotency_key
        k2 = harness.media_client.upload_calls[1].idempotency_key
        assert k1.startswith("tts-upload:")
        assert k1 == k2

        # (b) Invalid File / Limit Exceeded -> 422
        harness.media_client.enqueue_upload(
            MediaStorageError("Invalid File / Limit Exceeded")
        )
        r_inv = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={"text": "Hello.", "language": "english"},
        )
        assert r_inv.status_code == 422
        assert r_inv.json()["status"] == "Invalid Input / Limit Exceeded"

        # (c) Service Disabled -> 503 + media_storage_unavailable alert
        harness.alert_sink.alerts.clear()
        harness.media_client.enqueue_upload(MediaStorageError("Service Disabled"))
        r_dis = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={"text": "Hello.", "language": "english"},
        )
        assert r_dis.status_code == 503
        assert r_dis.json()["status"] == "Service Disabled"
        assert any(
            a.category == "media_storage_unavailable" for a in harness.alert_sink.alerts
        )

        # (d) Storage Unavailable -> 503 + media_storage_unavailable alert
        harness.alert_sink.alerts.clear()
        harness.media_client.enqueue_upload(MediaStorageError("Storage Unavailable"))
        harness.media_client.enqueue_upload(MediaStorageError("Storage Unavailable"))
        r_unavail = await client.post(
            "/v1/tts",
            headers=_headers(),
            json={"text": "Hello.", "language": "english"},
        )
        assert r_unavail.status_code == 503
        assert r_unavail.json()["status"] == "Provider Failed / Retry Exhausted"
        assert any(
            a.category == "media_storage_unavailable" for a in harness.alert_sink.alerts
        )


async def test_2_3b_12_http_llm_client_contract_and_error_mapping() -> None:
    """2.3b#12: HttpLlmClient sends /v1/generate headers & body and maps errors."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if len(captured) == 1:
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {"text": "Namaste Ramesh ji."},
                    "error": None,
                    "trace_id": "trc_llm_12",
                },
            )
        return httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "All Providers Failed",
                "data": None,
                "error": {"code": "DOWN", "message": "all down"},
                "trace_id": "trc_llm_12",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = HttpLlmClient(
            base_url="http://llm:8003",
            internal_api_key="test-internal-key",
            client=http_client,
        )
        ok = await client.rewrite_script(
            instructions="Rewrite warmly",
            source_text="Namaste Ramesh ji.",
            trace_id="trc_llm_12",
            turn_id="trn_12",
            timeout_sec=45,
            max_output_length=2500,
        )
        fail = await client.rewrite_script(
            instructions="Rewrite warmly",
            source_text="Namaste Ramesh ji.",
            trace_id="trc_llm_12",
            turn_id="trn_12",
        )

    assert ok.status == "Success"
    assert ok.text == "Namaste Ramesh ji."
    assert fail.status == "All Providers Failed"

    req = captured[0]
    assert req.method == "POST"
    assert req.url.path == "/v1/generate"
    assert req.headers["X-Internal-Api-Key"] == "test-internal-key"
    assert req.headers["X-Caller-Service"] == "voice-speech"
    assert req.headers["X-Trace-Id"] == "trc_llm_12"
    assert req.headers["X-Turn-Id"] == "trn_12"
    payload = json.loads(req.content.decode("utf-8"))
    assert payload["task_type"] == "script_rewrite"
    assert payload["execution_mode"] == "Live"
    assert payload["expected_output_format"] == "plain_text"
    assert payload["max_output_length"] == 2500
    assert payload["allow_response_caching"] is True
    assert payload["source_tag"] == "voice-speech"
    assert payload["custom_time_limit_sec"] <= 45


async def test_2_3b_14_pii_redacted_from_logs_and_usage_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#14: Raw script & final_spoken_script absent from logs and usage logs."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    log_buffer = io.StringIO()
    configure_logging("voice-speech", stream=log_buffer)
    harness = build_voice_test_harness()
    sensitive_text = "Sita Verma DOB 12-03-1992"
    app = create_app(harness.container)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/tts",
                headers=_headers(trace_id="trc_pii_14"),
                json={
                    "text": sensitive_text,
                    "language": "english",
                    "include_final_script": True,
                    "turn_id": "trn_pii_14",
                    "part_index": 3,
                },
            )
        assert resp.status_code == 200
        raw_logs = log_buffer.getvalue()
        assert sensitive_text not in raw_logs
        assert "Sita Verma" not in raw_logs
        assert "trc_pii_14" in raw_logs
        assert "trn_pii_14" in raw_logs

        assert len(harness.store.usage_logs) == 1
        usage = harness.store.usage_logs[0]
        assert usage.log_id.startswith("vlg_")
        assert usage.operation == "tts"
        assert usage.status == VoiceStatus.SUCCESS
        assert usage.trace_id == "trc_pii_14"
        assert usage.turn_id == "trn_pii_14"
        assert usage.part_index == 3
        assert usage.chars_billed > 0
        assert usage.latency_ms >= 0
        assert sensitive_text not in repr(usage)
    finally:
        structlog.reset_defaults()
