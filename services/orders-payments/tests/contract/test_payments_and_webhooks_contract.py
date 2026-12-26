"""Contract tests for Task 1.6a /v1/payments/start & /v1/webhooks/razorpay."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import MutableMapping
from typing import Any

import httpx
import pytest
import structlog
from orders_payments.adapters.db.fake_uow import build_test_harness
from orders_payments.domain.entities import OrdersStatus
from orders_payments.main import create_app
from orders_payments.settings import OrdersSettings


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "conversation-brain",
    trace_id: str = "trc_contract_16a",
    turn_id: str | None = "trn_contract_16a",
) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-Trace-Id": trace_id}
    if turn_id is not None:
        hdrs["X-Turn-Id"] = turn_id
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    return hdrs


def _sign(secret: str, raw_body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


async def test_1_6a_08_payments_start_and_webhook_auth_validation_kill_switch_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1.6a#08: Auth, 400/422/503 envelopes, public webhook HMAC, no secret leaks."""
    secret_internal = "secret-internal-16a"
    secret_rzp_key = "rzp-key-secret-do-not-log-16a"
    secret_rzp_webhook = "rzp-webhook-secret-do-not-log-16a"

    monkeypatch.setenv("INTERNAL_API_KEY", secret_internal)
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", secret_rzp_key)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", secret_rzp_webhook)

    settings = OrdersSettings(
        internal_api_key=secret_internal,
        admin_api_key="secret-admin-16a",
        approval_token_secret="secret-approval-16a",
        anonymization_salt="secret-anon-16a",
        razorpay_mode="fake",
        razorpay_key_id="rzp_test_16a",
        razorpay_key_secret=secret_rzp_key,
        razorpay_webhook_secret=secret_rzp_webhook,
    )
    harness = build_test_harness(settings=settings)
    harness.db.catalog["pack_10_questions"].is_active = False
    app = create_app(harness.container)

    captured_events: list[MutableMapping[str, Any]] = []
    with structlog.testing.capture_logs() as cap_struct:
        with caplog.at_level(logging.INFO):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # (a.1) Missing / wrong X-Internal-Api-Key -> 401
                for bad_key in (None, "wrong-key"):
                    r401 = await client.post(
                        "/v1/payments/start",
                        headers=_headers(api_key=bad_key, trace_id="trc_p401"),
                        json={
                            "user_id": "usr_01960000-0000-7000-8000-000000001608",
                            "pack_id": "pack_3_questions",
                        },
                    )
                    assert r401.status_code == 401
                    assert r401.json()["trace_id"] == "trc_p401"

                # (a.2) Missing X-Caller-Service -> 403
                r403 = await client.post(
                    "/v1/payments/start",
                    headers=_headers(
                        api_key=secret_internal, caller=None, trace_id="trc_p403"
                    ),
                    json={
                        "user_id": "usr_01960000-0000-7000-8000-000000001608",
                        "pack_id": "pack_3_questions",
                    },
                )
                assert r403.status_code == 403
                assert r403.json()["trace_id"] == "trc_p403"

                # (a.3) Unknown/inactive pack_id or billable_action -> 400 Invalid Input
                for bad_pack in (
                    "pack_does_not_exist",
                    "pack_10_questions",
                    "deep_question",
                ):
                    r400 = await client.post(
                        "/v1/payments/start",
                        headers=_headers(api_key=secret_internal, trace_id="trc_p400"),
                        json={
                            "user_id": "usr_01960000-0000-7000-8000-000000001608",
                            "pack_id": bad_pack,
                        },
                    )
                    assert r400.status_code == 400
                    assert r400.json()["status"] == OrdersStatus.INVALID_INPUT

                # (a.4) Empty user_id -> 422 Invalid Input, omitting raw input (D-032)
                r422 = await client.post(
                    "/v1/payments/start",
                    headers=_headers(api_key=secret_internal, trace_id="trc_p422"),
                    json={"user_id": "", "pack_id": "pack_3_questions"},
                )
                assert r422.status_code == 422
                b422 = r422.json()
                assert b422["status"] == OrdersStatus.INVALID_INPUT
                for err_item in b422["error"]["details"]["errors"]:
                    assert "input" not in err_item

                # (a.5) Happy path POST /v1/payments/start -> 200 + structured log
                r_ok = await client.post(
                    "/v1/payments/start",
                    headers=_headers(
                        api_key=secret_internal,
                        trace_id="trc_p_ok",
                        turn_id="trn_p_ok",
                    ),
                    json={
                        "user_id": "usr_01960000-0000-7000-8000-000000001608",
                        "pack_id": "pack_3_questions",
                        "channel": "whatsapp",
                    },
                )
                assert r_ok.status_code == 200
                b_ok = r_ok.json()
                assert b_ok["status"] == OrdersStatus.SUCCESS
                assert b_ok["trace_id"] == "trc_p_ok"
                order_id = b_ok["data"]["order_id"]

                # (a.6) service_enabled=false -> 503 Service Disabled
                harness.db.config["service_enabled"] = False
                r503 = await client.post(
                    "/v1/payments/start",
                    headers=_headers(api_key=secret_internal, trace_id="trc_p503"),
                    json={
                        "user_id": "usr_01960000-0000-7000-8000-000000001608",
                        "pack_id": "pack_3_questions",
                    },
                )
                assert r503.status_code == 503
                assert r503.json()["status"] == OrdersStatus.SERVICE_DISABLED
                harness.db.config["service_enabled"] = True

                # (b) Public POST /v1/webhooks/razorpay (no X-Internal-Api-Key)
                wh_body = json.dumps(
                    {
                        "event": "refund.created",
                        "payload": {"refund": {"entity": {"id": "rfnd_contract"}}},
                    }
                ).encode("utf-8")

                # Missing signature -> 401, no webhook_jobs row
                r_wh_missing = await client.post(
                    "/v1/webhooks/razorpay",
                    content=wh_body,
                    headers={"Content-Type": "application/json"},
                )
                assert r_wh_missing.status_code == 401
                assert len(harness.db.webhook_jobs) == 0

                # Wrong signature -> 401, no webhook_jobs row
                r_wh_bad = await client.post(
                    "/v1/webhooks/razorpay",
                    content=wh_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Razorpay-Signature": "deadbeef" * 8,
                    },
                )
                assert r_wh_bad.status_code == 401
                assert len(harness.db.webhook_jobs) == 0

                # Valid HMAC signature -> 200 {"accepted": true}
                r_wh_ok = await client.post(
                    "/v1/webhooks/razorpay",
                    content=wh_body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Razorpay-Signature": _sign(secret_rzp_webhook, wh_body),
                        "X-Razorpay-Event-Id": "evt_contract_ok",
                    },
                )
                assert r_wh_ok.status_code == 200
                assert r_wh_ok.json() == {"accepted": True}

        captured_events.extend(cap_struct)

    combined_logs = json.dumps(captured_events, default=str) + "\n" + caplog.text
    for secret in (secret_internal, secret_rzp_key, secret_rzp_webhook):
        assert secret not in combined_logs

    matching = [
        ev
        for ev in captured_events
        if ev.get("service") == "orders-payments"
        and ev.get("trace_id") == "trc_p_ok"
        and ev.get("order_id") == order_id
        and "latency_ms" in ev
        and "status" in ev
    ]
    assert matching, f"Expected structured payment log entry, got: {captured_events}"
