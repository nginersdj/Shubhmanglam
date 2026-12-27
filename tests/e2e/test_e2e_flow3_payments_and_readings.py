"""E2E Flow 3: Razorpay webhook & Manual UPI approval (e2e#3a, e2e#3b)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from .conftest import (
    E2EConfig,
    admin_headers,
    build_razorpay_payment_link_paid_payload,
    build_whatsapp_text_message,
    build_whatsapp_webhook_payload,
    connect_db,
    internal_headers,
    post_whatsapp_webhook,
    sign_razorpay_webhook,
    unique_id,
    unique_wa_id,
    wait_for,
)

pytestmark = pytest.mark.asyncio


async def _open_whatsapp_window(
    http_client: httpx.AsyncClient,
    cfg: E2EConfig,
    wa_id: str,
) -> None:
    """Allowlist user and send inbound WhatsApp message to open 24h session."""
    allow = await http_client.post(
        f"{cfg.messaging_gateway_url}/v1/admin/allowlist",
        headers=admin_headers(cfg),
        json={
            "action": "add",
            "channel": "whatsapp",
            "channel_user_id": wa_id,
            "note": "e2e-flow3",
        },
    )
    assert allow.status_code in (200, 201), allow.text
    wh = await post_whatsapp_webhook(
        http_client,
        cfg,
        build_whatsapp_webhook_payload(
            wa_id, [build_whatsapp_text_message(wa_id, unique_id("wamid"), "Namaste")]
        ),
    )
    assert wh.status_code == 200, wh.text

    async def _window_open() -> bool:
        gw = await connect_db(cfg, "db_gateway")
        try:
            cnt = await gw.fetchval(
                "SELECT count(*) FROM channel_session_states "
                "WHERE channel = 'whatsapp' AND channel_user_id = $1",
                wa_id,
            )
            return int(cnt or 0) >= 1
        finally:
            await gw.close()

    await wait_for(
        _window_open,
        timeout_s=20.0,
        interval_s=0.5,
        description="WhatsApp 24h session opened",
    )


async def test_e2e_3a_paywall_razorpay_webhook_and_paid_reading_hold(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#3a (fix1-6): reachable payment.confirmed, LLM reading & TTS."""
    started_at = datetime.now(UTC)
    user_id = unique_id("usr")
    wa_id = unique_wa_id()
    await _open_whatsapp_window(http_client, e2e_config, wa_id)

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        await brain_conn.execute(
            """
            INSERT INTO user_accounts (
                user_id, channel, channel_user_id, consent_status,
                created_at, updated_at
            )
            VALUES ($1, 'whatsapp', $2, 'accepted', now(), now())
            ON CONFLICT (channel, channel_user_id) DO UPDATE
            SET user_id = EXCLUDED.user_id,
                consent_status = 'accepted',
                updated_at = now()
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

    gw_before = await connect_db(e2e_config, "db_gateway")
    try:
        outbound_before = int(
            await gw_before.fetchval(
                "SELECT count(*) FROM outbound_messages "
                "WHERE channel_user_id = $1 AND status = 'Accepted'",
                wa_id,
            )
            or 0
        )
    finally:
        await gw_before.close()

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

    async def _credits_and_reachable_confirmation() -> bool:
        hist = await http_client.get(
            f"{e2e_config.orders_payments_url}/v1/users/{user_id}/balance-history",
            headers=internal_headers(e2e_config, caller="conversation-brain"),
        )
        if hist.status_code != 200:
            return False
        if int(hist.json()["data"]["wallet"]["available_credits"]) < 3:
            return False

        op_c = await connect_db(e2e_config, "db_orders")
        gw_c = await connect_db(e2e_config, "db_gateway")
        try:
            cb_status = await op_c.fetchval(
                "SELECT status FROM callback_outbox "
                "WHERE event_type = 'payment.confirmed' "
                "AND payload_json->>'order_id' = $1 "
                "ORDER BY created_at DESC LIMIT 1",
                order_id,
            )
            outbound_after = int(
                await gw_c.fetchval(
                    "SELECT count(*) FROM outbound_messages "
                    "WHERE channel_user_id = $1 AND status = 'Accepted'",
                    wa_id,
                )
                or 0
            )
            return cb_status == "DELIVERED" and outbound_after > outbound_before
        finally:
            await op_c.close()
            await gw_c.close()

    await wait_for(
        _credits_and_reachable_confirmation,
        timeout_s=35.0,
        interval_s=0.5,
        description="Razorpay credits granted & reachable payment.confirmed reply sent",
    )

    # Verify paid reading generation + heartbeat + voice-speech TTS + commit.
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

    hb = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds/{hold2_id}/heartbeat",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
    )
    assert hb.status_code == 200, hb.text

    llm_resp = await http_client.post(
        f"{e2e_config.llm_url}/v1/generate",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            turn_id=unique_id("trn"),
        ),
        json={
            "task_type": "paid_reading",
            "instructions": "Give a warm concise Vedic astrology reading.",
            "inputs": [{"role": "user", "content": "Career guidance please."}],
            "execution_mode": "Live",
            "expected_output_format": "plain_text",
        },
    )
    assert llm_resp.status_code == 200, llm_resp.text
    reading_text = llm_resp.json()["data"]["result_text"]
    assert reading_text

    tts_resp = await http_client.post(
        f"{e2e_config.voice_speech_url}/v1/tts",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            turn_id=unique_id("trn"),
        ),
        json={"text": reading_text, "language": "hinglish", "priority": "paid"},
    )
    assert tts_resp.status_code == 200, tts_resp.text
    assert tts_resp.json()["data"]["audio_media_id"]

    c2 = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds/{hold2_id}/commit",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
    )
    assert c2.status_code == 200, c2.text

    llm_conn = await connect_db(e2e_config, "db_llm")
    vs_conn = await connect_db(e2e_config, "db_voice")
    try:
        paid_llm_cnt = await llm_conn.fetchval(
            "SELECT count(*) FROM llm_usage_logs "
            "WHERE task_type = 'paid_reading' AND status = 'Success' "
            "AND created_at >= $1",
            started_at,
        )
        tts_cnt = await vs_conn.fetchval(
            "SELECT count(*) FROM voice_usage_logs "
            "WHERE operation = 'tts' AND status = 'Success' "
            "AND created_at >= $1",
            started_at,
        )
        assert int(paid_llm_cnt or 0) >= 1
        assert int(tts_cnt or 0) >= 1
    finally:
        await llm_conn.close()
        await vs_conn.close()


async def test_e2e_3b_manual_upi_utr_approval_and_cross_user_duplicate(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#3b (fix1-7): UTR claim -> dup 409 -> approve -> reachable reply."""
    user_a = unique_id("usr")
    user_b = unique_id("usr")
    wa_a = unique_wa_id()
    utr = f"426812{unique_id('')[-8:].upper()}"[:14]

    await _open_whatsapp_window(http_client, e2e_config, wa_a)

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        await brain_conn.execute(
            """
            INSERT INTO user_accounts (
                user_id, channel, channel_user_id, consent_status,
                created_at, updated_at
            )
            VALUES ($1, 'whatsapp', $2, 'accepted', now(), now())
            ON CONFLICT (channel, channel_user_id) DO UPDATE
            SET user_id = EXCLUDED.user_id,
                consent_status = 'accepted',
                updated_at = now()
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

        gw_before = await connect_db(e2e_config, "db_gateway")
        try:
            outbound_before = int(
                await gw_before.fetchval(
                    "SELECT count(*) FROM outbound_messages "
                    "WHERE channel_user_id = $1 AND status = 'Accepted'",
                    wa_a,
                )
                or 0
            )
        finally:
            await gw_before.close()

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

        async def _manual_callback_delivered_reachable() -> bool:
            op_c = await connect_db(e2e_config, "db_orders")
            gw_c = await connect_db(e2e_config, "db_gateway")
            try:
                row = await op_c.fetchrow(
                    "SELECT status, payload_json->>'verification_source' "
                    "AS vsrc FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed' "
                    "AND payload_json->>'order_id' = $1 "
                    "ORDER BY created_at DESC LIMIT 1",
                    order_a,
                )
                outbound_after = int(
                    await gw_c.fetchval(
                        "SELECT count(*) FROM outbound_messages "
                        "WHERE channel_user_id = $1 AND status = 'Accepted'",
                        wa_a,
                    )
                    or 0
                )
                return (
                    row is not None
                    and row["status"] == "DELIVERED"
                    and row["vsrc"] == "manual_admin"
                    and outbound_after > outbound_before
                )
            finally:
                await op_c.close()
                await gw_c.close()

        await wait_for(
            _manual_callback_delivered_reachable,
            timeout_s=35.0,
            interval_s=0.5,
            description=(
                "manual_admin payment.confirmed delivered & reachable reply sent"
            ),
        )
    finally:
        restore = await http_client.patch(
            f"{e2e_config.orders_payments_url}/v1/admin/config",
            headers=admin_headers(e2e_config),
            json={"active_payment_mode": previous_mode},
        )
        assert restore.status_code == 200, restore.text
