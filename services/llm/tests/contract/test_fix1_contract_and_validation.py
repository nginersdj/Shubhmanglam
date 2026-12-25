"""Contract tests for Task 1.4-fix1: OpenAPI/spec alignment & validation hygiene."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from llm_service.adapters.db.fake_uow import build_test_harness
from llm_service.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[4]
LLM_YAML_PATH = REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "llm.yaml"
LLM_MD_PATH = REPO_ROOT / "docs" / "tech" / "services" / "llm.md"


def _internal_headers(trace_id: str = "trc_14fix1_int") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
        "X-Turn-Id": "trn_14fix1",
    }


def _admin_headers(trace_id: str = "trc_14fix1_adm") -> dict[str, str]:
    return {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": "ops-1",
        "X-Trace-Id": trace_id,
    }


def test_1_4_fix1_4_openapi_and_spec_align_operator_id_and_metrics_breakdowns() -> None:
    """1.4-fix1#4: llm.yaml requires X-Operator-Id on GETs; llm.md §5.4 aligned."""
    spec: dict[str, Any] = yaml.safe_load(LLM_YAML_PATH.read_text(encoding="utf-8"))
    components_params: dict[str, Any] = spec["components"]["parameters"]
    assert components_params["OperatorIdHeaderRequired"]["required"] is True

    for admin_get_path in ("/v1/admin/config", "/v1/admin/metrics"):
        params: list[dict[str, Any]] = spec["paths"][admin_get_path]["get"][
            "parameters"
        ]
        refs = [p.get("$ref") for p in params if "$ref" in p]
        assert "#/components/parameters/OperatorIdHeaderRequired" in refs, (
            f"Expected OperatorIdHeaderRequired on GET {admin_get_path}, got {refs}"
        )
        assert "#/components/parameters/OperatorIdHeader" not in refs, (
            f"Optional OperatorIdHeader still present on GET {admin_get_path}"
        )

    md_text = LLM_MD_PATH.read_text(encoding="utf-8")
    sec_match = re.search(
        r"### 5\.4 `GET /v1/admin/metrics`(?P<body>.*?)(?=\n### 5\.5|\Z)",
        md_text,
        flags=re.DOTALL,
    )
    assert sec_match is not None, "Could not locate section 5.4 in llm.md"
    sec_5_4 = sec_match.group("body")

    assert "X-Operator-Id" in sec_5_4, (
        "llm.md §5.4 must document X-Operator-Id on GET /v1/admin/metrics"
    )
    for required_field in ("by_task_type", "by_status", "circuit_breakers"):
        assert required_field in sec_5_4, (
            f"llm.md §5.4 must include v1 breakdown '{required_field}'"
        )
    stale_phrase = (
        "calls & spend by `task_type`, `execution_mode`, "
        "`source_tag`, and `provider_used`"
    )
    assert stale_phrase not in sec_5_4, (
        "llm.md §5.4 still promises unimplemented v1 metrics breakdowns"
    )


@pytest.mark.parametrize("bad_source_tag", ["", "   "])
async def test_1_4_fix1_5_generate_rejects_empty_or_whitespace_source_tag(
    monkeypatch: pytest.MonkeyPatch,
    bad_source_tag: str,
) -> None:
    """1.4-fix1#5: Empty/whitespace source_tag returns 422 with zero provider calls."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_test_harness()
    app = create_app(harness.container)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_14fix1_5"),
            json={
                "task_type": "chat",
                "instructions": "Greet warmly.",
                "inputs": [{"role": "user", "content": "Namaste"}],
                "source_tag": bad_source_tag,
            },
        )

    assert resp.status_code == 422
    body = resp.json()
    assert body["status"] == "Invalid Input / Limit Exceeded"
    assert body["data"] is None
    assert body["trace_id"] == "trc_14fix1_5"
    for provider in harness.providers.values():
        assert len(provider.calls) == 0


async def test_1_4_fix1_6_admin_config_patch_rejects_invalid_numeric_bounds_and_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.4-fix1#6: PATCH /v1/admin/config returns 422 (never 500) on bad numerics."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    harness = build_test_harness()
    app = create_app(harness.container)

    invalid_patches: list[tuple[str, dict[str, Any]]] = [
        (
            "default_timeout_sec_zero",
            {"task_profiles": [{"task_type": "chat", "default_timeout_sec": 0}]},
        ),
        (
            "default_timeout_sec_negative",
            {"task_profiles": [{"task_type": "chat", "default_timeout_sec": -5}]},
        ),
        (
            "request_ceiling_sec_lt_5",
            {"task_profiles": [{"task_type": "chat", "request_ceiling_sec": 4}]},
        ),
        (
            "default_max_output_tokens_zero",
            {"task_profiles": [{"task_type": "chat", "default_max_output_tokens": 0}]},
        ),
        (
            "max_input_chars_zero",
            {"task_profiles": [{"task_type": "chat", "max_input_chars": 0}]},
        ),
        (
            "cache_ttl_sec_zero",
            {"task_profiles": [{"task_type": "chat", "cache_ttl_sec": 0}]},
        ),
        (
            "default_variability_negative",
            {"task_profiles": [{"task_type": "chat", "default_variability": -0.1}]},
        ),
        (
            "default_variability_gt_1",
            {"task_profiles": [{"task_type": "chat", "default_variability": 1.5}]},
        ),
        (
            "task_profile_non_numeric",
            {"task_profiles": [{"task_type": "chat", "default_timeout_sec": "abc"}]},
        ),
        (
            "budget_negative_spend",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "max_spend_usd_micros": -1,
                    }
                ]
            },
        ),
        (
            "budget_negative_calls",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "max_call_count": -1,
                    }
                ]
            },
        ),
        (
            "budget_warn_1_out_of_range",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "warn_threshold_1_pct": 0,
                    }
                ]
            },
        ),
        (
            "budget_warn_2_out_of_range",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "warn_threshold_2_pct": 100,
                    }
                ]
            },
        ),
        (
            "budget_warn_1_gte_warn_2",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "warn_threshold_1_pct": 90,
                        "warn_threshold_2_pct": 75,
                    }
                ]
            },
        ),
        (
            "budget_non_numeric_spend",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "max_spend_usd_micros": "abc",
                    }
                ]
            },
        ),
        (
            "budget_non_numeric_calls",
            {
                "budget_policies": [
                    {
                        "scope_type": "global",
                        "scope_value": "*",
                        "period_type": "daily",
                        "max_call_count": "abc",
                    }
                ]
            },
        ),
    ]

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        before_resp = await client.get("/v1/admin/config", headers=_admin_headers())
        assert before_resp.status_code == 200
        before_data = before_resp.json()["data"]

        for label, patch_body in invalid_patches:
            resp = await client.patch(
                "/v1/admin/config",
                headers=_admin_headers(f"trc_14fix1_6_{label}"),
                json=patch_body,
            )
            assert resp.status_code == 422, (
                f"Case {label!r}: expected 422, got {resp.status_code} ({resp.text})"
            )
            body = resp.json()
            assert body["data"] is None
            assert body["error"] is not None

        after_resp = await client.get("/v1/admin/config", headers=_admin_headers())
        assert after_resp.status_code == 200
        assert after_resp.json()["data"] == before_data
