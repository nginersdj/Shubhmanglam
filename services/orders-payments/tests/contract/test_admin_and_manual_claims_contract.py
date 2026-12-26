"""Contract tests for Task 1.6b admin endpoints, 8 OrdersStatus, logs & Docker."""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from orders_payments.adapters.db.fake_uow import build_test_harness
from orders_payments.domain.entities import OrdersStatus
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
from orders_payments.settings import OrdersSettings

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_ROOT = Path(__file__).resolve().parents[2]


def _admin_headers(
    *,
    api_key: str | None = "secret-admin-16b",
    operator_id: str | None = "ops_contract",
    idempotency_key: str | None = None,
    trace_id: str = "trc_contract_16b",
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": trace_id}
    if api_key is not None:
        hdrs["X-Admin-Api-Key"] = api_key
    if operator_id is not None:
        hdrs["X-Operator-Id"] = operator_id
    if idempotency_key is not None:
        hdrs["X-Idempotency-Key"] = idempotency_key
    return hdrs


async def test_1_6b_11_status_codes_admin_auth_validation_logs_and_docker(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1.6b#11 (AT-PAY-15): 8 OrdersStatus, admin auth, D-032 422, logs, Docker."""
    secret_internal = "secret-internal-16b"
    secret_admin = "secret-admin-do-not-log-16b"
    secret_approval = "secret-approval-do-not-log-16b"
    secret_anon = "secret-anon-salt-do-not-log-16b"

    monkeypatch.setenv("INTERNAL_API_KEY", secret_internal)
    monkeypatch.setenv("ADMIN_API_KEY", secret_admin)
    monkeypatch.setenv("APPROVAL_TOKEN_SECRET", secret_approval)
    monkeypatch.setenv("ANONYMIZATION_SALT", secret_anon)

    # (a) Every one of the 8 OrdersStatus values maps to its documented HTTP status
    expected_error_map = {
        OrdersStatus.INSUFFICIENT_CREDITS: (InsufficientCreditsError(), 409),
        OrdersStatus.HOLD_ALREADY_ACTIVE: (HoldAlreadyActiveError(), 409),
        OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND: (HoldExpiredOrNotFoundError(), 404),
        OrdersStatus.DUPLICATE_CLAIM_OR_UTR: (DuplicateClaimOrUtrError(), 409),
        OrdersStatus.INVALID_INPUT: (InvalidInputError(), 400),
        OrdersStatus.PAYMENT_PROVIDER_UNAVAILABLE: (
            PaymentProviderUnavailableError(),
            503,
        ),
        OrdersStatus.SERVICE_DISABLED: (ServiceDisabledError(), 503),
    }
    assert len(OrdersStatus) == 8
    for status, (err, expected_http) in expected_error_map.items():
        assert err.domain_status == status
        assert err.http_status == expected_http

    settings = OrdersSettings(
        internal_api_key=secret_internal,
        admin_api_key=secret_admin,
        approval_token_secret=secret_approval,
        anonymization_salt=secret_anon,
        razorpay_mode="fake",
    )
    harness = build_test_harness(settings=settings)
    app = create_app(harness.container)

    captured_events: list[MutableMapping[str, Any]] = []
    with structlog.testing.capture_logs() as cap_struct:
        with caplog.at_level(logging.INFO):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # Success -> 200 OrdersEnvelope
                r_ok = await client.get(
                    "/v1/admin/config",
                    headers=_admin_headers(
                        api_key=secret_admin,
                        operator_id="ops_16b",
                        trace_id="trc_16b_ok",
                    ),
                )
                assert r_ok.status_code == 200
                body_ok = r_ok.json()
                assert body_ok["status"] == OrdersStatus.SUCCESS
                assert body_ok["trace_id"] == "trc_16b_ok"
                assert body_ok["schema_version"] == "1.0"

                # (b) Admin endpoints enforce X-Admin-Api-Key (401) & OperatorId (403)
                admin_endpoints: list[tuple[str, str, dict[str, Any] | None]] = [
                    ("GET", "/v1/admin/config", None),
                    ("GET", "/v1/admin/metrics", None),
                    (
                        "POST",
                        "/v1/admin/orders/ord_1/refund",
                        {"reason": "test refund"},
                    ),
                    (
                        "POST",
                        "/v1/admin/service-orders/srv_1/reverse",
                        {"reason": "test reverse"},
                    ),
                    (
                        "POST",
                        "/v1/admin/credits/adjust",
                        {
                            "user_id": "usr_1",
                            "credits_delta": 1,
                            "reason": "test adjust",
                        },
                    ),
                    ("POST", "/v1/admin/manual-claims/clm_1/approve", {}),
                ]

                for method, path, payload in admin_endpoints:
                    # Missing / wrong X-Admin-Api-Key -> 401
                    for bad_key in (None, "wrong-admin-key"):
                        r401 = await client.request(
                            method,
                            path,
                            headers=_admin_headers(
                                api_key=bad_key,
                                operator_id="ops_16b",
                                idempotency_key="idem-auth-check",
                                trace_id="trc_401",
                            ),
                            json=payload,
                        )
                        assert r401.status_code == 401, f"{method} {path} expected 401"
                        assert r401.json()["trace_id"] == "trc_401"

                    # Missing X-Operator-Id -> 403
                    r403 = await client.request(
                        method,
                        path,
                        headers=_admin_headers(
                            api_key=secret_admin,
                            operator_id=None,
                            idempotency_key="idem-auth-check",
                            trace_id="trc_403",
                        ),
                        json=payload,
                    )
                    assert r403.status_code == 403, f"{method} {path} expected 403"
                    assert r403.json()["trace_id"] == "trc_403"

                # Missing X-Idempotency-Key on refund/reverse/adjust -> 400 or 422
                for path, payload in (
                    ("/v1/admin/orders/ord_1/refund", {"reason": "r"}),
                    ("/v1/admin/service-orders/srv_1/reverse", {"reason": "r"}),
                    (
                        "/v1/admin/credits/adjust",
                        {"user_id": "usr_1", "credits_delta": 1, "reason": "r"},
                    ),
                ):
                    r_no_idem = await client.post(
                        path,
                        headers=_admin_headers(
                            api_key=secret_admin,
                            operator_id="ops_16b",
                            idempotency_key=None,
                            trace_id="trc_no_idem",
                        ),
                        json=payload,
                    )
                    assert r_no_idem.status_code in (400, 422)
                    assert r_no_idem.json()["status"] == OrdersStatus.INVALID_INPUT

                # (c) Invalid Pydantic payload -> 422 omitting raw input (D-032)
                r422 = await client.post(
                    "/v1/admin/credits/adjust",
                    headers=_admin_headers(
                        api_key=secret_admin,
                        operator_id="ops_16b",
                        idempotency_key="idem-422",
                        trace_id="trc_422",
                    ),
                    json={
                        "user_id": "",
                        "credits_delta": "not-an-int-secret-payload",
                        "reason": "",
                    },
                )
                assert r422.status_code == 422
                body_422 = r422.json()
                assert body_422["status"] == OrdersStatus.INVALID_INPUT
                assert "not-an-int-secret-payload" not in r422.text

        captured_events.extend(cap_struct)

    # (d) Structured logs contain service, trace_id, latency_ms, status; no secrets
    assert any(
        ev.get("service") == "orders-payments"
        and ev.get("trace_id") == "trc_16b_ok"
        and "latency_ms" in ev
        and "status" in ev
        for ev in captured_events
    ), f"Expected structured request log in {captured_events!r}"

    combined_logs = repr(captured_events) + "\n" + caplog.text
    for secret in (secret_admin, secret_approval, secret_anon):
        assert secret not in combined_logs

    # (e) Dockerfile & docker-compose.yml wiring
    dockerfile = SERVICE_ROOT / "Dockerfile"
    assert dockerfile.is_file(), "services/orders-payments/Dockerfile must exist"

    compose_path = REPO_ROOT / "docker-compose.yml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "orders-payments:" in compose_text
    assert "8006" in compose_text
    assert "db_orders" in compose_text
    assert "postgres" in compose_text
    assert "/readyz" in compose_text
