"""Unit tests for Task 4.2-fix1: media auth headers, canonical interactive_reply,
GatewayMetrics wiring, WhatsAppAdapter.send_interactive fields/limits & DB timeout.

Covers: 4.2-fix1#01, 4.2-fix1#03 (unit), 4.2-fix1#07, 4.2-fix1#08, 4.2-fix1#10 (unit).
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.adapter import (
    WhatsAppAdapter,
)
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.adapters.providers.whatsapp.payloads import (
    validate_whatsapp_outbound,
)
from messaging_gateway.adapters.providers.whatsapp.webhook import (
    parse_whatsapp_webhook,
)
from messaging_gateway.application.flush_burst_use_case import FlushBurstUseCase
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.entities import (
    BurstBuffer,
    BurstItem,
)
from messaging_gateway.domain.errors import InvalidGatewayInputError
from messaging_gateway.domain.messages import (
    InteractiveButtonItem,
    InteractiveButtonsPayload,
    InteractiveCtaUrlPayload,
    InteractiveFlowFormPayload,
    InteractiveListItem,
    InteractiveListPayload,
    SendMessageCommand,
)
from messaging_gateway.domain.rules import (
    build_user_turn_received_envelope,
)
from messaging_gateway.ports.clients import SttResult

_UNIT_DIR = str(Path(__file__).resolve().parent)
if _UNIT_DIR not in sys.path:
    sys.path.insert(0, _UNIT_DIR)

from test_4_1b_inbound_burst_stt_unit import (  # noqa: E402
    FakeGatewayState,
    FakeGatewayUnitOfWork,
    FakeVoiceSpeechClient,
)


@pytest.mark.asyncio
async def test_4_2_fix1_01_download_temp_bytes_sends_internal_auth_headers() -> None:
    """4.2-fix1#01: download_temp_bytes includes X-Internal-Api-Key, Caller, Trace."""
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            content=b"OggS-test-bytes",
            headers={"content-type": "audio/ogg"},
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = HttpMediaStorageClient(
            base_url="http://media-storage:8007",
            internal_api_key="k-int",
            caller_service="messaging-gateway",
            http_client=http_client,
        )
        res = await client.download_temp_bytes(
            download_url="http://media-storage:8007/v1/internal/download/tok_1",
            trace_id="tr_1",
        )

    assert res.ok is True
    assert res.data == b"OggS-test-bytes"
    assert len(captured) == 1
    req = captured[0]
    assert req.url.path == "/v1/internal/download/tok_1"
    assert req.headers.get("X-Internal-Api-Key") == "k-int"
    assert req.headers.get("X-Caller-Service") == "messaging-gateway"
    assert req.headers.get("X-Trace-Id") == "tr_1"


def test_4_2_fix1_03_interactive_reply_canonical_brain_schema() -> None:
    """4.2-fix1#03: interactive_reply uses canonical conversation-brain.yaml shape."""
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    ts = str(int(now.timestamp()))

    parsed = parse_whatsapp_webhook(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "waba_1",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "messages": [
                                    {
                                        "from": "919876543210",
                                        "id": "wamid.btn",
                                        "timestamp": ts,
                                        "type": "interactive",
                                        "interactive": {
                                            "type": "button_reply",
                                            "button_reply": {
                                                "id": "btn_yes",
                                                "title": "Yes",
                                            },
                                        },
                                    },
                                    {
                                        "from": "919876543210",
                                        "id": "wamid.lst",
                                        "timestamp": ts,
                                        "type": "interactive",
                                        "interactive": {
                                            "type": "list_reply",
                                            "list_reply": {
                                                "id": "slot_1",
                                                "title": "Morning",
                                                "description": "6am-10am",
                                            },
                                        },
                                    },
                                    {
                                        "from": "919876543210",
                                        "id": "wamid.flw",
                                        "timestamp": ts,
                                        "type": "interactive",
                                        "interactive": {
                                            "type": "nfm_reply",
                                            "nfm_reply": {
                                                "response_json": json.dumps(
                                                    {
                                                        "flow_token": "ft_123",
                                                        "dob": "1995-05-05",
                                                    }
                                                ),
                                            },
                                        },
                                    },
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    )
    assert len(parsed) == 3
    btn_ev, lst_ev, flow_ev = parsed
    assert btn_ev.interactive_reply == {  # type: ignore[union-attr]
        "reply_type": "button_reply",
        "id": "btn_yes",
        "title": "Yes",
    }
    assert lst_ev.interactive_reply == {  # type: ignore[union-attr]
        "reply_type": "list_reply",
        "id": "slot_1",
        "title": "Morning",
        "description": "6am-10am",
    }
    assert flow_ev.interactive_reply["reply_type"] == "flow_response"  # type: ignore[index,union-attr]
    assert flow_ev.interactive_reply["flow_token"] == "ft_123"  # type: ignore[index,union-attr]

    burst = BurstBuffer(
        burst_id="brs_1",
        channel="whatsapp",
        channel_user_id="919876543210",
        turn_id="trn_1",
        trace_id="trc_1",
        status="collecting",
        item_count=1,
        voice_count=0,
        first_item_at=now,
        last_item_at=now,
        run_at=now,
    )
    item = BurstItem(
        id="bit_1",
        burst_id="brs_1",
        item_index=0,
        provider_message_id="wamid.1",
        original_modality="interactive",
        text="Yes",
        interactive_reply_json={
            "reply_type": "button_reply",
            "id": "btn_yes",
            "title": "Yes",
        },
        arrived_at=now,
    )
    env = build_user_turn_received_envelope(
        event_id="evt_1",
        burst=burst,
        items=[item],
        occurred_at=now,
    )
    assert env["payload"]["items"][0]["interactive_reply"] == {
        "reply_type": "button_reply",
        "id": "btn_yes",
        "title": "Yes",
    }


def _wa_text(sender: str, msg_id: str, body: str, ts: int) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "entry-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [
                                {
                                    "from": sender,
                                    "id": msg_id,
                                    "timestamp": str(ts),
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


@pytest.mark.asyncio
async def test_4_2_fix1_07_gateway_metrics_wired_for_all_7_counters() -> None:
    """4.2-fix1#07: All 7 inbound/burst/STT metrics increment when wired."""
    state = FakeGatewayState()
    adapter = FakeWhatsAppAdapter()
    metrics = GatewayMetrics()
    now = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    ts = int(now.timestamp())

    ingest = IngestWebhookUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        clock=lambda: now,
        metrics=metrics,
    )

    # 1. Valid text -> inbound_received += 1
    await ingest.execute("whatsapp", _wa_text("919876543210", "wamid.m1", "hi", ts))
    # 2. Duplicate wamid -> inbound_deduped += 1
    await ingest.execute("whatsapp", _wa_text("919876543210", "wamid.m1", "hi", ts))

    # 3. Blocked user -> inbound_blocked += 1
    async with FakeGatewayUnitOfWork(state) as uow:
        await uow.blocklist.upsert("919800000099", "spam", "op_1")
    await ingest.execute("whatsapp", _wa_text("919800000099", "wamid.m2", "hi", ts))

    # 4. Paused -> inbound_paused += 1
    state.config["global_pause_enabled"] = True
    await ingest.execute("whatsapp", _wa_text("919876543211", "wamid.m3", "hi", ts))
    state.config["global_pause_enabled"] = False

    # 5. Flush bursts: 1 failing voice burst (stt_succeeded + stt_failed) +
    #    1 text-only burst that completes (bursts_flushed)
    state.buffers.clear()
    state.items.clear()
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_txt_1",
            channel="whatsapp",
            channel_user_id="919876543212",
            turn_id="trn_txt_1",
            trace_id="trc_txt_1",
            status="collecting",
            item_count=1,
            voice_count=0,
            first_item_at=now,
            last_item_at=now,
            run_at=now,
        )
    )
    state.items.append(
        BurstItem(
            id="bit_txt_1",
            burst_id="brs_txt_1",
            item_index=0,
            provider_message_id="wamid.t1",
            original_modality="text",
            text="hello",
            media_fetch_status="stored",
            arrived_at=now,
        )
    )
    state.buffers.append(
        BurstBuffer(
            burst_id="brs_stt_1",
            channel="whatsapp",
            channel_user_id="919876543210",
            turn_id="trn_stt_1",
            trace_id="trc_stt_1",
            status="collecting",
            item_count=2,
            voice_count=2,
            first_item_at=now,
            last_item_at=now,
            run_at=now,
        )
    )
    state.items.append(
        BurstItem(
            id="bit_ok",
            burst_id="brs_stt_1",
            item_index=0,
            provider_message_id="wamid.v1",
            original_modality="voice",
            media_fetch_status="fetched",
            audio_media_id="med_ok",
            arrived_at=now,
        )
    )
    state.items.append(
        BurstItem(
            id="bit_fail",
            burst_id="brs_stt_1",
            item_index=1,
            provider_message_id="wamid.v2",
            original_modality="voice",
            media_fetch_status="fetched",
            audio_media_id="med_fail",
            arrived_at=now,
        )
    )
    stt = FakeVoiceSpeechClient(
        results_by_media_id={
            "med_ok": SttResult(
                status="Success",
                transcript="namaste",
                detected_language="hi",
                audio_duration_sec=2.0,
            ),
            "med_fail": SttResult(
                status="Error",
                error_code="PROVIDER_ERROR",
                error_message="boom",
            ),
        }
    )
    flush = FlushBurstUseCase(
        lambda: FakeGatewayUnitOfWork(state),
        ChannelAdapterRegistry([adapter]),
        stt,
        clock=lambda: now,
        metrics=metrics,
    )
    await flush.execute_once()

    snap = metrics.snapshot()
    assert snap["inbound_received"] >= 1
    assert snap["inbound_deduped"] >= 1
    assert snap["inbound_blocked"] >= 1
    assert snap["inbound_paused"] >= 1
    assert snap["bursts_flushed"] >= 1
    assert snap["stt_succeeded"] >= 1
    assert snap["stt_failed"] >= 1


@pytest.mark.asyncio
async def test_4_2_fix1_08_send_interactive_fields_and_validation() -> None:
    """4.2-fix1#08: Preserve header/footer/flow fields, validate subtype/limits."""
    sent_payloads: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"messages": [{"id": f"wamid.out.{len(sent_payloads)}"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        adapter = WhatsAppAdapter(
            app_secret="sec",
            access_token="tok",
            phone_number_id="12345",
            http_client=client,
        )
        # (a) buttons with header_text & footer_text
        res_btn = await adapter.send_interactive(
            "919876543210",
            InteractiveButtonsPayload(
                subtype="buttons",
                header_text="Header!",
                body_text="Choose one",
                footer_text="Footer!",
                buttons=[InteractiveButtonItem(id="b1", title="Yes")],
            ),
        )
        assert res_btn.status == "Accepted"
        btn_interactive = sent_payloads[-1]["interactive"]
        assert btn_interactive.get("header") == {"type": "text", "text": "Header!"}
        assert btn_interactive.get("footer") == {"text": "Footer!"}

        # (a) list with header_text & footer_text
        res_lst = await adapter.send_interactive(
            "919876543210",
            InteractiveListPayload(
                subtype="list",
                header_text="Pick",
                body_text="Slots",
                footer_text="IST",
                list_button_text="View",
                list_items=[InteractiveListItem(id="s1", title="Morning")],
            ),
        )
        assert res_lst.status == "Accepted"
        lst_interactive = sent_payloads[-1]["interactive"]
        assert lst_interactive.get("header") == {"type": "text", "text": "Pick"}
        assert lst_interactive.get("footer") == {"text": "IST"}

        # (a) flow_form with flow_token, flow_screen, flow_data
        res_flow = await adapter.send_interactive(
            "919876543210",
            InteractiveFlowFormPayload(
                subtype="flow_form",
                body_text="Fill birth details",
                flow_id="flow_1",
                flow_cta="Open",
                flow_token="tok_flow_1",
                flow_screen="BIRTH_SCREEN",
                flow_data={"lang": "hi"},
            ),
        )
        assert res_flow.status == "Accepted"
        params = sent_payloads[-1]["interactive"]["action"]["parameters"]
        assert params.get("flow_token") == "tok_flow_1"
        assert params.get("flow_action_payload") == {
            "screen": "BIRTH_SCREEN",
            "data": {"lang": "hi"},
        }

        # (b) unknown subtype raises explicit error instead of falling through to flow
        with pytest.raises((InvalidGatewayInputError, ValueError, TypeError)):
            await adapter.send_interactive(
                "919876543210",
                {"subtype": "unknown_widget", "body_text": "nope"},  # type: ignore[arg-type]
            )

    # (c) validate_whatsapp_outbound checks list_button_text, cta_display_text,
    # button/list item id & title
    with pytest.raises(InvalidGatewayInputError):
        validate_whatsapp_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveListPayload(
                    subtype="list",
                    body_text="Pick",
                    list_button_text="x" * 21,
                    list_items=[InteractiveListItem(id="s1", title="One")],
                ),
            )
        )
    with pytest.raises(InvalidGatewayInputError):
        validate_whatsapp_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveCtaUrlPayload(
                    subtype="cta_url",
                    body_text="Pay",
                    cta_display_text="x" * 21,
                    cta_url="https://example.com",
                ),
            )
        )
    with pytest.raises(InvalidGatewayInputError):
        validate_whatsapp_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveButtonsPayload(
                    subtype="buttons",
                    body_text="Pick",
                    buttons=[InteractiveButtonItem(id="b1", title="x" * 21)],
                ),
            )
        )
    with pytest.raises(InvalidGatewayInputError):
        validate_whatsapp_outbound(
            SendMessageCommand(
                channel="whatsapp",
                channel_user_id="919876543210",
                message_type="interactive",
                interactive=InteractiveListPayload(
                    subtype="list",
                    body_text="Pick",
                    list_button_text="Open",
                    list_items=[InteractiveListItem(id="s1", title="x" * 25)],
                ),
            )
        )


def test_4_2_fix1_10_bootstrap_db_connect_timeout_is_5() -> None:
    """4.2-fix1#10 (unit): bootstrap.py configures DB connect_args timeout == 5."""
    bootstrap_path = (
        Path(__file__).resolve().parents[2] / "src/messaging_gateway/bootstrap.py"
    )
    text = bootstrap_path.read_text(encoding="utf-8")
    assert 'connect_args={"timeout": 5}' in text or '"timeout": 5' in text
