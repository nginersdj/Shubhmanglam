"""Integration tests for Task 4.2-fix1 against live local services & Postgres.

Covers: 4.2-fix1#02, 4.2-fix1#04, 4.2-fix1#10 (integration), 4.2-fix1#12.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import pytest
from alembic import command
from alembic.config import Config
from messaging_gateway.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from messaging_gateway.adapters.db.uow import SqlAlchemyGatewayUnitOfWork
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.domain.entities import BurstBuffer, BurstItem
from messaging_gateway.domain.rules import build_user_turn_received_envelope
from messaging_gateway.main import create_app
from messaging_gateway.ports.clients import MediaDownloadResult
from messaging_gateway.settings import GatewaySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

SERVICE_DIR = Path(__file__).resolve().parents[2]

INTERNAL_API_KEY = os.environ.get("INTERNAL_API_KEY", "change-me-internal-api-key")
MEDIA_STORAGE_URL = os.environ.get("MEDIA_STORAGE_URL", "http://127.0.0.1:8007")
BRAIN_URL = os.environ.get("CONVERSATION_BRAIN_URL", "http://127.0.0.1:8004")
GATEWAY_URL = os.environ.get("MESSAGING_GATEWAY_URL", "http://127.0.0.1:8001")

# Minimal valid OGG header bytes and 1x1 PNG bytes for round-trip upload
_MIN_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
_MIN_OGG = b"OggS\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00"


def _run_migrations(database_url: str) -> None:
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


async def _seed_open_session(database_url: str, user_id: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO channel_session_states "
                    "(channel, channel_user_id, last_inbound_at, last_activity_at) "
                    "VALUES ('whatsapp', :uid, :now, :now) "
                    "ON CONFLICT (channel, channel_user_id) DO UPDATE "
                    "SET last_inbound_at = :now, last_activity_at = :now"
                ),
                {"uid": user_id, "now": datetime.now(UTC)},
            )
    finally:
        await engine.dispose()


async def _upload_media(
    *,
    category: str,
    filename: str,
    content: bytes,
    content_type: str,
    idem_key: str,
) -> str:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            f"{MEDIA_STORAGE_URL}/v1/media",
            headers={
                "X-Internal-Api-Key": INTERNAL_API_KEY,
                "X-Caller-Service": "messaging-gateway",
                "X-Idempotency-Key": idem_key,
                "X-Trace-Id": "trc_fix1_upload",
            },
            data={"category": category, "file_type": content_type},
            files={"file": (filename, content, content_type)},
        )
    assert r.status_code == 200, f"media upload failed: {r.status_code} {r.text}"
    body = r.json()
    return str(body["data"]["media_id"])


class _HostReachableMediaClient(HttpMediaStorageClient):
    """Rewrite Docker DNS download_url origin to host MEDIA_STORAGE_URL."""

    async def download_temp_bytes(
        self,
        *,
        download_url: str,
        trace_id: str,
    ) -> MediaDownloadResult:
        target = urlsplit(self._base_url)
        src = urlsplit(download_url)
        rewritten = urlunsplit(
            (target.scheme, target.netloc, src.path, src.query, src.fragment)
        )
        return await super().download_temp_bytes(
            download_url=rewritten,
            trace_id=trace_id,
        )


@pytest.mark.asyncio
async def test_4_2_fix1_02_real_media_storage_voice_and_image_download(
    isolated_gateway_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.2-fix1#02: Real media-storage (:8007) temp-link + internal download."""
    monkeypatch.setenv("INTERNAL_API_KEY", INTERNAL_API_KEY)
    _run_migrations(isolated_gateway_test_database)
    await _seed_open_session(isolated_gateway_test_database, "919877770001")

    voice_media_id = await _upload_media(
        category="generated_voice_replies",
        filename="reply.ogg",
        content=_MIN_OGG,
        content_type="audio/ogg",
        idem_key="idem-fix1-voice-1",
    )
    image_media_id = await _upload_media(
        category="chart_images",
        filename="chart.png",
        content=_MIN_PNG,
        content_type="image/png",
        idem_key="idem-fix1-image-1",
    )

    adapter = FakeWhatsAppAdapter(app_secret="app-secret")
    settings = GatewaySettings(
        database_url=isolated_gateway_test_database,
        internal_api_key=INTERNAL_API_KEY,
        admin_api_key="admin-secret",
        media_storage_url=MEDIA_STORAGE_URL,
    )
    app = create_app(settings, adapter_registry=ChannelAdapterRegistry([adapter]))
    app.state.container.send_message._media_storage_client = _HostReachableMediaClient(
        base_url=MEDIA_STORAGE_URL,
        internal_api_key=INTERNAL_API_KEY,
    )
    headers = {
        "X-Internal-Api-Key": INTERNAL_API_KEY,
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": "trc_fix1_02",
        "X-Turn-Id": "trn_fix1_02",
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        rv = await client.post(
            "/v1/messages",
            headers={**headers, "X-Idempotency-Key": "k-fix1-voice"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919877770001",
                "message_type": "voice",
                "media_id": voice_media_id,
                "fallback_text": "fallback",
            },
        )
        ri = await client.post(
            "/v1/messages",
            headers={**headers, "X-Idempotency-Key": "k-fix1-image"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919877770001",
                "message_type": "image",
                "media_id": image_media_id,
                "caption": "Your chart",
            },
        )

    assert rv.status_code == 200
    assert rv.json()["status"] == "Accepted"
    assert rv.json()["data"]["used_text_fallback"] is False
    assert adapter.sent_voices == [("919877770001", _MIN_OGG, "audio/ogg")]

    assert ri.status_code == 200
    assert ri.json()["status"] == "Accepted"
    assert adapter.sent_images == [
        ("919877770001", _MIN_PNG, "image/png", "Your chart")
    ]


@pytest.mark.asyncio
async def test_4_2_fix1_04_real_brain_accepts_all_interactive_reply_envelopes() -> None:
    """4.2-fix1#04: Live conversation-brain (:8004) accepts all 3 interactive types."""
    now = datetime.now(UTC)
    cases: list[tuple[str, dict[str, Any]]] = [
        ("btn", {"reply_type": "button_reply", "id": "b1", "title": "Yes"}),
        (
            "lst",
            {
                "reply_type": "list_reply",
                "id": "s1",
                "title": "Morning",
                "description": "6am-10am",
            },
        ),
        (
            "flw",
            {
                "reply_type": "flow_response",
                "flow_token": "ft_fix1",
                "response_json": {"dob": "1995-05-05"},
            },
        ),
    ]
    async with httpx.AsyncClient(timeout=10.0) as client:
        for idx, (label, stored_reply) in enumerate(cases):
            burst = BurstBuffer(
                burst_id=f"brs_fix1_{idx}",
                channel="whatsapp",
                channel_user_id=f"91987777010{idx}",
                turn_id=f"trn_fix1_{idx}",
                trace_id=f"trc_fix1_{idx}",
                status="collecting",
                item_count=1,
                voice_count=0,
                first_item_at=now,
                last_item_at=now,
                run_at=now,
            )
            item = BurstItem(
                id=f"bit_fix1_{idx}",
                burst_id=burst.burst_id,
                item_index=0,
                provider_message_id=f"wamid.fix1.{label}.{idx}",
                original_modality="interactive",
                text="reply",
                interactive_reply_json=stored_reply,
                arrived_at=now,
            )
            env = build_user_turn_received_envelope(
                event_id=f"evt_fix1_{idx}",
                burst=burst,
                items=[item],
                occurred_at=now,
            )
            r = await client.post(
                f"{BRAIN_URL}/v1/turns",
                headers={
                    "X-Internal-Api-Key": INTERNAL_API_KEY,
                    "X-Caller-Service": "messaging-gateway",
                    "X-Trace-Id": burst.trace_id,
                    "X-Turn-Id": burst.turn_id,
                },
                json=env,
            )
            assert 200 <= r.status_code < 300, (
                f"{label} rejected by conversation-brain: {r.status_code} {r.text}"
            )


@pytest.mark.asyncio
async def test_4_2_fix1_10_text_only_burst_sets_locked_until_preventing_double_claim(
    isolated_gateway_test_database: str,
) -> None:
    """4.2-fix1#10 (integration): Text-only due burst sets locked_until on claim."""
    _run_migrations(isolated_gateway_test_database)
    engine = create_async_engine(isolated_gateway_test_database)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        now = datetime.now(UTC)
        burst_id = "brs_fix1_text_lease"
        async with SqlAlchemyGatewayUnitOfWork(session_factory) as uow:
            await uow.bursts.create_buffer(
                BurstBuffer(
                    burst_id=burst_id,
                    channel="whatsapp",
                    channel_user_id="919877770200",
                    turn_id="trn_fix1_lease",
                    trace_id="trc_fix1_lease",
                    status="collecting",
                    item_count=1,
                    voice_count=0,
                    first_item_at=now - timedelta(seconds=10),
                    last_item_at=now - timedelta(seconds=10),
                    run_at=now - timedelta(seconds=5),
                )
            )
            await uow.bursts.add_item(
                BurstItem(
                    id="bit_fix1_lease_1",
                    burst_id=burst_id,
                    item_index=0,
                    provider_message_id="wamid.fix1.lease.1",
                    original_modality="text",
                    text="hello lease",
                    arrived_at=now - timedelta(seconds=10),
                )
            )
            await uow.commit()

        lease_until = now + timedelta(seconds=60)
        async with SqlAlchemyGatewayUnitOfWork(session_factory) as uow:
            first_claim = await uow.bursts.claim_due_bursts(
                now=now,
                stt_lease_until=lease_until,
                stuck_timeout_sec=180,
                limit=10,
            )
            await uow.commit()

        assert len(first_claim) == 1
        assert first_claim[0][0].locked_until is not None

        async with SqlAlchemyGatewayUnitOfWork(session_factory) as uow:
            second_claim = await uow.bursts.claim_due_bursts(
                now=now,
                stt_lease_until=lease_until,
                stuck_timeout_sec=180,
                limit=10,
            )
            await uow.commit()

        assert second_claim == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_2_fix1_12_live_gateway_container_healthy_and_db_migrated() -> None:
    """4.2-fix1#12: :8001 /healthz & /readyz return 200 and db_gateway has 10 tables."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        rh = await client.get(f"{GATEWAY_URL}/healthz")
        rr = await client.get(f"{GATEWAY_URL}/readyz")
    assert rh.status_code == 200
    assert rr.status_code == 200

    live_db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway",
    )
    engine = create_async_engine(live_db_url)
    try:
        async with engine.connect() as conn:
            res = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version' "
                    "ORDER BY tablename"
                )
            )
            tables = [row[0] for row in res.fetchall()]
    finally:
        await engine.dispose()

    assert len(tables) == 10, f"Expected 10 tables in db_gateway, got {tables}"
