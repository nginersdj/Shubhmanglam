"""E2E Flow 4: restart recovery, hygiene & PII-safe LLM logs (e2e#4a, 4b, 6)."""

from __future__ import annotations

import subprocess

import httpx
import pytest

from .conftest import (
    E2EConfig,
    connect_db,
    internal_headers,
    restart_compose_services,
    unique_id,
    unique_wa_id,
    wait_for,
)


@pytest.mark.asyncio
async def test_e2e_4a_restart_recovery_orphan_hold_and_overdue_jobs(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#4a: restart recovers overdue orphan hold & scheduled jobs."""
    user_id = unique_id("usr")
    wa_id = unique_wa_id()

    ent = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/entitlements/check",
        headers=internal_headers(e2e_config, caller="conversation-brain"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert ent.status_code == 200, ent.text

    hold = await http_client.post(
        f"{e2e_config.orders_payments_url}/v1/holds",
        headers=internal_headers(
            e2e_config,
            caller="conversation-brain",
            idempotency_key=unique_id("idem"),
        ),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert hold.status_code == 200, hold.text
    hold_id: str = hold.json()["data"]["hold_id"]

    op_conn = await connect_db(e2e_config, "db_orders")
    br_conn = await connect_db(e2e_config, "db_brain")
    checkin_job_id = unique_id("job")
    try:
        await op_conn.execute(
            """
            UPDATE credit_holds
            SET last_heartbeat_at = now() - interval '12 minutes'
            WHERE id = $1
            """,
            hold_id,
        )
        await br_conn.execute(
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
        await br_conn.execute(
            """
            INSERT INTO conversation_states (user_id, active_hold_id, updated_at)
            VALUES ($1, $2, now())
            """,
            user_id,
            hold_id,
        )
        await br_conn.execute(
            """
            INSERT INTO crisis_checkin_jobs (
                job_id, user_id, turn_id, channel, channel_user_id,
                run_at, status, attempts
            )
            VALUES (
                $1, $2, $3, 'whatsapp', $4,
                now() - interval '2 minutes', 'pending', 0
            )
            """,
            checkin_job_id,
            user_id,
            unique_id("trn"),
            wa_id,
        )
    finally:
        await op_conn.close()
        await br_conn.close()

    restart_compose_services(
        ["messaging-gateway", "conversation-brain", "orders-payments"]
    )

    async def _all_ready() -> bool:
        for url in (
            e2e_config.messaging_gateway_url,
            e2e_config.conversation_brain_url,
            e2e_config.orders_payments_url,
        ):
            r = await http_client.get(f"{url}/readyz")
            if r.status_code != 200:
                return False
        return True

    await wait_for(
        _all_ready,
        timeout_s=60.0,
        interval_s=1.0,
        description="restarted services healthy",
    )

    async def _orphan_released_and_jobs_recovered() -> bool:
        op_c = await connect_db(e2e_config, "db_orders")
        br_c = await connect_db(e2e_config, "db_brain")
        try:
            row = await op_c.fetchrow(
                "SELECT status, release_reason FROM credit_holds WHERE id = $1",
                hold_id,
            )
            cb_status = await op_c.fetchval(
                "SELECT status FROM callback_outbox "
                "WHERE event_type = 'credits.released' "
                "AND payload_json->>'hold_id' = $1 "
                "ORDER BY created_at DESC LIMIT 1",
                hold_id,
            )
            job_status = await br_c.fetchval(
                "SELECT status FROM crisis_checkin_jobs WHERE job_id = $1",
                checkin_job_id,
            )
            return (
                row is not None
                and row["status"] == "EXPIRED_RELEASED"
                and row["release_reason"] == "timeout_auto_release"
                and cb_status == "DELIVERED"
                and job_status != "pending"
            )
        finally:
            await op_c.close()
            await br_c.close()

    await wait_for(
        _orphan_released_and_jobs_recovered,
        timeout_s=45.0,
        interval_s=1.0,
        description=(
            f"orphan hold {hold_id} auto-released, credits.released delivered, "
            "and overdue crisis check-in job recovered"
        ),
    )


def test_e2e_4b_monorepo_lint_test_lock_and_dag() -> None:
    """Case e2e#4b: make lint, tests_lock.py check, and check_dag.py all exit 0."""
    commands = [
        ["make", "lint"],
        ["python3", ".agents/scripts/tests_lock.py", "check"],
        ["python3", ".agents/scripts/check_dag.py"],
    ]
    for cmd in commands:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert result.returncode == 0, (
            f"Command {' '.join(cmd)} failed (rc={result.returncode}):\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


@pytest.mark.asyncio
async def test_e2e_6_llm_usage_logs_contain_no_pii(
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#6: db_llm.llm_usage_logs has no raw prompt/response columns."""
    conn = await connect_db(e2e_config, "db_llm")
    try:
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'llm_usage_logs'"
        )
        col_names = {r["column_name"] for r in cols}
        forbidden = {
            "prompt",
            "prompt_text",
            "input_text",
            "output_text",
            "response_text",
            "raw_prompt",
            "raw_response",
        }
        assert not (col_names & forbidden), (
            f"Forbidden raw text columns in llm_usage_logs: {col_names & forbidden}"
        )
    finally:
        await conn.close()
