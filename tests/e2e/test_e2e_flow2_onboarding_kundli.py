"""E2E Flow 2: onboarding, gazetteer, kundli, chart PNG & dedup (e2e#2, e2e#2b)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from .conftest import (
    E2EConfig,
    admin_headers,
    build_whatsapp_button_reply,
    build_whatsapp_text_message,
    build_whatsapp_webhook_payload,
    connect_db,
    internal_headers,
    post_whatsapp_webhook,
    unique_id,
    unique_wa_id,
    wait_for,
)

pytestmark = pytest.mark.asyncio


async def test_e2e_2_onboarding_birth_kundli_chart_and_overview(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#2 (fix1-5): consent -> birth -> probes -> overview + chart + hold."""
    started_at = datetime.now(UTC)
    wa_id = unique_wa_id()
    allow = await http_client.post(
        f"{e2e_config.messaging_gateway_url}/v1/admin/allowlist",
        headers=admin_headers(e2e_config),
        json={
            "action": "add",
            "channel": "whatsapp",
            "channel_user_id": wa_id,
            "note": "e2e-flow2",
        },
    )
    assert allow.status_code in (200, 201), allow.text

    r1 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id, [build_whatsapp_text_message(wa_id, unique_id("wamid"), "Namaste")]
        ),
    )
    assert r1.status_code == 200, r1.text

    async def _onboarding_prompted() -> bool:
        gw = await connect_db(e2e_config, "db_gateway")
        try:
            cnt = await gw.fetchval(
                "SELECT count(*) FROM outbound_messages WHERE channel_user_id = $1",
                wa_id,
            )
            return int(cnt or 0) >= 1
        finally:
            await gw.close()

    await wait_for(
        _onboarding_prompted,
        timeout_s=20.0,
        interval_s=0.5,
        description="onboarding consent prompt sent",
    )

    r2 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_button_reply(
                    wa_id, unique_id("wamid"), "consent_accept", "I Agree"
                )
            ],
        ),
    )
    assert r2.status_code == 200, r2.text

    async def _consent_accepted() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        try:
            status = await br.fetchval(
                "SELECT consent_status FROM user_accounts "
                "WHERE channel = 'whatsapp' AND channel_user_id = $1",
                wa_id,
            )
            return bool(status == "accepted")
        finally:
            await br.close()

    await wait_for(
        _consent_accepted,
        timeout_s=20.0,
        interval_s=0.5,
        description="consent accepted in db_brain",
    )

    r3 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_text_message(
                    wa_id,
                    unique_id("wamid"),
                    "15 August 1995, 14:30, Jaipur",
                )
            ],
        ),
    )
    assert r3.status_code == 200, r3.text

    async def _awaiting_confirm() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        try:
            row = await br.fetchrow(
                "SELECT bp.birth_date, bp.resolved_city "
                "FROM birth_profiles bp "
                "JOIN user_accounts ua ON ua.user_id = bp.user_id "
                "WHERE ua.channel_user_id = $1 "
                "ORDER BY bp.updated_at DESC LIMIT 1",
                wa_id,
            )
            return (
                row is not None
                and row["birth_date"] is not None
                and row["resolved_city"] is not None
            )
        finally:
            await br.close()

    await wait_for(
        _awaiting_confirm,
        timeout_s=25.0,
        interval_s=0.5,
        description="birth date/time and resolved city saved on birth_profiles",
    )

    r4 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_button_reply(
                    wa_id, unique_id("wamid"), "birth_confirm", "Confirm"
                )
            ],
        ),
    )
    assert r4.status_code == 200, r4.text

    async def _profile_confirmed() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        try:
            row = await br.fetchrow(
                "SELECT ua.user_id, bp.resolved_city, bp.kundli_id, bp.chart_media_id, "
                "bp.confirmation_status, cs.stage "
                "FROM birth_profiles bp "
                "JOIN user_accounts ua ON ua.user_id = bp.user_id "
                "JOIN conversation_states cs ON cs.user_id = ua.user_id "
                "WHERE ua.channel_user_id = $1 "
                "ORDER BY bp.updated_at DESC LIMIT 1",
                wa_id,
            )
            return (
                row is not None
                and row["resolved_city"] == "Jaipur"
                and row["kundli_id"] is not None
                and row["chart_media_id"] is not None
                and row["confirmation_status"] == "confirmed"
                and row["stage"] == "probing"
            )
        finally:
            await br.close()

    await wait_for(
        _profile_confirmed,
        timeout_s=30.0,
        interval_s=0.5,
        description="birth profile confirmed with kundli_id, chart_media_id, probing",
    )

    # Probe reply 1 (wait deterministically for probe_count >= 1 so r5 cannot race).
    r5 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_text_message(
                    wa_id,
                    unique_id("wamid"),
                    "Career aur naukri ke baare mein jaanna hai",
                )
            ],
        ),
    )
    assert r5.status_code == 200, r5.text

    async def _probe_1_processed() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        try:
            row = await br.fetchrow(
                "SELECT cs.stage, cs.probing_state_json "
                "FROM conversation_states cs "
                "JOIN user_accounts ua ON ua.user_id = cs.user_id "
                "WHERE ua.channel_user_id = $1",
                wa_id,
            )
            if row is None:
                return False
            if row["stage"] != "probing":
                return True
            state = row["probing_state_json"]
            if isinstance(state, str):
                import json

                state = json.loads(state)
            if not isinstance(state, dict):
                return False
            count = (
                state.get("probe_count")
                or state.get("questions_asked")
                or len(state.get("answers", []))
                or 0
            )
            return int(count) >= 1
        finally:
            await br.close()

    await wait_for(
        _probe_1_processed,
        timeout_s=45.0,
        interval_s=1.0,
        description="r5 first probing reply processed",
    )

    # Probe reply 2 (wait deterministically for probe_count >= 2 so r6 cannot race).
    r6 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_text_message(
                    wa_id,
                    unique_id("wamid"),
                    "Pichle 2 saal se promotion ruka hai, kab sudhar hoga?",
                )
            ],
        ),
    )
    assert r6.status_code == 200, r6.text

    async def _probe_2_processed() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        try:
            row = await br.fetchrow(
                "SELECT cs.stage, cs.probing_state_json "
                "FROM conversation_states cs "
                "JOIN user_accounts ua ON ua.user_id = cs.user_id "
                "WHERE ua.channel_user_id = $1",
                wa_id,
            )
            if row is None:
                return False
            if row["stage"] != "probing":
                return True
            state = row["probing_state_json"]
            if isinstance(state, str):
                import json

                state = json.loads(state)
            return isinstance(state, dict) and int(state.get("probe_count") or 0) >= 2
        finally:
            await br.close()

    await wait_for(
        _probe_2_processed,
        timeout_s=45.0,
        interval_s=1.0,
        description="r6 second probing reply processed",
    )

    # Probe reply 3 (completes probing -> overview + chart PNG + lazy hold commit).
    r7 = await post_whatsapp_webhook(
        http_client,
        e2e_config,
        build_whatsapp_webhook_payload(
            wa_id,
            [
                build_whatsapp_text_message(
                    wa_id,
                    unique_id("wamid"),
                    "Naukri mein sthirta aur growth dono chahiye.",
                )
            ],
        ),
    )
    assert r7.status_code == 200, r7.text

    async def _overview_and_chart_sent() -> bool:
        br = await connect_db(e2e_config, "db_brain")
        gw = await connect_db(e2e_config, "db_gateway")
        op = await connect_db(e2e_config, "db_orders")
        llm = await connect_db(e2e_config, "db_llm")
        try:
            user_row = await br.fetchrow(
                "SELECT ua.user_id, cs.stage "
                "FROM user_accounts ua "
                "JOIN conversation_states cs ON cs.user_id = ua.user_id "
                "WHERE ua.channel_user_id = $1",
                wa_id,
            )
            if user_row is None or user_row["stage"] == "probing":
                return False

            rows = await gw.fetch(
                "SELECT message_type, status FROM outbound_messages "
                "WHERE channel_user_id = $1",
                wa_id,
            )
            types = {row["message_type"] for row in rows}
            all_accepted = all(row["status"] == "Accepted" for row in rows)
            hold_committed = await op.fetchval(
                "SELECT count(*) FROM credit_holds "
                "WHERE user_id = $1 AND status = 'COMMITTED'",
                user_row["user_id"],
            )
            free_llm = await llm.fetchval(
                "SELECT count(*) FROM llm_usage_logs "
                "WHERE task_type = 'free_reading' AND status = 'Success' "
                "AND created_at >= $1",
                started_at,
            )
            return (
                "text" in types
                and "interactive" in types
                and "image" in types
                and all_accepted
                and int(hold_committed or 0) >= 1
                and int(free_llm or 0) >= 1
            )
        finally:
            await br.close()
            await gw.close()
            await op.close()
            await llm.close()

    await wait_for(
        _overview_and_chart_sent,
        timeout_s=90.0,
        interval_s=1.0,
        description=(
            "overview completed, chart image sent, free_reading LLM logged, "
            "and welcome hold COMMITTED"
        ),
    )


async def test_e2e_2b_kundli_fingerprint_dedup_and_zero_pii(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#2b: duplicate birth details dedup; db_astrology/db_media hold no PII."""
    loc = await http_client.post(
        f"{e2e_config.astrology_kundli_url}/v1/locations/resolve",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"query": "Jaipur", "state_hint": "Rajasthan"},
    )
    assert loc.status_code == 200, loc.text
    loc_data = loc.json()["data"]
    lat = loc_data.get("latitude") or loc_data["candidates"][0]["latitude"]
    lon = loc_data.get("longitude") or loc_data["candidates"][0]["longitude"]

    birth_req = {
        "birth_date": "1995-08-15",
        "birth_time": "14:30:00",
        "time_accuracy": "Exact",
        "latitude": lat,
        "longitude": lon,
        "timezone": "Asia/Kolkata",
        "ayanamsa": "lahiri",
    }
    first = await http_client.post(
        f"{e2e_config.astrology_kundli_url}/v1/kundlis",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json=birth_req,
    )
    assert first.status_code == 200, first.text
    knd_id_1: str = first.json()["data"]["kundli_id"]

    second = await http_client.post(
        f"{e2e_config.astrology_kundli_url}/v1/kundlis",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json=birth_req,
    )
    assert second.status_code == 200, second.text
    knd_id_2: str = second.json()["data"]["kundli_id"]
    assert knd_id_1 == knd_id_2, f"Expected dedup: {knd_id_1} != {knd_id_2}"

    img = await http_client.post(
        f"{e2e_config.astrology_kundli_url}/v1/kundlis/{knd_id_1}/chart-image",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"display_birth_label": None, "force_regenerate": False},
    )
    assert img.status_code == 200, img.text
    media_id: str = img.json()["data"]["media_id"]

    astro_conn = await connect_db(e2e_config, "db_astrology")
    media_conn = await connect_db(e2e_config, "db_media")
    try:
        astro_cols = await astro_conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'kundli_snapshots'"
        )
        astro_col_names = {r["column_name"] for r in astro_cols}
        media_cols = await media_conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'media_records'"
        )
        media_col_names = {r["column_name"] for r in media_cols}
        forbidden_pii = {
            "phone",
            "wa_id",
            "channel_user_id",
            "user_name",
            "display_name",
        }
        assert not (astro_col_names & forbidden_pii)
        assert not (media_col_names & forbidden_pii)

        ttl = await media_conn.fetchval(
            "SELECT ttl_seconds FROM media_records WHERE media_id = $1",
            media_id,
        )
        assert ttl is None, f"Chart image must have permanent TTL (NULL), got {ttl}"
    finally:
        await astro_conn.close()
        await media_conn.close()
