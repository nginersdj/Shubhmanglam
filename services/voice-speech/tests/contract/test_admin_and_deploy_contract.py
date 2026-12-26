"""Contract tests for admin APIs, Dockerfile, compose & health (2.3c#13,17)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml
from voice_speech.adapters.db.fake_uow import build_voice_test_harness
from voice_speech.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "voice-speech.yaml"
DOCKERFILE_PATH = REPO_ROOT / "services" / "voice-speech" / "Dockerfile"
COMPOSE_PATH = REPO_ROOT / "docker-compose.yml"


def _admin_headers(
    *,
    api_key: str | None = "test-admin-key",
    operator_id: str | None = "ops_alice",
    trace_id: str = "trc_contract_23c",
) -> dict[str, str]:
    headers: dict[str, str] = {"X-Trace-Id": trace_id}
    if api_key is not None:
        headers["X-Admin-Api-Key"] = api_key
    if operator_id is not None:
        headers["X-Operator-Id"] = operator_id
    return headers


async def test_2_3c_13_admin_auth_headers_bounds_and_envelopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#13: 401 admin key, 403 missing operator, 422 bounds, OpenAPI envelopes."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert "/v1/admin/config" in spec["paths"]
    assert "/v1/admin/personas" in spec["paths"]
    assert "/v1/admin/metrics" in spec["paths"]

    harness = build_voice_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) missing/wrong X-Admin-Api-Key -> 401 ErrorEnvelope
        for bad_key in (None, "wrong-admin-key"):
            for method, path in (
                ("GET", "/v1/admin/config"),
                ("GET", "/v1/admin/personas"),
                ("GET", "/v1/admin/metrics"),
            ):
                r401 = await client.request(
                    method, path, headers=_admin_headers(api_key=bad_key)
                )
                assert r401.status_code == 401
                b401 = r401.json()
                assert b401["schema_version"] == "1.0"
                assert b401["data"] is None
                assert b401["error"] is not None
                assert b401["trace_id"]

        # (b) missing X-Operator-Id on mutating endpoints -> 403 (shared.auth)
        r_patch_no_op = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(operator_id=None),
            json={"tts_enabled": False},
        )
        assert r_patch_no_op.status_code == 403

        r_put_no_op = await client.put(
            "/v1/admin/personas",
            headers=_admin_headers(operator_id=None),
            json={
                "persona_id": "p_test",
                "display_name": "Test",
                "tone_description": "Calm",
                "pause_timings_json": {"sentence_sec": 0.8},
            },
        )
        assert r_put_no_op.status_code == 403

        # (c) invalid bounds -> 422
        bad_patches: list[dict[str, object]] = [
            {"tts_paid_reserve_pct": 101},
            {"stt_retry_window_sec": 5},
            {"stt_provider_order": []},
        ]
        for bad_patch in bad_patches:
            r_bad = await client.patch(
                "/v1/admin/config",
                headers=_admin_headers(),
                json=bad_patch,
            )
            assert r_bad.status_code == 422, f"Expected 422 for {bad_patch}"

        r_bad_persona = await client.put(
            "/v1/admin/personas",
            headers=_admin_headers(),
            json={
                "persona_id": "p_bad",
                "display_name": "Bad Pace",
                "tone_description": "Too fast",
                "speaking_pace": 3.0,
                "pause_timings_json": {"sentence_sec": 0.8},
            },
        )
        assert r_bad_persona.status_code == 422

        # Valid responses match envelope keys
        for path in ("/v1/admin/config", "/v1/admin/personas", "/v1/admin/metrics"):
            ok = await client.get(path, headers=_admin_headers())
            assert ok.status_code == 200
            body = ok.json()
            assert body["schema_version"] == "1.0"
            assert body["status"] == "Success"
            assert body["error"] is None
            assert body["trace_id"] == "trc_contract_23c"
            assert body["data"] is not None


async def test_2_3c_17_dockerfile_compose_and_health_contract() -> None:
    """2.3c#17: Dockerfile installs ffmpeg; compose wires :8002; health probes work."""
    assert DOCKERFILE_PATH.is_file(), f"Missing {DOCKERFILE_PATH}"
    dockerfile_text = DOCKERFILE_PATH.read_text(encoding="utf-8")
    assert "ffmpeg" in dockerfile_text

    compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    services = compose.get("services", {})
    assert "voice-speech" in services
    svc = services["voice-speech"]

    ports = [str(p) for p in svc.get("ports", [])]
    assert any("8002" in p for p in ports)

    env = svc.get("environment", {})
    env_text = str(env)
    assert "db_voice" in env_text
    assert "MEDIA_STORAGE_BASE_URL" in env_text
    assert "LLM_BASE_URL" in env_text

    healthcheck = svc.get("healthcheck", {})
    assert "/healthz" in str(healthcheck)

    depends_on = svc.get("depends_on", {})
    dep_names = set(depends_on.keys() if isinstance(depends_on, dict) else depends_on)
    assert "postgres" in dep_names
    assert "media-storage" in dep_names
    assert "llm" in dep_names

    # Verify /healthz (200) and /readyz (200 when DB healthy, 503 when DB down)
    harness = build_voice_test_harness()
    app = create_app(harness.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/readyz")).status_code == 200

    async def _down_db() -> bool:
        return False

    harness.container.db_health_check = _down_db
    app_down = create_app(harness.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_down), base_url="http://test"
    ) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/readyz")).status_code == 503
