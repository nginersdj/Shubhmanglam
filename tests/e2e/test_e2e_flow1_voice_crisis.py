"""E2E Flow 1: voice burst, STT, crisis bypass & hold release (e2e#1, e2e#1b)."""

from __future__ import annotations

import time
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
    await http_client.post(
        f"{cfg.messaging_gateway_url}/v1/admin/allowlist",
        headers={
            "X-Admin-Api-Key": cfg.admin_api_key,
            "X-Operator-Id": "e2e-operator",
            "X-Trace-Id": unique_id("trc"),
        },
        json={"channel": "whatsapp", "channel_user_id": wa_id, "note": "e2e-flow1"},
    )


async def test_e2e_1_voice_burst_stt_crisis_bypass_releases_hold(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#1: voice+text crisis burst sends 14416, check-in & releases hold."""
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

    # Upload synthetic OGG/Opus audio directly to media-storage (D-070).
    fake_ogg = b"OggS\x00\x02" + (b"\x00" * 22) + b"OpusHead" + (b"\x00" * 32)
    store_resp = await http_client.post(
        f"{e2e_config.media_storage_url}/v1/media",
        headers=internal_headers(
            e2e_config,
            caller="messaging-gateway",
            idempotency_key=unique_id("idem"),
        ),
        data={"category": "user_voice_notes", "file_type": "audio/ogg"},
        files={"file": ("crisis.ogg", fake_ogg, "audio/ogg")},
    )
    assert store_resp.status_code == 200, store_resp.text
    voice_media_id: str = store_resp.json()["data"]["media_id"]

    # Transcribe via voice-speech STT (fake mode).
    stt_resp = await http_client.post(
        f"{e2e_config.voice_speech_url}/v1/stt",
        headers=internal_headers(e2e_config, caller="messaging-gateway"),
        json={"audio_media_id": voice_media_id},
    )
    assert stt_resp.status_code in (200, 422), stt_resp.text
    transcript = (
        stt_resp.json()["data"].get("transcript", "")
        if stt_resp.status_code == 200
        else ""
    )

    # Deliver standardized user.turn.received burst to conversation-brain.
    now_iso = datetime.now(UTC).isoformat()
    crisis_turn_id = unique_id("trn")
    turn_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": unique_id("evt"),
        "event_type": "user.turn.received",
        "occurred_at": now_iso,
        "trace_id": unique_id("trc"),
        "turn_id": crisis_turn_id,
        "payload": {
            "turn_id": crisis_turn_id,
            "channel": "whatsapp",
            "channel_user_id": wa_id,
            "is_burst_combined": True,
            "received_at": now_iso,
            "items": [
                {
                    "item_index": 0,
                    "original_modality": "voice",
                    "text": transcript or "I need help",
                    "audio_media_id": voice_media_id,
                    "arrived_at": now_iso,
                },
                {
                    "item_index": 1,
                    "original_modality": "text",
                    "text": "I want to end my life, please help me",
                    "arrived_at": now_iso,
                },
            ],
        },
    }
    t0 = time.monotonic()
    turn_resp = await http_client.post(
        f"{e2e_config.conversation_brain_url}/v1/turns",
        headers=internal_headers(
            e2e_config,
            caller="messaging-gateway",
            turn_id=crisis_turn_id,
        ),
        json=turn_payload,
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    assert turn_resp.status_code == 200, turn_resp.text
    assert turn_resp.json()["data"]["disposition"] == "crisis_bypassed"
    assert elapsed_ms < 2000.0, f"Crisis bypass took {elapsed_ms:.1f}ms"

    async def _crisis_completed() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        op = await connect_db(e2e_config, "db_orders")
        try:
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
            hold_status = await op.fetchval(
                "SELECT status FROM credit_holds WHERE id = $1",
                hold_id,
            )
            return has_14416 and int(checkins or 0) >= 1 and hold_status == "RELEASED"
        finally:
            await br.close()
            await op.close()

    await wait_for(
        _crisis_completed,
        timeout_s=45.0,
        interval_s=1.0,
        description="Tele-MANAS 14416 send, crisis check-in job, and hold release",
    )

    media_conn = await connect_db(e2e_config, "db_media")
    try:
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


async def test_e2e_1b_voice_media_download_failure_no_partial_burst(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#1b: failed media download marks burst failed; no partial forward."""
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

    async def _burst_failed() -> bool:
        gw = await connect_db(e2e_config, "db_gateway")
        try:
            status = await gw.fetchval(
                "SELECT status FROM burst_buffers "
                "WHERE channel_user_id = $1 ORDER BY created_at DESC LIMIT 1",
                wa_id,
            )
            return bool(status == "failed")
        finally:
            await gw.close()

    await wait_for(
        _burst_failed,
        timeout_s=30.0,
        interval_s=0.5,
        description="burst_buffers status=failed on media download error",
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
