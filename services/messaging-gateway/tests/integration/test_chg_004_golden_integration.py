"""Golden behaviour baseline integration tests for CHG-004 (Postgres :5433).

Records untouched database-backed behaviour before C4.2-C4.14 refactoring.
Covers: C4.1-33, C4.1-33b.
Requires local Postgres :5433 (via isolated_gateway_test_database in conftest.py).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from messaging_gateway.adapters.db.uow import SqlAlchemyGatewayUnitOfWork
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import FakeWhatsAppAdapter
from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import FlushBurstUseCase
from messaging_gateway.application.ingest_webhook_use_case import IngestWebhookUseCase
from messaging_gateway.application.prune_records_use_case import PruneRecordsUseCase
from messaging_gateway.application.send_message_use_case import SendMessageUseCase
from messaging_gateway.main import create_app
from messaging_gateway.ports.clients import (
    BrainDeliveryResult,
    MediaStoreResult,
    SttResult,
)
from messaging_gateway.settings import GatewaySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_DIR = Path(__file__).resolve().parents[2]
INTEGRATION_GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
_CONTRACT_DIR = str(Path(__file__).resolve().parents[1] / "contract")
if _CONTRACT_DIR not in sys.path:
    sys.path.insert(0, _CONTRACT_DIR)

from _golden_helpers import (  # noqa: E402
    ADMIN_HEADERS,
    BASE_NOW,
    INTERNAL_HEADERS,
    GoldenClock,
    RecordingAlertSink,
    ScriptedBrainClient,
    ScriptedMediaStorageClient,
    ScriptedVoiceSpeechClient,
    SnapshotNormalizer,
    serialize_alert,
    sign_whatsapp,
    wa_webhook_payload,
)


@pytest.fixture(autouse=True)
def _set_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    monkeypatch.setenv("GATEWAY_WHATSAPP__MODE", "fake")


def _assert_integration_golden(name: str, payload: Any) -> None:
    normalized = SnapshotNormalizer(base_now=BASE_NOW).normalize(payload)
    rendered = json.dumps(normalized, indent=2, sort_keys=True) + "\n"
    target = INTEGRATION_GOLDEN_DIR / f"{name}.json"
    if os.environ.get("RECORD_GOLDEN") == "1":
        INTEGRATION_GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        return
    expected = target.read_text(encoding="utf-8")
    assert rendered == expected, f"Golden mismatch for {name}:\n{rendered}"


def _run_migrations(database_url: str) -> None:
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


async def _exec(
    database_url: str, sql: str, params: dict[str, Any] | None = None
) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params or {})
    finally:
        await engine.dispose()


async def _fetch_all(
    database_url: str, sql: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            res = await conn.execute(text(sql), params or {})
            return [dict(row._mapping) for row in res.fetchall()]
    finally:
        await engine.dispose()


async def _truncate_all(database_url: str) -> None:
    await _exec(
        database_url,
        """
        TRUNCATE TABLE
            burst_items,
            burst_buffers,
            inbound_dedup_records,
            callback_outbox,
            outbound_messages,
            channel_session_states,
            notice_cooldowns,
            blocklist_entries,
            allowlist_entries,
            service_config
        """,
    )


def _build_settings(database_url: str) -> GatewaySettings:
    return GatewaySettings(
        database_url=database_url,
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )


@pytest.mark.asyncio
async def test_c4_1_33_prune_records_golden_integration(
    isolated_gateway_test_database: str,
) -> None:
    """C4.1-33: PruneRecordsUseCase.execute() retention boundaries on Postgres."""
    _run_migrations(isolated_gateway_test_database)
    await _truncate_all(isolated_gateway_test_database)
    now = BASE_NOW

    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO inbound_dedup_records (channel, provider_message_id, received_at)
        VALUES
            ('whatsapp', 'wamid.old8', :d8),
            ('whatsapp', 'wamid.new6', :d6)
        """,
        {"d8": now - timedelta(days=8), "d6": now - timedelta(days=6)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO burst_buffers (
            burst_id, turn_id, channel, channel_user_id, status,
            item_count, voice_count, first_item_at, last_item_at,
            run_at, trace_id, created_at, updated_at
        ) VALUES
            (
                'brs_old_done', 'trn_old_done', 'whatsapp', '919800', 'completed',
                1, 0, :d31, :d31, :d31, 'trc_1', :d31, :d31
            ),
            (
                'brs_new_done', 'trn_new_done', 'whatsapp', '919800', 'completed',
                1, 0, :d29, :d29, :d29, 'trc_2', :d29, :d29
            ),
            (
                'brs_old_collect', 'trn_old_collect', 'whatsapp', '919801',
                'collecting', 1, 0, :d31, :d31, :d31, 'trc_3', :d31, :d31
            )
        """,
        {"d31": now - timedelta(days=31), "d29": now - timedelta(days=29)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO burst_items (
            id, burst_id, item_index, provider_message_id, original_modality,
            text, media_fetch_status, arrived_at
        ) VALUES
            ('bit_old_done', 'brs_old_done', 0, 'w.od', 'text', 'old', 'stored', :d31),
            ('bit_new_done', 'brs_new_done', 0, 'w.nd', 'text', 'new', 'stored', :d29),
            (
                'bit_old_collect', 'brs_old_collect', 0, 'w.oc',
                'text', 'active', 'stored', :d31
            )
        """,
        {"d31": now - timedelta(days=31), "d29": now - timedelta(days=29)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO callback_outbox (
            event_id, event_type, target_path, payload_json, trace_id, status,
            created_at
        ) VALUES
            (
                'evt_old_del', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_1', 'delivered', :d31
            ),
            (
                'evt_old_dl', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_2', 'dead_letter', :d31
            ),
            (
                'evt_new_del', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_3', 'delivered', :d29
            ),
            (
                'evt_old_pen', 'user.turn.received', '/v1/turns',
                '{}'::jsonb, 'trc_4', 'pending', :d31
            )
        """,
        {"d31": now - timedelta(days=31), "d29": now - timedelta(days=29)},
    )
    await _exec(
        isolated_gateway_test_database,
        """
        INSERT INTO outbound_messages (
            message_id, idempotency_key, channel, channel_user_id,
            message_type, status, trace_id, created_at, updated_at
        ) VALUES
            (
                'msg_old91', 'k_old91', 'whatsapp', '919800',
                'text', 'Accepted', 'trc_1', :d91, :d91
            ),
            (
                'msg_new89', 'k_new89', 'whatsapp', '919800',
                'text', 'Accepted', 'trc_2', :d89, :d89
            )
        """,
        {"d91": now - timedelta(days=91), "d89": now - timedelta(days=89)},
    )

    app = create_app(_build_settings(isolated_gateway_test_database))
    container = app.state.container
    try:
        prune_uc = PruneRecordsUseCase(
            lambda: SqlAlchemyGatewayUnitOfWork(container.session_factory),
            clock=lambda: now,
        )
        first_counts = await prune_uc.execute()
        second_counts = await prune_uc.execute()

        dedups = [
            r["provider_message_id"]
            for r in await _fetch_all(
                isolated_gateway_test_database,
                "SELECT provider_message_id FROM inbound_dedup_records "
                "ORDER BY provider_message_id",
            )
        ]
        bursts = [
            {"burst_id": r["burst_id"], "status": r["status"]}
            for r in await _fetch_all(
                isolated_gateway_test_database,
                "SELECT burst_id, status FROM burst_buffers ORDER BY burst_id",
            )
        ]
        items = [
            {"id": r["id"], "burst_id": r["burst_id"]}
            for r in await _fetch_all(
                isolated_gateway_test_database,
                "SELECT id, burst_id FROM burst_items ORDER BY id",
            )
        ]
        outbox = [
            {"event_id": r["event_id"], "status": r["status"]}
            for r in await _fetch_all(
                isolated_gateway_test_database,
                "SELECT event_id, status FROM callback_outbox ORDER BY event_id",
            )
        ]
        outbound = [
            {"message_id": r["message_id"], "status": r["status"]}
            for r in await _fetch_all(
                isolated_gateway_test_database,
                "SELECT message_id, status FROM outbound_messages ORDER BY message_id",
            )
        ]
    finally:
        await container.engine.dispose()

    _assert_integration_golden(
        "c4_1_33_prune_records",
        {
            "first_counts": first_counts,
            "second_counts": second_counts,
            "surviving": {
                "inbound_dedup_records": dedups,
                "burst_buffers": bursts,
                "burst_items": items,
                "callback_outbox": outbox,
                "outbound_messages": outbound,
            },
        },
    )


@pytest.mark.asyncio
async def test_c4_1_33b_end_to_end_db_round_trip(
    isolated_gateway_test_database: str,
) -> None:
    """C4.1-33b: Real Postgres round-trip across webhook, workers, send, receipts."""
    _run_migrations(isolated_gateway_test_database)
    await _truncate_all(isolated_gateway_test_database)
    clock = GoldenClock(BASE_NOW)
    ts = int(BASE_NOW.timestamp())
    wa = FakeWhatsAppAdapter(verify_token="verify-ok", app_secret="app-secret")
    alerts = RecordingAlertSink()
    media = ScriptedMediaStorageClient(
        store_results=[MediaStoreResult(status="Success", media_id="med_int_v1")]
    )
    voice = ScriptedVoiceSpeechClient(
        {
            "med_int_v1": SttResult(
                status="Success",
                transcript="kundli dikhaiye",
                detected_language="hi",
                audio_duration_sec=2.5,
            )
        }
    )
    brain = ScriptedBrainClient([BrainDeliveryResult(status_code=200, ok=True)])

    app = create_app(
        _build_settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry([wa]),
    )
    container = app.state.container
    try:
        await container.config_store.startup_seed()

        def _uow_factory() -> SqlAlchemyGatewayUnitOfWork:
            return SqlAlchemyGatewayUnitOfWork(container.session_factory)

        container.ingest_webhook = IngestWebhookUseCase(
            _uow_factory,
            container.adapter_registry,
            clock=clock,
            config_provider=container.config_store.get_all,
            metrics=container.metrics,
        )
        container.fetch_voice_media = FetchVoiceMediaUseCase(
            _uow_factory,
            container.adapter_registry,
            media,
            alerts,
            clock=clock,
            config_provider=container.config_store.get_all,
        )
        container.flush_burst = FlushBurstUseCase(
            _uow_factory,
            container.adapter_registry,
            voice,
            alerts,
            clock=clock,
            config_provider=container.config_store.get_all,
            metrics=container.metrics,
        )
        container.dispatch_outbox = DispatchOutboxUseCase(
            _uow_factory,
            brain,
            alerts,
            clock=clock,
        )
        container.send_message = SendMessageUseCase(
            _uow_factory,
            container.adapter_registry,
            media,
            alerts,
            container.metrics,
            clock=clock,
        )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            ready = await client.get("/readyz")

            inbound_body = json.dumps(
                wa_webhook_payload(
                    messages=[
                        {
                            "id": "wamid.int.txt",
                            "from": "919876543210",
                            "timestamp": str(ts),
                            "type": "text",
                            "text": {"body": "Namaste ji suniye"},
                        },
                        {
                            "id": "wamid.int.voc",
                            "from": "919876543210",
                            "timestamp": str(ts + 1),
                            "type": "voice",
                            "voice": {"id": "wa_int_med_1"},
                        },
                    ]
                )
            ).encode("utf-8")
            inbound_resp = await client.post(
                "/v1/webhooks/whatsapp",
                content=inbound_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": sign_whatsapp(inbound_body),
                    "X-Trace-Id": "trc_c4_1_33b_in",
                },
            )

            fetched_count = await container.fetch_voice_media.execute_once()

            clock.current = BASE_NOW + timedelta(seconds=20)
            flushed_count = await container.flush_burst.execute_once()

            dispatched_count = await container.dispatch_outbox.execute()

            send_resp = await client.post(
                "/v1/messages",
                headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "idem_c4_1_33b"},
                json={
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "message_type": "text",
                    "text": "Ji batayein apni details",
                },
            )

            status_body = json.dumps(
                wa_webhook_payload(
                    statuses=[
                        {
                            "id": "wamid.fake.1",
                            "status": "delivered",
                            "timestamp": str(ts + 21),
                        },
                        {
                            "id": "wamid.fake.1",
                            "status": "read",
                            "timestamp": str(ts + 22),
                        },
                    ]
                )
            ).encode("utf-8")
            status_resp = await client.post(
                "/v1/webhooks/whatsapp",
                content=status_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": sign_whatsapp(status_body),
                    "X-Trace-Id": "trc_c4_1_33b_st",
                },
            )

            metrics_resp = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)

        dedup_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT channel, provider_message_id, received_at "
            "FROM inbound_dedup_records ORDER BY provider_message_id",
        )
        burst_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT burst_id, turn_id, channel, channel_user_id, status, "
            "item_count, voice_count, run_at, failure_reason, trace_id "
            "FROM burst_buffers ORDER BY burst_id",
        )
        item_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT id, burst_id, item_index, provider_message_id, original_modality, "
            "text, provider_media_id, audio_media_id, media_fetch_status, "
            "detected_language, audio_duration_sec "
            "FROM burst_items ORDER BY item_index",
        )
        outbox_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT event_id, event_type, target_path, status, attempts, "
            "last_error, trace_id, turn_id, payload_json "
            "FROM callback_outbox "
            "ORDER BY created_at, event_type, payload_json->'payload'->>'status'",
        )
        outbound_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT message_id, idempotency_key, turn_id, channel, channel_user_id, "
            "message_type, provider_message_id, status, used_text_fallback, "
            "failure_reason, trace_id "
            "FROM outbound_messages ORDER BY message_id",
        )
        session_rows = await _fetch_all(
            isolated_gateway_test_database,
            "SELECT channel, channel_user_id, last_inbound_at, last_activity_at, "
            "last_inbound_provider_msg_id "
            "FROM channel_session_states ORDER BY channel, channel_user_id",
        )
    finally:
        await container.engine.dispose()

    _assert_integration_golden(
        "c4_1_33b_db_round_trip",
        {
            "readyz": [ready.status_code, ready.json()],
            "inbound_resp": [inbound_resp.status_code, inbound_resp.json()],
            "worker_counts": {
                "fetched": fetched_count,
                "flushed": flushed_count,
                "dispatched_via_execute_alias": dispatched_count,
            },
            "send_resp": [send_resp.status_code, send_resp.json()],
            "status_resp": [status_resp.status_code, status_resp.json()],
            "metrics_resp": [metrics_resp.status_code, metrics_resp.json()],
            "fake_calls": {
                "media": media.calls,
                "voice": voice.calls,
                "brain": brain.calls,
                "sent_texts": wa.sent_texts,
                "alerts": [serialize_alert(a) for a in alerts.alerts],
            },
            "db": {
                "inbound_dedup_records": dedup_rows,
                "burst_buffers": burst_rows,
                "burst_items": item_rows,
                "callback_outbox": outbox_rows,
                "outbound_messages": outbound_rows,
                "channel_session_states": session_rows,
            },
        },
    )
