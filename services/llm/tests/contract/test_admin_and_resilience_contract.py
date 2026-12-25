"""Contract tests for resilience statuses & admin APIs (1.3b#13-#16)."""

from __future__ import annotations

import httpx
import pytest
from llm_service.adapters.db.fake_uow import (
    build_test_harness,
    make_chat_profile,
    make_evaluation_profile,
    make_script_rewrite_profile,
)
from llm_service.domain.entities import (
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    ProviderName,
)
from llm_service.main import create_app
from llm_service.ports.providers import (
    ProviderCallResponse,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _internal_headers(trace_id: str = "trc_contract_13b") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
        "X-Turn-Id": "trn_contract_13b",
    }


def _admin_headers(
    *,
    api_key: str | None = "test-admin-key",
    operator_id: str | None = "ops-1",
    trace_id: str = "trc_admin_13b",
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": trace_id}
    if api_key is not None:
        hdrs["X-Admin-Api-Key"] = api_key
    if operator_id is not None:
        hdrs["X-Operator-Id"] = operator_id
    return hdrs


async def test_1_3b_13_generate_budget_disabled_all_failed_and_cache_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#13: GenerateEnvelope for 429, 503 disabled, 503 all-failed, 200 cache."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    secret_ant = "sk-ant-secret-8888"

    # (a) Budget hard stop -> 429 Budget Exceeded
    harness_budget = build_test_harness(
        api_keys={ProviderName.ANTHROPIC: secret_ant},
        budget_policies=[
            BudgetPolicy(
                policy_id="pol_zero",
                scope_type=BudgetScopeType.GLOBAL,
                scope_value="*",
                period_type=BudgetPeriodType.DAILY,
                max_spend_usd_micros=None,
                max_call_count=0,
            )
        ],
    )
    app_budget = create_app(harness_budget.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_budget), base_url="http://test"
    ) as client:
        r_budget = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_13a"),
            json={
                "task_type": "chat",
                "instructions": "Greet.",
                "inputs": [{"role": "user", "content": "Hi"}],
            },
        )
    assert r_budget.status_code == 429
    b_budget = r_budget.json()
    assert b_budget["status"] == "Budget Exceeded"
    assert b_budget["data"] is None
    assert b_budget["trace_id"] == "trc_13b_13a"
    assert secret_ant not in r_budget.text

    # (b) Kill switch active -> 503 Service Disabled
    harness_disabled = build_test_harness(
        service_config_overrides={"global_enabled": False}
    )
    app_disabled = create_app(harness_disabled.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_disabled), base_url="http://test"
    ) as client:
        r_disabled = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_13b"),
            json={
                "task_type": "chat",
                "instructions": "Greet.",
                "inputs": [{"role": "user", "content": "Hi"}],
            },
        )
    assert r_disabled.status_code == 503
    b_disabled = r_disabled.json()
    assert b_disabled["status"] == "Service Disabled"
    assert b_disabled["data"] is None
    assert b_disabled["trace_id"] == "trc_13b_13b"

    # (c) All providers failing -> 503 All Providers Failed (zero vendor/model/key leak)
    harness_fail = build_test_harness(
        api_keys={
            ProviderName.ANTHROPIC: secret_ant,
            ProviderName.OPENAI: "sk-oai-secret-7777",
            ProviderName.GEMINI: "sk-gem-secret-6666",
        }
    )
    harness_fail.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderTimeoutError("anthropic timeout")
    )
    harness_fail.providers[ProviderName.OPENAI].enqueue(
        ProviderUnavailableError("openai 503")
    )
    harness_fail.providers[ProviderName.GEMINI].enqueue(
        ProviderRateLimitError("gemini 429")
    )
    app_fail = create_app(harness_fail.container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_fail), base_url="http://test"
    ) as client:
        r_fail = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_13c"),
            json={
                "task_type": "chat",
                "instructions": "Greet.",
                "inputs": [{"role": "user", "content": "Hi"}],
            },
        )
    assert r_fail.status_code == 503
    b_fail = r_fail.json()
    assert b_fail["status"] == "All Providers Failed"
    assert b_fail["data"] is None
    for forbidden in ("anthropic", "openai", "gemini", "claude", "gpt-4o", secret_ant):
        assert forbidden not in r_fail.text.lower()

    # (d) Cache hit -> 200 Success, from_cache=True, cost=0, zero-leak keys
    harness_cache = build_test_harness(profiles=[make_script_rewrite_profile()])
    harness_cache.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text="नमस्ते जी",
            input_tokens=80,
            cached_input_tokens=0,
            output_tokens=20,
        )
    )
    app_cache = create_app(harness_cache.container)
    payload_cache = {
        "task_type": "script_rewrite",
        "instructions": "Convert to Devanagari.",
        "inputs": [{"role": "user", "content": "Namaste ji"}],
        "allow_response_caching": True,
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_cache), base_url="http://test"
    ) as client:
        r_first = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_13d1"),
            json=payload_cache,
        )
        assert r_first.status_code == 200
        r_second = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_13d2"),
            json=payload_cache,
        )
    assert r_second.status_code == 200
    b_second = r_second.json()
    assert b_second["status"] == "Success"
    assert b_second["data"]["from_cache"] is True
    assert b_second["data"]["estimated_cost_usd_micros"] == 0
    assert set(b_second["data"].keys()) == {
        "result_text",
        "result_json",
        "from_cache",
        "input_tokens",
        "output_tokens",
        "estimated_cost_usd_micros",
        "latency_ms",
    }


async def test_1_3b_14_admin_endpoints_auth_and_masked_config_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#14: Admin routes enforce 401/403 and return masked AdminConfigEnvelope."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    secret_key = "sk-ant-super-secret-4321"
    harness = build_test_harness(api_keys={ProviderName.ANTHROPIC: secret_key})
    app = create_app(harness.container)

    endpoints: list[tuple[str, str, dict[str, object] | None]] = [
        ("GET", "/v1/admin/config", None),
        ("PATCH", "/v1/admin/config", {"offline_mode_enabled": True}),
        (
            "PUT",
            "/v1/admin/provider-keys",
            {"provider_name": "openai", "api_key": "sk-new-9999", "status": "active"},
        ),
        ("GET", "/v1/admin/metrics", None),
    ]

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for method, path, body in endpoints:
            # (a) missing and wrong X-Admin-Api-Key -> 401 ErrorEnvelope
            r_missing = await client.request(
                method, path, headers=_admin_headers(api_key=None), json=body
            )
            assert r_missing.status_code == 401
            assert r_missing.json()["data"] is None
            assert r_missing.json()["error"] is not None

            r_wrong = await client.request(
                method, path, headers=_admin_headers(api_key="wrong-admin"), json=body
            )
            assert r_wrong.status_code == 401

            # (b) missing X-Operator-Id -> 403 ErrorEnvelope
            r_no_op = await client.request(
                method, path, headers=_admin_headers(operator_id=None), json=body
            )
            assert r_no_op.status_code == 403
            assert r_no_op.json()["data"] is None
            assert r_no_op.json()["error"] is not None

        # (c) valid admin headers on GET /v1/admin/config -> 200 AdminConfigEnvelope
        r_ok = await client.get(
            "/v1/admin/config",
            headers=_admin_headers(trace_id="trc_13b_14_ok"),
        )
    assert r_ok.status_code == 200
    b_ok = r_ok.json()
    assert b_ok["status"] == "Success"
    assert b_ok["trace_id"] == "trc_13b_14_ok"
    data = b_ok["data"]
    assert set(data.keys()) >= {
        "service_config",
        "task_profiles",
        "budget_policies",
        "provider_keys",
    }
    assert len(data["provider_keys"]) == 1
    assert data["provider_keys"][0]["key_fingerprint"] == "...4321"
    assert secret_key not in r_ok.text


async def test_1_3b_15_admin_key_rotation_404_disable_and_live_kill_switch_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#15: PUT provider-keys rotates/404s; PATCH disables evaluation."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    harness = build_test_harness(
        profiles=[make_chat_profile(), make_evaluation_profile()],
        api_keys={
            ProviderName.ANTHROPIC: "sk-ant-initial-1111",
            ProviderName.OPENAI: "sk-oai-initial-2222",
        },
    )
    app = create_app(harness.container)
    new_oai_key = "sk-oai-rotated-secret-7890"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # (a) Rotate openai key -> 200 ProviderKeyEnvelope with masked fingerprint only
        r_rot = await client.put(
            "/v1/admin/provider-keys",
            headers=_admin_headers(trace_id="trc_13b_15a"),
            json={
                "provider_name": "openai",
                "api_key": new_oai_key,
                "status": "active",
            },
        )
        assert r_rot.status_code == 200
        b_rot = r_rot.json()
        assert b_rot["status"] == "Success"
        assert b_rot["data"]["provider_name"] == "openai"
        assert b_rot["data"]["key_fingerprint"] == "...7890"
        assert b_rot["data"]["status"] == "active"
        assert new_oai_key not in r_rot.text

        # (b) Disable non-existent provider (cerebras) with api_key=null -> 404
        r_404 = await client.put(
            "/v1/admin/provider-keys",
            headers=_admin_headers(trace_id="trc_13b_15b"),
            json={
                "provider_name": "cerebras",
                "api_key": None,
                "status": "disabled",
            },
        )
        assert r_404.status_code == 404
        assert r_404.json()["data"] is None
        assert r_404.json()["error"] is not None

        # (c) PATCH /v1/admin/config disables evaluation
        r_patch = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(trace_id="trc_13b_15c"),
            json={"task_profiles": [{"task_type": "evaluation", "is_enabled": False}]},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["status"] == "Success"

        # (d) POST /v1/generate -> evaluation 503 Service Disabled, chat 200 Success
        r_eval = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_15d1"),
            json={
                "task_type": "evaluation",
                "instructions": "Grade this.",
                "inputs": [{"role": "user", "content": "Sample"}],
            },
        )
        assert r_eval.status_code == 503
        assert r_eval.json()["status"] == "Service Disabled"

        r_chat = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_13b_15d2"),
            json={
                "task_type": "chat",
                "instructions": "Greet.",
                "inputs": [{"role": "user", "content": "Namaste"}],
            },
        )
        assert r_chat.status_code == 200
        assert r_chat.json()["status"] == "Success"


async def test_1_3b_16_admin_metrics_envelope_and_window_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3b#16: GET /v1/admin/metrics aggregates safely & checks window [1, 720]."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    sensitive_prompt = "PRIVATE_KUNDLI_PROMPT_1992_JAIPUR"
    sensitive_output = "PRIVATE_KUNDLI_OUTPUT_SHANI"
    secret_key = "sk-ant-metrics-secret-5555"

    harness = build_test_harness(
        profiles=[make_chat_profile(), make_script_rewrite_profile()],
        api_keys={
            ProviderName.ANTHROPIC: secret_key,
            ProviderName.OPENAI: "sk-oai-metrics-6666",
            ProviderName.GEMINI: "sk-gem-metrics-7777",
        },
    )
    app = create_app(harness.container)

    # 1. Failover call on chat (anthropic fails -> openai succeeds)
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderUnavailableError("transient 503")
    )
    harness.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text=sensitive_output,
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=20,
        ),
        # 2. Cached script_rewrite call
        ProviderCallResponse(
            text="Cached rewrite text",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=20,
        ),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r1 = await client.post(
            "/v1/generate",
            headers=_internal_headers("trc_m1"),
            json={
                "task_type": "chat",
                "instructions": sensitive_prompt,
                "inputs": [{"role": "user", "content": "Hello"}],
            },
        )
        assert r1.status_code == 200

        cache_req = {
            "task_type": "script_rewrite",
            "instructions": "Rewrite",
            "inputs": [{"role": "user", "content": "Namaste"}],
            "allow_response_caching": True,
        }
        assert (
            await client.post(
                "/v1/generate", headers=_internal_headers("trc_m2"), json=cache_req
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/generate", headers=_internal_headers("trc_m3"), json=cache_req
            )
        ).status_code == 200

        # Invalid input error call
        assert (
            await client.post(
                "/v1/generate",
                headers=_internal_headers("trc_m4"),
                json={
                    "task_type": "unknown_task",
                    "instructions": "x",
                    "inputs": [{"role": "user", "content": "y"}],
                },
            )
        ).status_code == 422

        # Valid metrics query
        r_metrics = await client.get(
            "/v1/admin/metrics?window_hours=24",
            headers=_admin_headers(trace_id="trc_13b_16"),
        )
        assert r_metrics.status_code == 200
        body = r_metrics.json()
        assert body["status"] == "Success"
        data = body["data"]
        required_keys = {
            "window_hours",
            "total_calls",
            "total_spend_usd_micros",
            "cache_hit_rate",
            "backup_failover_rate",
            "latency_p50_ms",
            "latency_p95_ms",
            "by_task_type",
            "by_status",
            "circuit_breakers",
        }
        assert required_keys.issubset(set(data.keys()))
        assert data["window_hours"] == 24
        assert data["total_calls"] == 4
        assert data["cache_hit_rate"] > 0
        assert data["backup_failover_rate"] > 0
        for forbidden in (sensitive_prompt, sensitive_output, secret_key):
            assert forbidden not in r_metrics.text

        # Out-of-range window_hours -> 422
        r_zero = await client.get(
            "/v1/admin/metrics?window_hours=0",
            headers=_admin_headers(),
        )
        assert r_zero.status_code == 422
        r_over = await client.get(
            "/v1/admin/metrics?window_hours=721",
            headers=_admin_headers(),
        )
        assert r_over.status_code == 422
