"""E2E Flow 3: Razorpay webhook & Manual UPI approval (e2e#3a, e2e#3b)."""

from __future__ import annotations

import json

import httpx
import pytest

from .conftest import (
    E2EConfig,
    admin_headers,
    build_razorpay_payment_link_paid_payload,
    connect_db,
    internal_headers,
    sign_razorpay_webhook,
    unique_id,
    unique_wa_id,
    wait_for,
)

pytestmark = pytest.mark.asyncio


async def test_e2e_3a_paywall_razorpay_webhook_and_paid_reading_hold(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#3a: eligible=false -> payments/start -> webhook -> credits granted."""
    user_id = unique_id("usr")
    wa_id = unique_wa_id()

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        await brain_conn.execute(
            """
            INSERT INTO user_accounts (
                user_id, channel, channel_user_id, consent_status,
                created_at, updated_at
            )
            VALUES ($1, 'whatsapp', $2, 'accepted', now(), now())
            """,
            user_id,
            wa_id,
        )
    finally:
        await brain_conn.close()

    ent_init = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/entitlements/check",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert ent_init.status_code == 200, ent_init.text

    h1 = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert h1.status_code == 200, h1.text
    hold_id = h1.json()["data"]["hold_id"]

    c1 = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds/{hold_id}/commit",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
    )
    assert c1.status_code == 200, c1.text

    ent_zero = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/entitlements/check",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert ent_zero.status_code == 200, ent_zero.text
    assert ent_zero.json()["data"]["eligible"] is False

    pay = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/payments/start",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"user_id": user_id, "pack_id": "pack_3_questions", "channel": "whatsapp"},
    )
    assert pay.status_code == 200, pay.text
    order_id: str = pay.json()["data"]["order_id"]

    op_conn = await connect_db(e2e_config, "db_orders")
    try:
        order_row = await op_conn.fetchrow(
            "SELECT reference_code, provider_link_id, final_amount_minor "
            "FROM payment_orders WHERE id = $1",
            order_id,
        )
        assert order_row is not None
    finally:
        await op_conn.close()

    wh_payload = build_razorpay_payment_link_paid_payload(
        event_id=unique_id("evt_rp"),
        payment_id=unique_id("pay_rp"),
        provider_link_id=order_row["provider_link_id"] or unique_id("plink"),
        reference_code=order_row["reference_code"],
        amount_minor=int(order_row["final_amount_minor"]),
    )
    raw = json.dumps(wh_payload, separators=(",", ":")).encode("utf-8")
    sig = sign_razorpay_webhook(raw, e2e_config.razorpay_webhook_secret)
    wh_resp = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/webhooks/razorpay",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": sig,
        },
    )
    assert wh_resp.status_code == 200, wh_resp.text

    async def _credits_granted() -> bool:
        hist = await http_client.get(
            f"{e2e_config.orders_payments_url}/v1/users/{user_id}/balance-history",
            headers=internal_headers(e2e_config, caller="conversation-brain"),
        )
        if hist.status_code != 200:
            return False
        wallet = hist.json()["data"]["wallet"]
        return int(wallet["available_credits"]) >= 3

    await wait_for(
        _credits_granted,
        timeout_s=30.0,
        interval_s=0.5,
        description="Razorpay webhook credits granted atomically",
    )

    async def _payment_confirmed_delivered() -> bool:
        conn = await connect_db(e2e_config, "db_orders")
        try:
            status = await conn.fetchval(
                "SELECT status FROM callback_outbox "
                "WHERE event_type = 'payment.confirmed' "
                "AND payload_json->>'order_id' = $1 "
                "ORDER BY created_at DESC LIMIT 1",
                order_id,
            )
            return bool(status == "DELIVERED")
        finally:
            await conn.close()

    await wait_for(
        _payment_confirmed_delivered,
        timeout_s=30.0,
        interval_s=0.5,
        description="payment.confirmed callback delivered to conversation-brain",
    )

    h2 = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert h2.status_code == 200, h2.text
    hold2_id = h2.json()["data"]["hold_id"]
    c2 = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds/{hold2_id}/commit",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
    )
    assert c2.status_code == 200, c2.text


async def test_e2e_3b_manual_upi_utr_approval_and_cross_user_duplicate(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#3b: UTR claim -> approve -> credits; cross-user dup UTR -> 409."""
    user_a = unique_id("usr")
    user_b = unique_id("usr")
    wa_a = unique_wa_id()
    utr = f"426812{unique_id('')[-8:].upper()}"[:14]

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        await brain_conn.execute(
            """
            INSERT INTO user_accounts (
                user_id, channel, channel_user_id, consent_status,
                created_at, updated_at
            )
            VALUES ($1, 'whatsapp', $2, 'accepted', now(), now())
            """,
            user_a,
            wa_a,
        )
    finally:
        await brain_conn.close()

    cfg_get = await http_client.get(
        f"{e2e_config.orders_payments_url}/v1/admin/config",
        headers=admin_headers(e2e_config),
    )
    assert cfg_get.status_code == 200, cfg_get.text
    previous_mode = str(cfg_get.json()["data"].get("active_payment_mode", "razorpay"))

    cfg_patch = await http_client.patch(
        f"{e2e_config.orders_payments_url}/v1/admin/config",
        headers=admin_headers(e2e_config),
        json={"active_payment_mode": "manual_upi"},
    )
    assert cfg_patch.status_code == 200, cfg_patch.text

    try:
        start_a = await http_client.post(
            f"{e2e_config.orders_payments_url}/v1/payments/start",
            headers=internal_headers(e2e_config, caller="conversation-brain"),
            json={
                "user_id": user_a,
                "pack_id": "pack_1_question",
                "channel": "whatsapp",
            },
        )
        assert start_a.status_code == 200, start_a.text
        order_a = start_a.json()["data"]["order_id"]

        claim_a = await http_client.post(
            f"{e2e_config.orders_payments_url}/v1/manual-claims",
            headers=internal_headers(e2e_config, caller="conversation-brain"),
            json={"user_id": user_a, "utr": utr, "order_id": order_a},
        )
        assert claim_a.status_code == 200, claim_a.text
        claim_id: str = claim_a.json()["data"]["claim_id"]

        dup_b = await http_client.post(
            f"{e2e_config.orders_payments_url}/v1/manual-claims",
            headers=internal_headers(e2e_config, caller="conversation-brain"),
            json={"user_id": user_b, "utr": utr},
        )
        assert dup_b.status_code == 409, (
            f"Expected 409 on cross-user duplicate UTR, got {dup_b.status_code}"
        )

        approve = await http_client.post(
            f"{e2e_config.orders_payments_url}"
            f"/v1/admin/manual-claims/{claim_id}/approve",
            headers=admin_headers(e2e_config),
            json={"note": "e2e verified"},
        )
        assert approve.status_code == 200, approve.text

        op_conn = await connect_db(e2e_config, "db_orders")
        try:
            order_status = await op_conn.fetchval(
                "SELECT status FROM payment_orders WHERE id = $1",
                order_a,
            )
            claim_status = await op_conn.fetchval(
                "SELECT status FROM manual_payment_claims WHERE id = $1",
                claim_id,
            )
            assert order_status == "PAID"
            assert claim_status == "APPROVED"
        finally:
            await op_conn.close()

        async def _manual_callback_delivered() -> bool:
            conn = await connect_db(e2e_config, "db_orders")
            try:
                row = await conn.fetchrow(
                    "SELECT status, payload_json->>'verification_source' "
                    "AS vsrc FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed' "
                    "AND payload_json->>'order_id' = $1 "
                    "ORDER BY created_at DESC LIMIT 1",
                    order_a,
                )
                return (
                    row is not None
                    and row["status"] == "DELIVERED"
                    and row["vsrc"] == "manual_admin"
                )
            finally:
                await conn.close()

        await wait_for(
            _manual_callback_delivered,
            timeout_s=30.0,
            interval_s=0.5,
            description="manual_admin payment.confirmed callback delivered",
        )
    finally:
        restore = await http_client.patch(
            f"{e2e_config.orders_payments_url}/v1/admin/config",
            headers=admin_headers(e2e_config),
            json={"active_payment_mode": previous_mode},
        )
        assert restore.status_code == 200, restore.text
