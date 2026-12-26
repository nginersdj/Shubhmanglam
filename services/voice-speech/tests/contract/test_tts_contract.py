"""Contract tests for POST /v1/tts auth, validation & OpenAPI (2.3b#13)."""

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
    caller: str | None = "conversation-brain",
    trace_id: str | None = "trc_contract_23b",
) -> dict[str, str]:
    hdrs: dict[str, str] = {}
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    if trace_id is not None:
        hdrs["X-Trace-Id"] = trace_id
    return hdrs


async def test_2_3b_13_tts_auth_validation_extra_ignore_and_openapi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3b#13: 401 key, 403 caller, 422 invalid input, extra field ignored -> 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    expected_data_keys = set(
        spec["components"]["schemas"]["TtsEnvelope"]["properties"]["data"][
            "properties"
        ].keys()
    )

    harness = build_voice_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) missing / wrong X-Internal-Api-Key -> 401 ErrorEnvelope
        for bad_key in (None, "wrong-key"):
            r401 = await client.post(
                "/v1/tts",
                headers=_headers(api_key=bad_key, trace_id="trc_tts_401"),
                json={"text": "Namaste"},
            )
            assert r401.status_code == 401
            b401 = r401.json()
            assert b401["data"] is None
            assert b401["error"] is not None
            assert b401["trace_id"]

        # (b) missing X-Caller-Service -> 403 ErrorEnvelope
        r403 = await client.post(
            "/v1/tts",
            headers=_headers(caller=None, trace_id="trc_tts_403"),
            json={"text": "Namaste"},
        )
        assert r403.status_code == 403
        assert r403.json()["error"] is not None

        # (c) empty/whitespace text, (d) unsupported language, (e) invalid priority
        for payload in (
            {"text": ""},
            {"text": "   "},
            {"text": "Hello", "language": "french"},
            {"text": "Hello", "priority": "urgent"},
        ):
            r422 = await client.post(
                "/v1/tts",
                headers=_headers(trace_id="trc_tts_422"),
                json=payload,
            )
            assert r422.status_code == 422
            b422 = r422.json()
            assert b422["status"] == "Invalid Input / Limit Exceeded"
            assert b422["trace_id"] == "trc_tts_422"

        # (f) unknown extra JSON field ignored -> 200 TtsEnvelope
        r200 = await client.post(
            "/v1/tts",
            headers=_headers(trace_id="trc_tts_extra"),
            json={
                "text": "Namaste.",
                "language": "english",
                "unknown_future_field": True,
            },
        )
        assert r200.status_code == 200
        b200 = r200.json()
        assert b200["schema_version"] == "1.0"
        assert b200["status"] == "Success"
        assert b200["trace_id"] == "trc_tts_extra"
        assert set(b200["data"].keys()) == expected_data_keys
