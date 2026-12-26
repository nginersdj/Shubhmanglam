"""Contract tests for orders-payments HTTP envelope, auth, errors & logs."""

from __future__ import annotations

import json
import logging
from collections.abc import MutableMapping
from typing import Any

import httpx
import pytest
import structlog
from orders_payments.adapters.db.fake_uow import build_test_harness
from orders_payments.domain.entities import OrdersStatus, UserWallet
from orders_payments.domain.errors import (
    DuplicateClaimOrUtrError,
    HoldAlreadyActiveError,
    HoldExpiredOrNotFoundError,
    InsufficientCreditsError,
    InvalidInputError,
    PaymentProviderUnavailableError,
    ServiceDisabledError,
)
from orders_payments.main import create_app


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "conversation-brain",
    trace_id: str = "trc_contract_15a",
    turn_id: str | None = "trn_contract_15a",
    idempotency_key: str | None = None,
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": trace_id}
    if turn_id is not None:
        hdrs["X-Turn-Id"] = turn_id
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    if idempotency_key is not None:
        hdrs["X-Idempotency-Key"] = idempotency_key
    return hdrs


async def test_1_5a_03_entitlements_check_ineligible_returns_http_200_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.5a#03: POST /v1/entitlements/check with 0 credits returns 200 (not 409)."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_test_harness()
    user_id = "usr_01960000-0000-7000-8000-000000000003"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=0,
        held_credits=0,
        welcome_granted=True,
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/entitlements/check",
            headers=_headers(trace_id="trc_15a_03"),
            json={
                "user_id": user_id,
                "action_type": "deep_question",
                "future_ignored_field": "ok",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["error"] is None
    assert body["trace_id"] == "trc_15a_03"
    assert body["data"] == {
        "eligible": False,
        "credits_required": 1,
        "available_credits": 0,
        "held_credits": 0,
        "shortfall_credits": 1,
        "resolved_action_type": "deep_question",
        "is_free_allowance": False,
        "welcome_just_granted": False,
        "profile_already_unlocked": False,
    }


async def test_1_5a_15_auth_validation_service_disabled_and_8_status_mappings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.5a#15: Auth (401/403), 422 (no input echo), kill switch (503) & 8 statuses."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_test_harness()
    app = create_app(harness.container)

    # Verify all 8 OrdersStatus domain error subclasses map to documented HTTP codes
    expected_mappings = [
        (OrdersStatus.SUCCESS, 200, None),
        (OrdersStatus.INSUFFICIENT_CREDITS, 409, InsufficientCreditsError()),
        (OrdersStatus.HOLD_ALREADY_ACTIVE, 409, HoldAlreadyActiveError()),
        (OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND, 404, HoldExpiredOrNotFoundError()),
        (OrdersStatus.DUPLICATE_CLAIM_OR_UTR, 409, DuplicateClaimOrUtrError()),
        (OrdersStatus.INVALID_INPUT, 400, InvalidInputError()),
        (
            OrdersStatus.PAYMENT_PROVIDER_UNAVAILABLE,
            503,
            PaymentProviderUnavailableError(),
        ),
        (OrdersStatus.SERVICE_DISABLED, 503, ServiceDisabledError()),
    ]
    assert len(OrdersStatus) == 8
    for status_enum, http_code, err in expected_mappings:
        if err is not None:
            assert err.http_status == http_code
            assert err.domain_status == status_enum

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) Missing or wrong X-Internal-Api-Key -> 401 envelope with trace_id
        for bad_key in (None, "wrong-key"):
            r401 = await client.post(
                "/v1/entitlements/check",
                headers=_headers(api_key=bad_key, trace_id="trc_401"),
                json={"user_id": "usr_1", "action_type": "deep_question"},
            )
            assert r401.status_code == 401
            b401 = r401.json()
            assert b401["trace_id"] == "trc_401"
            assert b401["data"] is None
            assert b401["error"] is not None

        # (b) Valid key, missing X-Caller-Service -> 403 envelope
        r403 = await client.post(
            "/v1/entitlements/check",
            headers=_headers(caller=None, trace_id="trc_403"),
            json={"user_id": "usr_1", "action_type": "deep_question"},
        )
        assert r403.status_code == 403
        assert r403.json()["trace_id"] == "trc_403"

        # (c) Missing/blank X-Idempotency-Key on POST /v1/credits/spend -> 422
        for bad_idem in (None, "   "):
            r_idem = await client.post(
                "/v1/credits/spend",
                headers=_headers(idempotency_key=bad_idem, trace_id="trc_idem"),
                json={"user_id": "usr_1", "action_type": "post_confirm_edit"},
            )
            assert r_idem.status_code == 422
            body_idem = r_idem.json()
            assert body_idem["status"] == OrdersStatus.INVALID_INPUT
            assert body_idem["trace_id"] == "trc_idem"
            for err_item in body_idem["error"]["details"]["errors"]:
                assert "input" not in err_item

        # (d) Invalid action_type and limit=0/101 -> 422 without raw input echo
        r_action = await client.post(
            "/v1/entitlements/check",
            headers=_headers(trace_id="trc_bad_action"),
            json={"user_id": "usr_1", "action_type": "secret_bad_action"},
        )
        assert r_action.status_code == 422
        assert r_action.json()["status"] == OrdersStatus.INVALID_INPUT
        assert "secret_bad_action" not in r_action.text

        for bad_limit in (0, 101):
            r_lim = await client.get(
                f"/v1/users/usr_1/balance-history?limit={bad_limit}",
                headers=_headers(trace_id="trc_bad_limit"),
            )
            assert r_lim.status_code == 422
            assert r_lim.json()["status"] == OrdersStatus.INVALID_INPUT

        # (e) service_enabled=false -> 503 Service Disabled on guarded endpoints;
        # balance-history & /healthz remain 200
        harness.db.config["service_enabled"] = False

        r_chk_disabled = await client.post(
            "/v1/entitlements/check",
            headers=_headers(trace_id="trc_dis_1"),
            json={"user_id": "usr_1", "action_type": "deep_question"},
        )
        assert r_chk_disabled.status_code == 503
        assert r_chk_disabled.json()["status"] == OrdersStatus.SERVICE_DISABLED

        r_spend_disabled = await client.post(
            "/v1/credits/spend",
            headers=_headers(idempotency_key="k_dis", trace_id="trc_dis_2"),
            json={"user_id": "usr_1", "action_type": "post_confirm_edit"},
        )
        assert r_spend_disabled.status_code == 503
        assert r_spend_disabled.json()["status"] == OrdersStatus.SERVICE_DISABLED

        r_cat_disabled = await client.get(
            "/v1/catalog/offers?user_id=usr_1",
            headers=_headers(trace_id="trc_dis_3"),
        )
        assert r_cat_disabled.status_code == 503
        assert r_cat_disabled.json()["status"] == OrdersStatus.SERVICE_DISABLED

        r_hist_ok = await client.get(
            "/v1/users/usr_unknown/balance-history",
            headers=_headers(trace_id="trc_hist_ok"),
        )
        assert r_hist_ok.status_code == 200
        assert r_hist_ok.json()["status"] == OrdersStatus.SUCCESS

        r_health_ok = await client.get("/healthz")
        assert r_health_ok.status_code == 200


async def test_1_5a_18_health_readyz_and_structured_logs_zero_secret_leak(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1.5a#18: /healthz, /readyz (up/down) & structlog fields with zero secrets."""
    secret_internal = "super-secret-internal-key-15a"
    secret_admin = "super-secret-admin-key-15a"
    secret_approval = "super-secret-approval-token-15a"
    secret_salt = "super-secret-anon-salt-15a"

    monkeypatch.setenv("INTERNAL_API_KEY", secret_internal)
    monkeypatch.setenv("ADMIN_API_KEY", secret_admin)
    monkeypatch.setenv("APPROVAL_TOKEN_SECRET", secret_approval)
    monkeypatch.setenv("ANONYMIZATION_SALT", secret_salt)

    harness = build_test_harness()
    harness.container.settings.internal_api_key = secret_internal
    harness.container.settings.admin_api_key = secret_admin
    harness.container.settings.approval_token_secret = secret_approval
    harness.container.settings.anonymization_salt = secret_salt

    app = create_app(harness.container)

    captured_events: list[MutableMapping[str, Any]] = []
    with structlog.testing.capture_logs() as cap_struct:
        with caplog.at_level(logging.INFO):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                r_health = await client.get("/healthz")
                assert r_health.status_code == 200
                assert r_health.json() == {"status": "ok"}

                harness.db.db_ready = True
                r_ready_up = await client.get("/readyz")
                assert r_ready_up.status_code == 200

                harness.db.db_ready = False
                r_ready_down = await client.get("/readyz")
                assert r_ready_down.status_code == 503

                harness.db.db_ready = True
                r_ent = await client.post(
                    "/v1/entitlements/check",
                    headers=_headers(
                        api_key=secret_internal,
                        trace_id="trc_log_15a",
                        turn_id="trn_log_15a",
                    ),
                    json={
                        "user_id": "usr_01960000-0000-7000-8000-000000000018",
                        "action_type": "initial_overview",
                    },
                )
                assert r_ent.status_code == 200

        captured_events.extend(cap_struct)

    combined_log_text = json.dumps(captured_events, default=str) + "\n" + caplog.text
    for secret in (secret_internal, secret_admin, secret_approval, secret_salt):
        assert secret not in combined_log_text

    matching = [
        ev
        for ev in captured_events
        if ev.get("trace_id") == "trc_log_15a"
        and ev.get("turn_id") == "trn_log_15a"
        and ev.get("user_id") == "usr_01960000-0000-7000-8000-000000000018"
        and "latency_ms" in ev
        and "status" in ev
    ]
    assert matching, f"Expected structured request log entry, got: {captured_events}"
    assert any(ev.get("service") == "orders-payments" for ev in matching)
