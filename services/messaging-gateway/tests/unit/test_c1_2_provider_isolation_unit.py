"""Unit tests for C1.2: provider isolation, mock channel, AST & invariants.

Covers: CHG-001#4, CHG-001#5, CHG-001#same-2, CHG-001#same-3, CHG-001#same-4.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import FakeWhatsAppAdapter
from messaging_gateway.application.check_reachability_use_case import (
    CheckReachabilityUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.application.send_message_use_case import (
    SendMessageCommand as UseCaseSendCommand,
)
from messaging_gateway.application.send_message_use_case import SendMessageUseCase
from messaging_gateway.application.show_activity_use_case import ShowActivityUseCase
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    OutboundMessage,
    ProviderSendResult,
)
from messaging_gateway.domain.errors import InvalidGatewayInputError
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)
from messaging_gateway.main import create_app
from messaging_gateway.ports.clients import MediaStoreResult
from messaging_gateway.settings import GatewaySettings

SERVICE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = SERVICE_ROOT.parents[1]
SRC_DIR = SERVICE_ROOT / "src" / "messaging_gateway"

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_c1_2",
    "X-Turn-Id": "trn_c1_2",
}

_UNIT_DIR = str(Path(__file__).resolve().parent)
if _UNIT_DIR not in sys.path:
    sys.path.insert(0, _UNIT_DIR)

from test_4_1b_inbound_burst_stt_unit import (  # noqa: E402
    FakeAlertSink,
    FakeGatewayState,
    FakeGatewayUnitOfWork,
    FakeMediaStorageClient,
)


class _MockSmsAdapter:
    """Second mock ChannelAdapter proving zero provider assumptions in core layers."""

    channel_name: str = "sms"

    def __init__(
        self,
        *,
        session_window_hours: int | None = None,
        token: str = "sms-secret-token",
    ) -> None:
        self.session_window_hours = session_window_hours
        self.token = token
        self.sent_texts: list[tuple[str, str]] = []
        self.typing_calls: list[tuple[str, str]] = []
        self.send_counter = 0

    def normalize_user_id(self, raw_id: str) -> str:
        return raw_id.removeprefix("sms:").replace(" ", "").strip().lower()

    def validate_outbound(self, command: SendMessageCommand) -> None:
        if (
            command.message_type == "text"
            and command.text is not None
            and len(command.text) > 160
        ):
            raise InvalidGatewayInputError("SMS text exceeds 160 chars")

    def verify_challenge(self, query_params: Mapping[str, str]) -> str:
        return query_params.get("challenge", "ok")

    def verify_webhook_signature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool:
        _ = raw_body
        lower = {k.lower(): v for k, v in headers.items()}
        return lower.get("x-sms-token") == self.token

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        events: list[NormalizedInboundEvent | NormalizedDeliveryEvent] = []
        for msg in payload.get("messages", []):
            events.append(
                NormalizedInboundEvent(
                    channel=self.channel_name,
                    provider_message_id=str(msg["id"]),
                    channel_user_id=self.normalize_user_id(str(msg["from"])),
                    modality="text",
                    text=str(msg.get("body", "")),
                    arrived_at=datetime.now(UTC),
                )
            )
        return events

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaResolveResult:
        return MediaResolveResult(
            ok=True,
            retryable=False,
            error_code=None,
            source=MediaSourceInfo(
                source_url=f"https://fake.sms.test/media/{provider_media_id}",
                auth_header=f"Bearer {self.token}",
                mime_type="audio/ogg",
            ),
        )

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_texts.append((channel_user_id, text))
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"sms.fake.{self.send_counter}",
        )

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        _ = (channel_user_id, audio_bytes, mime_type)
        self.send_counter += 1
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"sms.fake.{self.send_counter}",
        )

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        _ = (channel_user_id, image_bytes, mime_type, caption)
        self.send_counter += 1
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"sms.fake.{self.send_counter}",
        )

    async def send_interactive(
        self, channel_user_id: str, interactive: InteractivePayload
    ) -> ProviderSendResult:
        _ = (channel_user_id, interactive)
        self.send_counter += 1
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"sms.fake.{self.send_counter}",
        )

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        self.typing_calls.append((channel_user_id, provider_message_id))


class _InMemoryOutboundRepo:
    def __init__(self) -> None:
        self.by_key: dict[str, OutboundMessage] = {}

    async def try_reserve_pending(self, record: OutboundMessage) -> bool:
        if record.idempotency_key in self.by_key:
            return False
        self.by_key[record.idempotency_key] = record
        return True

    async def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> OutboundMessage | None:
        return self.by_key.get(idempotency_key)

    async def update_outcome(
        self,
        message_id: str,
        *,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        response_json: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        for rec in self.by_key.values():
            if rec.message_id == message_id:
                rec.status = status
                rec.provider_message_id = provider_message_id
                rec.used_text_fallback = used_text_fallback
                rec.failure_reason = failure_reason
                rec.response_json = response_json
                rec.updated_at = updated_at
                return

    async def get_by_provider_message_id(
        self, channel: str, provider_message_id: str
    ) -> Any:
        _ = (channel, provider_message_id)
        return None

    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None:
        _ = (message_id, status, failure_reason, updated_at)

    async def prune_older_than(self, cutoff: datetime) -> int:
        _ = cutoff
        return 0


class _StatefulUoW(FakeGatewayUnitOfWork):
    def __init__(
        self, state: FakeGatewayState, outbound_repo: _InMemoryOutboundRepo
    ) -> None:
        super().__init__(state)
        self.outbound: Any = outbound_repo


def _settings() -> GatewaySettings:
    return GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")


@pytest.mark.asyncio
async def test_chg_001_4_mock_sms_provider_works_end_to_end() -> None:
    """CHG-001#4: Second mock channel runs through router, domain & use cases."""
    wa = FakeWhatsAppAdapter(verify_token="vt", app_secret="sec")
    sms = _MockSmsAdapter(session_window_hours=None, token="sms-tok-1")
    registry = ChannelAdapterRegistry([wa, sms])
    app = create_app(_settings(), adapter_registry=registry)

    state = FakeGatewayState()
    outbound_repo = _InMemoryOutboundRepo()
    now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)
    state.sessions[("sms", "alice")] = ChannelSessionState(
        channel="sms",
        channel_user_id="alice",
        last_inbound_at=now - timedelta(hours=72),
        last_activity_at=now - timedelta(hours=72),
        last_inbound_provider_msg_id="sms.in.1",
    )

    container = app.state.container
    container.send_message = SendMessageUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
        container.media_storage_client,
        FakeAlertSink(),
        container.metrics,
        clock=lambda: now,
    )
    container.show_activity = ShowActivityUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
    )
    container.ingest_webhook = IngestWebhookUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
        clock=lambda: now,
        metrics=container.metrics,
    )
    container.check_reachability = CheckReachabilityUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
        clock=lambda: now,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Custom webhook auth header
        bad_auth = await client.post(
            "/v1/webhooks/sms",
            headers={"X-Sms-Token": "wrong"},
            json={"messages": [{"id": "m1", "from": "sms: Alice ", "body": "hi"}]},
        )
        assert bad_auth.status_code == 401

        # C1.2-fix1#04: valid authenticated POST /v1/webhooks/sms succeeds
        ok_webhook = await client.post(
            "/v1/webhooks/sms",
            headers={"X-Sms-Token": "sms-tok-1"},
            json={"messages": [{"id": "m1", "from": "sms: Alice ", "body": "hi"}]},
        )
        assert ok_webhook.status_code == 200
        assert ok_webhook.json()["status"] == "Success"

        # C1.2-fix1#04: reachability uses normalized ID & None window
        reach = await client.get(
            "/v1/users/sms/sms:%20Alice%20/reachability",
            headers=INTERNAL_HEADERS,
        )
        assert reach.status_code == 200
        reach_data = reach.json()["data"]
        assert reach_data["reachable"] is True
        assert reach_data["reason"] == "Window Open"

        # Custom send within 160 chars succeeds even though last inbound was 72h ago
        ok_send = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "sms-k-1"},
            json={
                "channel": "sms",
                "channel_user_id": "sms: Alice ",
                "message_type": "text",
                "text": "Hello from SMS",
            },
        )
        assert ok_send.status_code == 200
        assert ok_send.json()["status"] == "Accepted"
        assert sms.sent_texts == [("alice", "Hello from SMS")]

        # Custom 160-char outbound limit enforced -> 400 Invalid Input
        too_long = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Idempotency-Key": "sms-k-2"},
            json={
                "channel": "sms",
                "channel_user_id": "sms: Alice ",
                "message_type": "text",
                "text": "x" * 161,
            },
        )
        assert too_long.status_code == 400
        assert too_long.json()["status"] == "Invalid Input"

        # Typing activity routed to sms adapter
        typing = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "sms", "channel_user_id": "sms: Alice "},
        )
        assert typing.status_code == 200
        assert sms.typing_calls == [("alice", "m1")]

    # FetchVoiceMediaUseCase uses channel-derived idempotency key "sms-voice:..."
    media_client = FakeMediaStorageClient(
        MediaStoreResult(status="Success", media_id="med_sms_1")
    )
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_sms_1",
            channel="sms",
            channel_user_id="alice",
            turn_id="trn_sms_1",
            trace_id="trc_sms_1",
            status="collecting",
            item_count=1,
            voice_count=1,
            first_item_at=now,
            last_item_at=now,
            run_at=now + timedelta(seconds=10),
        )
    )
    state.items.append(
        BurstItem(
            id="bit_sms_1",
            burst_id="brs_sms_1",
            item_index=0,
            provider_message_id="sms.voice.99",
            original_modality="voice",
            provider_media_id="media_sms_99",
            media_fetch_status="pending",
            arrived_at=now,
        )
    )
    fetch_uc = FetchVoiceMediaUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        registry,
        media_client,
        clock=lambda: now,
    )
    await fetch_uc.execute_once()
    assert len(media_client.calls) == 1
    assert media_client.calls[0]["idempotency_key"] == "sms-voice:sms.voice.99"


@pytest.mark.asyncio
async def test_chg_001_4_custom_session_window_hours_12() -> None:
    """CHG-001#4: Custom session_window_hours=12 closes window after 13 hours."""
    sms = _MockSmsAdapter(session_window_hours=12, token="sms-tok-1")
    registry = ChannelAdapterRegistry([sms])
    state = FakeGatewayState()
    outbound_repo = _InMemoryOutboundRepo()
    now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)
    state.sessions[("sms", "bob")] = ChannelSessionState(
        channel="sms",
        channel_user_id="bob",
        last_inbound_at=now - timedelta(hours=13),
        last_activity_at=now - timedelta(hours=13),
    )

    send_uc = SendMessageUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
        FakeMediaStorageClient(),
        FakeAlertSink(),
        GatewayMetrics(),
        clock=lambda: now,
    )
    result = await send_uc.execute(
        UseCaseSendCommand(
            idempotency_key="sms-win-1",
            trace_id="trc_win_1",
            turn_id="trn_win_1",
            channel="sms",
            channel_user_id="bob",
            message_type="text",
            text="Too late",
        )
    )
    assert result["status"] == "Window Closed"
    assert sms.sent_texts == []


def test_chg_001_5_provider_isolation_ast_and_import_linter() -> None:
    """CHG-001#5: Zero whatsapp imports/literals outside whatsapp/ & bootstrap.py."""
    legacy_adapter = SRC_DIR / "adapters" / "providers" / "whatsapp_adapter.py"
    legacy_fake = SRC_DIR / "adapters" / "providers" / "fake_whatsapp_adapter.py"
    assert not legacy_adapter.exists(), f"Legacy file must be deleted: {legacy_adapter}"
    assert not legacy_fake.exists(), f"Legacy file must be deleted: {legacy_fake}"

    whatsapp_dir = (SRC_DIR / "adapters" / "providers" / "whatsapp").resolve()
    bootstrap_file = (SRC_DIR / "bootstrap.py").resolve()

    bad_imports: list[str] = []
    bad_literals: list[str] = []

    for py_file in SRC_DIR.rglob("*.py"):
        resolved = py_file.resolve()
        if resolved == bootstrap_file or whatsapp_dir in resolved.parents:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "adapters.providers.whatsapp" in alias.name:
                        bad_imports.append(f"{py_file}:{node.lineno}: {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if "adapters.providers.whatsapp" in node.module:
                    bad_imports.append(f"{py_file}:{node.lineno}: {node.module}")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value == "whatsapp"
            ):
                bad_literals.append(f"{py_file}:{node.lineno}")

    assert not bad_imports, f"Forbidden whatsapp imports: {bad_imports}"
    assert not bad_literals, f"Hardcoded 'whatsapp' literals: {bad_literals}"

    proc = subprocess.run(
        ["uv", "run", "lint-imports"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"import-linter failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )


@pytest.mark.asyncio
async def test_chg_001_same_2_blocklist_window_and_uncertain_safety() -> None:
    """CHG-001#same-2: Blocklist, 24h window & Uncertain timeout safety hold."""

    class _TimeoutWhatsAppAdapter(FakeWhatsAppAdapter):
        async def send_text(
            self, channel_user_id: str, text: str
        ) -> ProviderSendResult:
            self.sent_texts.append((channel_user_id, text))
            return ProviderSendResult(
                status="Uncertain",
                failure_reason="provider_timeout",
            )

    wa = _TimeoutWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    state = FakeGatewayState()
    outbound_repo = _InMemoryOutboundRepo()
    now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)

    send_uc = SendMessageUseCase(
        lambda: _StatefulUoW(state, outbound_repo),
        registry,
        FakeMediaStorageClient(),
        FakeAlertSink(),
        GatewayMetrics(),
        clock=lambda: now,
    )

    # 1. Blocklist wins
    state.blocklist["919876543210"] = BlocklistEntry(
        id="blk_1", channel_user_id="919876543210", reason="spam", created_by="ops"
    )
    state.allowlist["919876543210"] = AllowlistEntry(
        id="alw_1", channel_user_id="919876543210", is_tester=True, updated_by="ops"
    )
    blocked = await send_uc.execute(
        UseCaseSendCommand(
            idempotency_key="wa-blk-1",
            trace_id="trc_1",
            turn_id="trn_1",
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            text="Blocked msg",
        )
    )
    assert blocked["status"] == "Failed"
    assert blocked["error"]["code"] == "Blocked"
    assert wa.sent_texts == []

    # 2. 24h window closed
    state.blocklist.clear()
    state.sessions[("whatsapp", "919876543210")] = ChannelSessionState(
        channel="whatsapp",
        channel_user_id="919876543210",
        last_inbound_at=now - timedelta(hours=25),
        last_activity_at=now - timedelta(hours=25),
    )
    closed = await send_uc.execute(
        UseCaseSendCommand(
            idempotency_key="wa-win-1",
            trace_id="trc_2",
            turn_id="trn_2",
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            text="Window closed",
        )
    )
    assert closed["status"] == "Window Closed"
    assert wa.sent_texts == []

    # 3. Uncertain timeout never retried
    state.sessions[("whatsapp", "919876543210")].last_inbound_at = now - timedelta(
        minutes=5
    )
    uncertain = await send_uc.execute(
        UseCaseSendCommand(
            idempotency_key="wa-unc-1",
            trace_id="trc_3",
            turn_id="trn_3",
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            text="Timeout test",
        )
    )
    assert uncertain["status"] == "Uncertain"
    assert len(wa.sent_texts) == 1


@pytest.mark.asyncio
async def test_chg_001_same_3_fetch_voice_media_handles_resolve_failure_and_ok() -> (
    None
):
    """CHG-001#same-3: ok=False marks failed + notice; ok=True uses whatsapp-voice:."""
    wa = FakeWhatsAppAdapter()
    registry = ChannelAdapterRegistry([wa])
    state = FakeGatewayState()
    media_client = FakeMediaStorageClient(
        MediaStoreResult(status="Success", media_id="med_wa_ok")
    )
    now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)

    # Burst 1: forced failure -> ok=False
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_wa_fail",
            channel="whatsapp",
            channel_user_id="911111111111",
            turn_id="trn_f1",
            trace_id="trc_f1",
            status="collecting",
            item_count=1,
            voice_count=1,
            first_item_at=now,
            last_item_at=now,
            run_at=now,
        )
    )
    state.items.append(
        BurstItem(
            id="bit_wa_fail",
            burst_id="brs_wa_fail",
            item_index=0,
            provider_message_id="wamid.fail.1",
            original_modality="voice",
            provider_media_id="force_media_fetch_error_invalid",
            media_fetch_status="pending",
            arrived_at=now,
        )
    )
    # Burst 2: success -> ok=True
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_wa_ok",
            channel="whatsapp",
            channel_user_id="912222222222",
            turn_id="trn_ok1",
            trace_id="trc_ok1",
            status="collecting",
            item_count=1,
            voice_count=1,
            first_item_at=now,
            last_item_at=now,
            run_at=now,
        )
    )
    state.items.append(
        BurstItem(
            id="bit_wa_ok",
            burst_id="brs_wa_ok",
            item_index=0,
            provider_message_id="wamid.ok.1",
            original_modality="voice",
            provider_media_id="media_ok_1",
            media_fetch_status="pending",
            arrived_at=now,
        )
    )

    fetch_uc = FetchVoiceMediaUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        registry,
        media_client,
        clock=lambda: now,
    )
    await fetch_uc.execute_once()

    fail_item = next(it for it in state.items if it.id == "bit_wa_fail")
    assert fail_item.media_fetch_status == "failed"
    assert any(uid == "911111111111" for uid, _ in wa.sent_texts)

    ok_item = next(it for it in state.items if it.id == "bit_wa_ok")
    assert ok_item.media_fetch_status == "stored"
    assert len(media_client.calls) == 1
    assert media_client.calls[0]["idempotency_key"] == "whatsapp-voice:wamid.ok.1"


@pytest.mark.asyncio
async def test_chg_001_same_4_show_activity_tolerates_typing_error() -> None:
    """CHG-001#same-4: mark_read_and_typing errors are tolerated (best-effort)."""

    class _FailingTypingAdapter(FakeWhatsAppAdapter):
        async def mark_read_and_typing(
            self, channel_user_id: str, provider_message_id: str
        ) -> None:
            _ = (channel_user_id, provider_message_id)
            raise RuntimeError("typing endpoint down")

    registry = ChannelAdapterRegistry([_FailingTypingAdapter()])
    app = create_app(_settings(), adapter_registry=registry)
    state = FakeGatewayState()
    now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)
    state.sessions[("whatsapp", "919876543210")] = ChannelSessionState(
        channel="whatsapp",
        channel_user_id="919876543210",
        last_inbound_at=now,
        last_activity_at=now,
        last_inbound_provider_msg_id="wamid.in.1",
    )
    app.state.container.show_activity = ShowActivityUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        registry,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/activity/typing",
            headers=INTERNAL_HEADERS,
            json={"channel": "whatsapp", "channel_user_id": "919876543210"},
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "Success"
    # C1.2-fix1#01: typing endpoint must report sent=False when provider error is caught
    assert resp.json()["data"]["sent"] is False
