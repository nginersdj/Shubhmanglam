"""Contract tests for POST /v1/stt auth, validation & OpenAPI (2.3a#10-11)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml
from voice_speech.adapters.db.fake_uow import build_voice_test_harness
from voice_speech.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "voice-speech.yaml"


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "messaging-gateway",
    trace_id: str | None = "trc_contract_23a",
) -> dict[str, str]:
    hdrs: dict[str, str] = {}
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    if trace_id is not None:
        hdrs["X-Trace-Id"] = trace_id
    return hdrs


async def test_2_3a_10_stt_auth_validation_and_extra_ignore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#10: 401 key, 403 caller, 422 empty media_id, extra field ignored."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_voice_test_harness(duration_sec=5.0)
    harness.media_client.put("med_1", b"OggS" + b"\x00" * 128)
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) missing / wrong X-Internal-Api-Key -> 401 ErrorEnvelope with trace_id
        for bad_key in (None, "wrong-key"):
            r401 = await client.post(
                "/v1/stt",
                headers=_headers(api_key=bad_key, trace_id="trc_401"),
                json={"audio_media_id": "med_1"},
            )
            assert r401.status_code == 401
            b401 = r401.json()
            assert b401["schema_version"] == "1.0"
            assert b401["data"] is None
            assert b401["error"] is not None
            assert b401["trace_id"]

        # (b) valid key, missing X-Caller-Service -> 403 ErrorEnvelope
        r403 = await client.post(
            "/v1/stt",
            headers=_headers(caller=None, trace_id="trc_403"),
            json={"audio_media_id": "med_1"},
        )
        assert r403.status_code == 403
        b403 = r403.json()
        assert b403["data"] is None
        assert b403["error"] is not None
        assert b403["trace_id"]

        # (c) empty / whitespace audio_media_id -> 422 SttEnvelope
        for bad_id in ("", "   "):
            r422 = await client.post(
                "/v1/stt",
                headers=_headers(trace_id="trc_422"),
                json={"audio_media_id": bad_id},
            )
            assert r422.status_code == 422
            b422 = r422.json()
            assert b422["schema_version"] == "1.0"
            assert b422["status"] == "Invalid Input / Limit Exceeded"
            assert b422["trace_id"] == "trc_422"

        # (d) unknown extra JSON field ignored -> 200 Success
        r200 = await client.post(
            "/v1/stt",
            headers=_headers(trace_id="trc_extra"),
            json={"audio_media_id": "med_1", "unknown_future_field": 123},
        )
        assert r200.status_code == 200
        assert r200.json()["status"] == "Success"


async def test_2_3a_11_stt_envelope_matches_openapi_voice_status_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3a#11: Validate STT envelopes against voice-speech.yaml VoiceStatus."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    voice_status_enum = set(spec["components"]["schemas"]["VoiceStatus"]["enum"])
    assert voice_status_enum == {
        "Success",
        "Needs Clarification",
        "Invalid Input / Limit Exceeded",
        "Budget Exceeded",
        "Service Disabled",
        "Provider Failed / Retry Exhausted",
    }
    expected_data_keys = set(
        spec["components"]["schemas"]["SttEnvelope"]["properties"]["data"][
            "properties"
        ].keys()
    )

    harness = build_voice_test_harness(duration_sec=4.0)
    harness.media_client.put("med_ok", b"OggS" + b"\x00" * 128)
    harness.media_client.put("med_empty", b"")
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Success with explicit X-Trace-Id
        r_ok = await client.post(
            "/v1/stt",
            headers=_headers(trace_id="trc_explicit_11"),
            json={"audio_media_id": "med_ok"},
        )
        assert r_ok.status_code == 200
        b_ok = r_ok.json()
        assert b_ok["schema_version"] == "1.0"
        assert b_ok["status"] in voice_status_enum
        assert b_ok["status"] == "Success"
        assert b_ok["trace_id"] == "trc_explicit_11"
        assert set(b_ok["data"].keys()) == expected_data_keys
        assert "audio_bytes" not in b_ok["data"]

        # 2. Needs Clarification on empty audio with generated trc_* & null lang
        r_nc = await client.post(
            "/v1/stt",
            headers=_headers(trace_id=None),
            json={"audio_media_id": "med_empty"},
        )
        assert r_nc.status_code == 200
        b_nc = r_nc.json()
        assert b_nc["schema_version"] == "1.0"
        assert b_nc["status"] in voice_status_enum
        assert b_nc["status"] == "Needs Clarification"
        assert b_nc["trace_id"].startswith("trc_")
        assert set(b_nc["data"].keys()) == expected_data_keys
        assert b_nc["data"]["detected_language"] is None

        # 3. Invalid Input / Limit Exceeded
        r_inv = await client.post(
            "/v1/stt",
            headers=_headers(trace_id="trc_inv_11"),
            json={"audio_media_id": "med_ok", "language_hint": "klingon"},
        )
        assert r_inv.status_code == 422
        b_inv = r_inv.json()
        assert b_inv["schema_version"] == "1.0"
        assert b_inv["status"] in voice_status_enum
        assert b_inv["status"] == "Invalid Input / Limit Exceeded"
        assert b_inv["trace_id"] == "trc_inv_11"
