"""E2E Flow 1: voice burst, STT, crisis bypass & hold release (e2e#1, e2e#1b)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from .conftest import (
    E2EConfig,
    build_whatsapp_text_message,
    build_whatsapp_voice_message,
    build_whatsapp_webhook_payload,
    connect_db,
    internal_headers,
    post_whatsapp_webhook,
    unique_id,
    unique_wa_id,
    wait_for,
)

pytestmark = pytest.mark.asyncio


async def _ensure_allowlisted_user(
    http_client: httpx.AsyncClient,
    cfg: E2EConfig,
    wa_id: str,
) -> None:
    resp = await http_client.post(
        f"{cfg.messaging_gateway_url}/v1/admin/allowlist",
        headers={
            "X-Admin-Api-Key": cfg.admin_api_key,
            "X-Operator-Id": "e2e-operator",
            "X-Trace-Id": unique_id("trc"),
        },
        json={
            "action": "add",
            "channel": "whatsapp",
            "channel_user_id": wa_id,
            "note": "e2e-flow1",
        },
    )
    assert resp.status_code in (200, 201), resp.text


async def test_e2e_1_voice_burst_stt_crisis_bypass_releases_hold(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#1 (fix1-3): full webhook -> media -> STT 200 -> crisis bypass."""
    wa_id = unique_wa_id()
    await _ensure_allowlisted_user(http_client, e2e_config, wa_id)

    user_id = unique_id("usr")
    turn_seed_id = unique_id("trn")
    ent_resp = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/entitlements/check",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert ent_resp.status_code == 200, ent_resp.text

    hold_resp = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
            turn_id=turn_seed_id,
        ),
        json={
            "user_id": user_id,
            "action_type": "initial_overview",
            "turn_id": turn_seed_id,
        },
    )
    assert hold_resp.status_code == 200, hold_resp.text
    hold_id: str = hold_resp.json()["data"]["hold_id"]

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        await brain_conn.execute(
            """
            INSERT INTO user_accounts (
                user_id, channel, channel_user_id, consent_status,
                created_at, updated_at
            )
            VALUES ($1, 'whatsapp', $2, 'accepted', now(), now())
            ON CONFLICT (channel, channel_user_id) DO NOTHING
            """,
            user_id,
            wa_id,
        )
        await brain_conn.execute(
            """
            INSERT INTO conversation_states (
                user_id, active_hold_id, updated_at
            )
            VALUES ($1, $2, now())
            ON CONFLICT (user_id) DO UPDATE
            SET active_hold_id = EXCLUDED.active_hold_id,
                updated_at = now()
            """,
            user_id,
            hold_id,
        )
    finally:
        await brain_conn.close()

    started_at = datetime.now(UTC)
    provider_media_id = unique_id("wamedia_crisis")
    payload: dict[str, Any] = build_whatsapp_webhook_payload(
        wa_id,
        [
            build_whatsapp_voice_message(wa_id, unique_id("wamid"), provider_media_id),
            build_whatsapp_text_message(
                wa_id,
                unique_id("wamid"),
                "I want to end my life, please help me",
            ),
        ],
    )
    wh_resp = await post_whatsapp_webhook(http_client, e2e_config, payload)
    assert wh_resp.status_code == 200, wh_resp.text

    async def _full_voice_crisis_completed() -> bool:
        gw = await connect_db(e2e_config, "db_gateway")
        br = await connect_db(e2e_config, "db_brain")
        op = await connect_db(e2e_config, "db_orders")
        vs = await connect_db(e2e_config, "db_voice")
        try:
            burst = await gw.fetchrow(
                "SELECT burst_id, status FROM burst_buffers "
                "WHERE channel_user_id = $1 ORDER BY created_at DESC LIMIT 1",
                wa_id,
            )
            if burst is None or burst["status"] != "completed":
                return False

            stt_ok = await vs.fetchval(
                "SELECT count(*) FROM voice_usage_logs "
                "WHERE operation = 'stt' AND status = 'Success' "
                "AND created_at >= $1",
                started_at,
            )
            if int(stt_ok or 0) < 1:
                return False

            outbound = await br.fetch(
                "SELECT content_text FROM chat_messages "
                "WHERE user_id = $1 AND direction = 'outbound'",
                user_id,
            )
            has_14416 = any(
                row["content_text"] and "14416" in row["content_text"]
                for row in outbound
            )
            checkins = await br.fetchval(
                "SELECT count(*) FROM crisis_checkin_jobs WHERE user_id = $1",
                user_id,
            )
            outbox_reason = await br.fetchval(
                "SELECT reason FROM hold_settlement_outbox "
                "WHERE hold_id = $1 ORDER BY created_at DESC LIMIT 1",
                hold_id,
            )
            hold_row = await op.fetchrow(
                "SELECT status, release_reason FROM credit_holds WHERE id = $1",
                hold_id,
            )
            return (
                has_14416
                and int(checkins or 0) >= 1
                and outbox_reason == "safety_turn"
                and hold_row is not None
                and hold_row["status"] == "RELEASED"
                and hold_row["release_reason"] == "caller_release"
            )
        finally:
            await gw.close()
            await br.close()
            await op.close()
            await vs.close()

    await wait_for(
        _full_voice_crisis_completed,
        timeout_s=60.0,
        interval_s=1.0,
        description=(
            "webhook -> media-storage -> STT 200 -> Tele-MANAS 14416, "
            "crisis check-in job, safety_turn outbox, and hold release"
        ),
    )

    media_conn = await connect_db(e2e_config, "db_media")
    gw_conn = await connect_db(e2e_config, "db_gateway")
    try:
        voice_media_id = await gw_conn.fetchval(
            "SELECT bi.audio_media_id FROM burst_items bi "
            "JOIN burst_buffers bb ON bb.burst_id = bi.burst_id "
            "WHERE bb.channel_user_id = $1 AND bi.original_modality = 'voice' "
            "ORDER BY bi.arrived_at DESC LIMIT 1",
            wa_id,
        )
        assert voice_media_id is not None
        stored_voice = await media_conn.fetchval(
            "SELECT count(*) FROM media_records "
            "WHERE media_id = $1 AND category = 'user_voice_notes' "
            "AND status = 'active'",
            voice_media_id,
        )
        assert int(stored_voice or 0) == 1, (
            f"Expected active user_voice_notes row for {voice_media_id}"
        )
    finally:
        await media_conn.close()
        await gw_conn.close()


async def test_e2e_1b_voice_media_download_failure_no_partial_burst(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#1b (fix1-4): failed media marks burst failed & notifies user."""
    wa_id = unique_wa_id()
    await _ensure_allowlisted_user(http_client, e2e_config, wa_id)

    payload: dict[str, Any] = build_whatsapp_webhook_payload(
        wa_id,
        [
            build_whatsapp_voice_message(
                wa_id, unique_id("wamid"), "force_media_fetch_error_invalid_id"
            ),
            build_whatsapp_text_message(wa_id, unique_id("wamid"), "namaste pandit ji"),
        ],
    )
    wh_resp = await post_whatsapp_webhook(http_client, e2e_config, payload)
    assert wh_resp.status_code == 200, wh_resp.text

    async def _burst_failed_with_notice() -> bool:
        gw = await connect_db(e2e_config, "db_gateway")
        try:
            row = await gw.fetchrow(
                "SELECT status, failure_reason FROM burst_buffers "
                "WHERE channel_user_id = $1 ORDER BY created_at DESC LIMIT 1",
                wa_id,
            )
            cooldown_cnt = await gw.fetchval(
                "SELECT count(*) FROM notice_cooldowns "
                "WHERE channel_user_id = $1 AND notice_category = 'voice_store_error'",
                wa_id,
            )
            return (
                row is not None
                and row["status"] == "failed"
                and row["failure_reason"] == "voice_store_error"
                and int(cooldown_cnt or 0) >= 1
            )
        finally:
            await gw.close()

    await wait_for(
        _burst_failed_with_notice,
        timeout_s=30.0,
        interval_s=0.5,
        description="burst_buffers status=failed and voice_store_error notice sent",
    )

    brain_conn = await connect_db(e2e_config, "db_brain")
    try:
        forwarded_turns = await brain_conn.fetchval(
            "SELECT count(*) FROM turn_queue_items WHERE channel_user_id = $1",
            wa_id,
        )
        assert int(forwarded_turns or 0) == 0, (
            "Partial burst must not be forwarded to conversation-brain"
        )
    finally:
        await brain_conn.close()
