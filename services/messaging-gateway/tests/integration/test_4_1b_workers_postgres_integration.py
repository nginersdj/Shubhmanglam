"""Integration tests for Task 4.1b: Postgres workers, SKIP LOCKED, recovery.

Covers: 4.1b-21, 4.1b-22, 4.1b-23, 4.1b-24.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from messaging_gateway.adapters.db.uow import SqlAlchemyGatewayUnitOfWork
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import (
    FlushBurstUseCase,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.ports.clients import (
    BrainDeliveryResult,
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
    SttResult,
)
from shared.alerts import AlertPayload
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]


def _run_alembic_upgrade(database_url: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"alembic failed:\n{proc.stdout}\n{proc.stderr}"


async def _truncate_gateway_tables(database_url: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE burst_items, burst_buffers, inbound_dedup_records, "
                    "notice_cooldowns, callback_outbox, channel_session_states, "
                    "blocklist_entries, allowlist_entries RESTART IDENTITY CASCADE"
                )
            )
    finally:
        await engine.dispose()


class _FakeAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class _FakeMediaClient:
    def __init__(self, result: MediaStoreResult) -> None:
        self.result = result
        self.calls = 0

    async def store_media_from_url(
        self,
        *,
        category: str,
        source_url: str,
        source_auth_header: str | None,
        file_type: str | None,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaStoreResult:
        _ = (
            category,
            source_url,
            source_auth_header,
            file_type,
            idempotency_key,
            trace_id,
        )
        self.calls += 1
        return self.result

    async def get_temp_link(
        self,
        *,
        media_id: str,
        trace_id: str,
    ) -> MediaTempLinkResult:
        _ = (media_id, trace_id)
        return MediaTempLinkResult(status="Storage Unavailable")

    async def download_temp_bytes(
        self,
        *,
        download_url: str,
        trace_id: str,
    ) -> MediaDownloadResult:
        _ = (download_url, trace_id)
        return MediaDownloadResult(ok=False, error_code="Not Implemented")


class _FakeSttClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def transcribe(
        self,
        *,
        audio_media_id: str,
        turn_id: str,
        part_index: int,
        trace_id: str,
        language_hint: str | None = None,
    ) -> SttResult:
        _ = (turn_id, part_index, trace_id, language_hint)
        self.calls.append(audio_media_id)
        return SttResult(
            status="Success",
            transcript="Voice transcript",
            detected_language="english",
            audio_duration_sec=4.0,
        )


class _FakeBrainClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def deliver_signal(
        self,
        *,
        target_path: str,
        payload_json: dict[str, Any],
        event_id: str,
        trace_id: str,
        turn_id: str | None = None,
    ) -> BrainDeliveryResult:
        self.calls.append(
            {
                "target_path": target_path,
                "payload_json": payload_json,
                "event_id": event_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        return BrainDeliveryResult(status_code=200, ok=True)


def _wa_messages_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": messages,
                        },
                    }
                ],
            }
        ],
    }


@pytest.mark.asyncio
async def test_4_1b_21_end_to_end_ingest_fetch_flush_dispatch_postgres(
    isolated_gateway_test_database: str,
) -> None:
    """4.1b-21: Real Postgres pipeline from webhook ingest to delivered outbox row."""
    _run_alembic_upgrade(isolated_gateway_test_database)
    await _truncate_gateway_tables(isolated_gateway_test_database)
    engine = create_async_engine(isolated_gateway_test_database)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    adapter = FakeWhatsAppAdapter()
    media_client = _FakeMediaClient(
        MediaStoreResult(status="Success", media_id="med_pg_1")
    )
    stt_client = _FakeSttClient()
    brain_client = _FakeBrainClient()
    now = datetime(2026, 12, 27, 11, 0, 0, tzinfo=UTC)

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    try:
        ingest = IngestWebhookUseCase(
            uow_factory, ChannelAdapterRegistry([adapter]), clock=lambda: now
        )
        await ingest.execute(
            "whatsapp",
            _wa_messages_payload(
                [
                    {
                        "from": "919876543210",
                        "id": "wamid.pg.t1",
                        "timestamp": str(int(now.timestamp())),
                        "type": "text",
                        "text": {"body": "Namaste"},
                    },
                    {
                        "from": "919876543210",
                        "id": "wamid.pg.v1",
                        "timestamp": str(int(now.timestamp())),
                        "type": "audio",
                        "audio": {"id": "wa_pg_1", "voice": True},
                    },
                ]
            ),
        )

        fetch = FetchVoiceMediaUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            media_client,
            clock=lambda: now,
        )
        await fetch.execute_once()

        flush_time = now + timedelta(seconds=65)
        flush = FlushBurstUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            stt_client,
            clock=lambda: flush_time,
        )
        await flush.execute_once()

        dispatch = DispatchOutboxUseCase(
            uow_factory, brain_client, clock=lambda: flush_time
        )
        await dispatch.execute_once()

        async with engine.connect() as conn:
            outbox_row = (
                (
                    await conn.execute(
                        text("SELECT status, event_type FROM callback_outbox")
                    )
                )
                .mappings()
                .one()
            )
            burst_row = (
                (await conn.execute(text("SELECT status FROM burst_buffers")))
                .mappings()
                .one()
            )
        assert burst_row["status"] == "completed"
        assert outbox_row["status"] == "delivered"
        assert outbox_row["event_type"] == "user.turn.received"
        assert len(brain_client.calls) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_1b_22_voice_store_failure_prevents_partial_burst_flush(
    isolated_gateway_test_database: str,
) -> None:
    """4.1b-22: Failed voice fetch marks parent burst failed; flush sends nothing."""
    _run_alembic_upgrade(isolated_gateway_test_database)
    await _truncate_gateway_tables(isolated_gateway_test_database)
    engine = create_async_engine(isolated_gateway_test_database)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    adapter = FakeWhatsAppAdapter()
    media_client = _FakeMediaClient(
        MediaStoreResult(status="Storage Unavailable", error_code="Storage Unavailable")
    )
    stt_client = _FakeSttClient()
    alerts = _FakeAlertSink()
    now = datetime(2026, 12, 27, 11, 0, 0, tzinfo=UTC)

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    try:
        ingest = IngestWebhookUseCase(
            uow_factory, ChannelAdapterRegistry([adapter]), clock=lambda: now
        )
        await ingest.execute(
            "whatsapp",
            _wa_messages_payload(
                [
                    {
                        "from": "919876543210",
                        "id": "wamid.pf.t1",
                        "timestamp": str(int(now.timestamp())),
                        "type": "text",
                        "text": {"body": "Part 1"},
                    },
                    {
                        "from": "919876543210",
                        "id": "wamid.pf.v1",
                        "timestamp": str(int(now.timestamp())),
                        "type": "audio",
                        "audio": {"id": "wa_pf_1", "voice": True},
                    },
                ]
            ),
        )
        fetch = FetchVoiceMediaUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            media_client,
            alerts,
            clock=lambda: now,
        )
        await fetch.execute_once()

        flush = FlushBurstUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            stt_client,
            alerts,
            clock=lambda: now + timedelta(seconds=65),
        )
        await flush.execute_once()

        async with engine.connect() as conn:
            burst = (
                (
                    await conn.execute(
                        text("SELECT status, failure_reason FROM burst_buffers")
                    )
                )
                .mappings()
                .one()
            )
            outbox_count = (
                await conn.execute(text("SELECT count(*) FROM callback_outbox"))
            ).scalar_one()
        assert burst["status"] == "failed"
        assert burst["failure_reason"] == "voice_store_error"
        assert outbox_count == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_1b_23_concurrent_pending_voice_claim_no_double_fetch(
    isolated_gateway_test_database: str,
) -> None:
    """4.1b-23: Two concurrent fetch workers claim each pending item at most once."""
    _run_alembic_upgrade(isolated_gateway_test_database)
    await _truncate_gateway_tables(isolated_gateway_test_database)
    engine = create_async_engine(isolated_gateway_test_database)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    adapter = FakeWhatsAppAdapter()
    media_client = _FakeMediaClient(
        MediaStoreResult(status="Success", media_id="med_c")
    )
    now = datetime(2026, 12, 27, 11, 0, 0, tzinfo=UTC)

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    try:
        ingest = IngestWebhookUseCase(
            uow_factory, ChannelAdapterRegistry([adapter]), clock=lambda: now
        )
        await ingest.execute(
            "whatsapp",
            _wa_messages_payload(
                [
                    {
                        "from": "911111111111",
                        "id": "wamid.cc.1",
                        "timestamp": str(int(now.timestamp())),
                        "type": "audio",
                        "audio": {"id": "wa_cc_1", "voice": True},
                    },
                    {
                        "from": "912222222222",
                        "id": "wamid.cc.2",
                        "timestamp": str(int(now.timestamp())),
                        "type": "audio",
                        "audio": {"id": "wa_cc_2", "voice": True},
                    },
                ]
            ),
        )
        w1 = FetchVoiceMediaUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            media_client,
            clock=lambda: now,
        )
        w2 = FetchVoiceMediaUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            media_client,
            clock=lambda: now,
        )
        c1, c2 = await asyncio.gather(w1.execute_once(), w2.execute_once())
        assert c1 + c2 == 2
        assert media_client.calls == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_1b_24_stale_reclaim_and_stuck_sweep_postgres(
    isolated_gateway_test_database: str,
) -> None:
    """4.1b-24: Stale transcribing burst completes; stuck burst (>360s) fails."""
    _run_alembic_upgrade(isolated_gateway_test_database)
    await _truncate_gateway_tables(isolated_gateway_test_database)
    engine = create_async_engine(isolated_gateway_test_database)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    adapter = FakeWhatsAppAdapter()
    stt_client = _FakeSttClient()
    alerts = _FakeAlertSink()
    now = datetime(2026, 12, 27, 11, 10, 0, tzinfo=UTC)

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO burst_buffers "
                    "(burst_id, turn_id, channel, channel_user_id, status, item_count, "
                    "voice_count, first_item_at, last_item_at, run_at, stt_started_at, "
                    "locked_until, trace_id) VALUES "
                    "('brs_stale_pg', 'trn_stale_pg', 'whatsapp', '911111111111', "
                    "'transcribing', 1, 1, :t_old, :t_old, :t_old, :t_100, "
                    ":t_past, 'trc_1'), "
                    "('brs_stuck_pg', 'trn_stuck_pg', 'whatsapp', '912222222222', "
                    "'transcribing', 1, 1, :t_old, :t_old, :t_old, :t_400, "
                    ":t_past, 'trc_2')"
                ),
                {
                    "t_old": now - timedelta(seconds=450),
                    "t_100": now - timedelta(seconds=100),
                    "t_400": now - timedelta(seconds=400),
                    "t_past": now - timedelta(seconds=5),
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO burst_items "
                    "(id, burst_id, item_index, provider_message_id, "
                    "original_modality, audio_media_id, media_fetch_status, "
                    "arrived_at) VALUES "
                    "('bit_st_1', 'brs_stale_pg', 0, 'wamid.st1', 'voice', "
                    "'med_st1', 'stored', :t_100)"
                ),
                {"t_100": now - timedelta(seconds=100)},
            )

        flush = FlushBurstUseCase(
            uow_factory,
            ChannelAdapterRegistry([adapter]),
            stt_client,
            alerts,
            clock=lambda: now,
        )
        await flush.sweep_stuck_voice()
        await flush.execute_once()

        async with engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            "SELECT burst_id, status, failure_reason FROM burst_buffers"
                        )
                    )
                )
                .mappings()
                .all()
            )
        by_id = {r["burst_id"]: r for r in rows}
        assert by_id["brs_stale_pg"]["status"] == "completed"
        assert by_id["brs_stuck_pg"]["status"] == "failed"
        assert by_id["brs_stuck_pg"]["failure_reason"] == "stuck_voice_timeout"
        assert any(a.category == "stuck_voice_timeout" for a in alerts.alerts)
    finally:
        await engine.dispose()
