"""Contract tests for Task 1.5b hold HTTP endpoints, kill switch, auth & logs."""

from __future__ import annotations

import json
import logging
from collections.abc import MutableMapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import structlog
from orders_payments.adapters.db.fake_uow import build_test_harness
from orders_payments.domain.entities import (
    ActionType,
    CreditHold,
    CreditHoldStatus,
    CreditLot,
    GrantSourceType,
    OrdersStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UserWallet,
)
from orders_payments.main import create_app


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "conversation-brain",
    trace_id: str = "trc_contract_15b",
    turn_id: str | None = "trn_contract_15b",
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


async def test_1_5b_08_service_disabled_kill_switch_on_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.5b#08: service_enabled=false blocks reserve/heartbeat; commit/release 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    now = datetime.now(UTC)
    harness = build_test_harness()

    # Seed two active holds (h1 for commit, h2 for release)
    for idx, hid in enumerate(("hld_kill_1", "hld_kill_2"), start=1):
        uid = f"usr_01960000-0000-7000-8000-00000000080{idx}"
        sid = f"srv_kill_{idx}"
        lid = f"grt_kill_{idx}"
        harness.db.wallets[uid] = UserWallet(
            user_id=uid,
            available_credits=1,
            held_credits=1,
            welcome_granted=True,
        )
        harness.db.lots[lid] = CreditLot(
            id=lid,
            user_id=uid,
            source_type=GrantSourceType.PURCHASE,
            initial_credits=2,
            remaining_credits=1,
            expires_at=None,
            created_at=now - timedelta(days=1),
        )
        harness.db.service_orders[sid] = ServiceOrder(
            id=sid,
            user_id=uid,
            hold_id=hid,
            action_type=ActionType.DEEP_QUESTION.value,
            status=ServiceOrderStatus.HELD,
            original_credits=1,
            discount_credits=0,
            final_credits=1,
            created_at=now - timedelta(minutes=1),
            updated_at=now - timedelta(minutes=1),
        )
        harness.db.holds[hid] = CreditHold(
            id=hid,
            user_id=uid,
            service_order_id=sid,
            action_type=ActionType.DEEP_QUESTION.value,
            credits_held=1,
            lot_allocations_json=[{"lot_id": lid, "credits": 1}],
            status=CreditHoldStatus.ACTIVE,
            last_heartbeat_at=now - timedelta(seconds=30),
            expires_at=now + timedelta(minutes=14),
            created_at=now - timedelta(minutes=1),
            updated_at=now - timedelta(seconds=30),
        )

    # Disable service
    harness.db.config["service_enabled"] = False
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_res = await client.post(
            "/v1/holds",
            headers=_headers(idempotency_key="kill-res-1", trace_id="trc_kill_res"),
            json={
                "user_id": "usr_01960000-0000-7000-8000-000000000803",
                "action_type": "deep_question",
            },
        )
        assert r_res.status_code == 503
        assert r_res.json()["status"] == OrdersStatus.SERVICE_DISABLED

        r_hb = await client.post(
            "/v1/holds/hld_kill_1/heartbeat",
            headers=_headers(trace_id="trc_kill_hb"),
        )
        assert r_hb.status_code == 503
        assert r_hb.json()["status"] == OrdersStatus.SERVICE_DISABLED

        r_com = await client.post(
            "/v1/holds/hld_kill_1/commit",
            headers=_headers(idempotency_key="kill-com-1", trace_id="trc_kill_com"),
        )
        assert r_com.status_code == 200
        b_com = r_com.json()
        assert b_com["status"] == OrdersStatus.SUCCESS
        assert b_com["data"]["status"] == CreditHoldStatus.COMMITTED.value

        r_rel = await client.post(
            "/v1/holds/hld_kill_2/release",
            headers=_headers(idempotency_key="kill-rel-2", trace_id="trc_kill_rel"),
            json={"reason": "service_shutdown"},
        )
        assert r_rel.status_code == 200
        b_rel = r_rel.json()
        assert b_rel["status"] == OrdersStatus.SUCCESS
        assert b_rel["data"]["status"] == CreditHoldStatus.RELEASED.value


async def test_1_5b_11_holds_auth_validation_insufficient_credits_and_structured_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1.5b#11: Auth (401/403), 422 no input echo, 409 credits & structlog."""
    secret_internal = "super-secret-internal-key-15b"
    secret_admin = "super-secret-admin-key-15b"
    monkeypatch.setenv("INTERNAL_API_KEY", secret_internal)
    monkeypatch.setenv("ADMIN_API_KEY", secret_admin)

    now = datetime.now(UTC)
    harness = build_test_harness()
    harness.container.settings.internal_api_key = secret_internal
    harness.container.settings.admin_api_key = secret_admin

    user_zero = "usr_01960000-0000-7000-8000-000000001100"
    harness.db.wallets[user_zero] = UserWallet(
        user_id=user_zero,
        available_credits=0,
        held_credits=0,
        welcome_granted=True,
    )
    user_rich = "usr_01960000-0000-7000-8000-000000001101"
    harness.db.wallets[user_rich] = UserWallet(
        user_id=user_rich,
        available_credits=3,
        held_credits=0,
        welcome_granted=True,
    )
    harness.db.lots["grt_rich_11"] = CreditLot(
        id="grt_rich_11",
        user_id=user_rich,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=3,
        remaining_credits=3,
        expires_at=None,
        created_at=now - timedelta(days=1),
    )

    app = create_app(harness.container)

    captured_events: list[MutableMapping[str, Any]] = []
    with structlog.testing.capture_logs() as cap_struct:
        with caplog.at_level(logging.INFO):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # (a) Missing / wrong X-Internal-Api-Key -> 401
                for bad_key in (None, "wrong-key"):
                    r401 = await client.post(
                        "/v1/holds",
                        headers=_headers(
                            api_key=bad_key,
                            idempotency_key="k401",
                            trace_id="trc_h401",
                        ),
                        json={"user_id": user_zero, "action_type": "deep_question"},
                    )
                    assert r401.status_code == 401
                    assert r401.json()["trace_id"] == "trc_h401"

                # (b) Missing X-Caller-Service -> 403
                r403 = await client.post(
                    "/v1/holds",
                    headers=_headers(
                        api_key=secret_internal,
                        caller=None,
                        idempotency_key="k403",
                        trace_id="trc_h403",
                    ),
                    json={"user_id": user_zero, "action_type": "deep_question"},
                )
                assert r403.status_code == 403
                assert r403.json()["trace_id"] == "trc_h403"

                # (c) Missing/blank X-Idempotency-Key on hold mutations -> 422
                for path, payload in (
                    (
                        "/v1/holds",
                        {"user_id": user_zero, "action_type": "deep_question"},
                    ),
                    ("/v1/holds/hld_any/commit", None),
                    ("/v1/holds/hld_any/release", {}),
                ):
                    for bad_idem in (None, "   "):
                        r_idem = await client.post(
                            path,
                            headers=_headers(
                                api_key=secret_internal,
                                idempotency_key=bad_idem,
                                trace_id="trc_hidem",
                            ),
                            json=payload,
                        )
                        assert r_idem.status_code == 422
                        b_idem = r_idem.json()
                        assert b_idem["status"] == OrdersStatus.INVALID_INPUT
                        assert b_idem["trace_id"] == "trc_hidem"
                        for err_item in b_idem["error"]["details"]["errors"]:
                            assert "input" not in err_item

                # (d) Invalid action_type="post_confirm_edit" on /v1/holds -> 422
                r_bad_act = await client.post(
                    "/v1/holds",
                    headers=_headers(
                        api_key=secret_internal,
                        idempotency_key="k_bad_act",
                        trace_id="trc_hbadact",
                    ),
                    json={"user_id": user_zero, "action_type": "post_confirm_edit"},
                )
                assert r_bad_act.status_code == 422
                assert r_bad_act.json()["status"] == OrdersStatus.INVALID_INPUT
                assert "post_confirm_edit" not in r_bad_act.text

                # (e) Valid /v1/holds for 0-credit user -> 409 + trace_id
                r_409 = await client.post(
                    "/v1/holds",
                    headers=_headers(
                        api_key=secret_internal,
                        idempotency_key="k_insuff",
                        trace_id="trc_h409",
                        turn_id="trn_h409",
                    ),
                    json={"user_id": user_zero, "action_type": "deep_question"},
                )
                assert r_409.status_code == 409
                b_409 = r_409.json()
                assert b_409["status"] == OrdersStatus.INSUFFICIENT_CREDITS
                assert b_409["trace_id"] == "trc_h409"

                # Also reserve a hold for user_rich so hold_id is logged on success
                r_ok = await client.post(
                    "/v1/holds",
                    headers=_headers(
                        api_key=secret_internal,
                        idempotency_key="k_rich_log",
                        trace_id="trc_hlog",
                        turn_id="trn_hlog",
                    ),
                    json={"user_id": user_rich, "action_type": "deep_question"},
                )
                assert r_ok.status_code == 200
                hold_id = r_ok.json()["data"]["hold_id"]

        captured_events.extend(cap_struct)

    combined_log_text = json.dumps(captured_events, default=str) + "\n" + caplog.text
    for secret in (secret_internal, secret_admin):
        assert secret not in combined_log_text

    matching = [
        ev
        for ev in captured_events
        if ev.get("trace_id") == "trc_hlog"
        and ev.get("turn_id") == "trn_hlog"
        and ev.get("user_id") == user_rich
        and ev.get("hold_id") == hold_id
        and "latency_ms" in ev
        and "status" in ev
    ]
    assert matching, f"Expected structured hold log entry, got: {captured_events}"
    assert any(ev.get("service") == "orders-payments" for ev in matching)
