"""Contract tests for Task 4.1b: SignalEnvelope & internal HTTP clients.

Covers: 4.1b-19, 4.1b-20.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.clients.brain_client import (
    HttpConversationBrainClient,
)
from messaging_gateway.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from messaging_gateway.adapters.clients.voice_speech_client import (
    HttpVoiceSpeechClient,
)
from shared.envelope import SignalEnvelope


@pytest.mark.asyncio
async def test_4_1b_19_signal_envelope_and_brain_callback_headers() -> None:
    """4.1b-19: POST /v1/turns carries exact SignalEnvelope and required headers."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"status": "Success"})

    signal: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": "evt_019contract",
        "event_type": "user.turn.received",
        "occurred_at": "2026-12-27T10:00:00Z",
        "trace_id": "trc_019contract",
        "turn_id": "trn_019contract",
        "payload": {
            "turn_id": "trn_019contract",
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "is_burst_combined": True,
            "received_at": "2026-12-27T10:00:00Z",
            "items": [
                {
                    "item_index": 0,
                    "original_modality": "text",
                    "text": "Namaste",
                    "detected_language": None,
                    "audio_media_id": None,
                    "audio_duration_sec": None,
                    "interactive_reply": None,
                    "arrived_at": "2026-12-27T09:59:50Z",
                },
                {
                    "item_index": 1,
                    "original_modality": "voice",
                    "text": "Meri shaadi kab hogi",
                    "detected_language": "hinglish",
                    "audio_media_id": "med_019abc",
                    "audio_duration_sec": 6.4,
                    "interactive_reply": None,
                    "arrived_at": "2026-12-27T09:59:55Z",
                },
                {
                    "item_index": 2,
                    "original_modality": "interactive",
                    "text": "Yes",
                    "detected_language": None,
                    "audio_media_id": None,
                    "audio_duration_sec": None,
                    "interactive_reply": {
                        "subtype": "button_reply",
                        "id": "btn_yes",
                        "title": "Yes",
                    },
                    "arrived_at": "2026-12-27T09:59:58Z",
                },
            ],
        },
    }
    SignalEnvelope[dict[str, Any]].model_validate(signal)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = HttpConversationBrainClient(
            base_url="http://conversation-brain:8004",
            internal_api_key="internal-secret",
            http_client=http_client,
        )
        result = await client.deliver_signal(
            target_path="/v1/turns",
            payload_json=signal,
            event_id="evt_019contract",
            trace_id="trc_019contract",
            turn_id="trn_019contract",
        )

    assert result.ok is True
    assert result.status_code == 200
    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert str(req.url) == "http://conversation-brain:8004/v1/turns"
    assert req.headers["X-Internal-Api-Key"] == "internal-secret"
    assert req.headers["X-Caller-Service"] == "messaging-gateway"
    assert req.headers["X-Trace-Id"] == "trc_019contract"
    assert req.headers["X-Turn-Id"] == "trn_019contract"
    assert req.headers["X-Idempotency-Key"] == "evt_019contract"
    assert json.loads(req.content) == signal


@pytest.mark.asyncio
async def test_4_1b_20_media_storage_and_voice_speech_client_contracts() -> None:
    """4.1b-20: Clients match media-storage.yaml and voice-speech.yaml envelopes."""
    media_requests: list[httpx.Request] = []
    media_responses = [
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"media_id": "med_ok_1"},
                "error": None,
                "trace_id": "trc_m1",
            },
        ),
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Storage Unavailable",
                "data": None,
                "error": {"code": "Storage Unavailable", "message": "down"},
                "trace_id": "trc_m2",
            },
        ),
    ]

    def media_handler(request: httpx.Request) -> httpx.Response:
        media_requests.append(request)
        return media_responses.pop(0)

    stt_requests: list[httpx.Request] = []
    stt_responses = [
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "transcript": "Namaste",
                    "detected_language": "hindi",
                    "audio_duration_sec": 3.5,
                },
                "error": None,
                "trace_id": "trc_s1",
            },
        ),
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Needs Clarification",
                "data": None,
                "error": {"code": "Needs Clarification", "message": "unclear"},
                "trace_id": "trc_s2",
            },
        ),
        httpx.Response(
            429,
            json={
                "schema_version": "1.0",
                "status": "Budget Exceeded",
                "data": None,
                "error": {"code": "Budget Exceeded", "message": "cap hit"},
                "trace_id": "trc_s3",
            },
        ),
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Provider Failed / Retry Exhausted",
                "data": None,
                "error": {
                    "code": "Provider Failed / Retry Exhausted",
                    "message": "exhausted",
                },
                "trace_id": "trc_s4",
            },
        ),
    ]

    def stt_handler(request: httpx.Request) -> httpx.Response:
        stt_requests.append(request)
        return stt_responses.pop(0)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(media_handler)
    ) as media_http:
        media_client = HttpMediaStorageClient(
            base_url="http://media-storage:8007",
            internal_api_key="media-key",
            http_client=media_http,
        )
        ok_res = await media_client.store_media_from_url(
            category="user_voice_notes",
            source_url="https://wa.test/media/1",
            source_auth_header="Bearer wa-tok",
            file_type="audio/ogg",
            idempotency_key="whatsapp-voice:wamid.1",
            trace_id="trc_m1",
        )
        err_res = await media_client.store_media_from_url(
            category="user_voice_notes",
            source_url="https://wa.test/media/2",
            source_auth_header="Bearer wa-tok",
            file_type="audio/ogg",
            idempotency_key="whatsapp-voice:wamid.2",
            trace_id="trc_m2",
        )

    assert ok_res.status == "Success"
    assert ok_res.media_id == "med_ok_1"
    assert err_res.status == "Storage Unavailable"
    assert str(media_requests[0].url) == "http://media-storage:8007/v1/media"
    assert media_requests[0].headers["X-Internal-Api-Key"] == "media-key"
    assert media_requests[0].headers["X-Caller-Service"] == "messaging-gateway"
    assert media_requests[0].headers["X-Idempotency-Key"] == "whatsapp-voice:wamid.1"
    assert media_requests[0].headers["X-Trace-Id"] == "trc_m1"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(stt_handler)
    ) as stt_http:
        stt_client = HttpVoiceSpeechClient(
            base_url="http://voice-speech:8002",
            internal_api_key="voice-key",
            http_client=stt_http,
        )
        r1 = await stt_client.transcribe(
            audio_media_id="med_1", turn_id="trn_1", part_index=0, trace_id="trc_s1"
        )
        r2 = await stt_client.transcribe(
            audio_media_id="med_2", turn_id="trn_1", part_index=1, trace_id="trc_s2"
        )
        r3 = await stt_client.transcribe(
            audio_media_id="med_3", turn_id="trn_1", part_index=2, trace_id="trc_s3"
        )
        r4 = await stt_client.transcribe(
            audio_media_id="med_4", turn_id="trn_1", part_index=3, trace_id="trc_s4"
        )

    assert r1.status == "Success"
    assert r1.transcript == "Namaste"
    assert r1.detected_language == "hindi"
    assert r1.audio_duration_sec == 3.5
    assert r2.status == "Needs Clarification"
    assert r3.status == "Budget Exceeded"
    assert r4.status == "Provider Failed / Retry Exhausted"
    assert str(stt_requests[0].url) == "http://voice-speech:8002/v1/stt"
    assert stt_requests[0].headers["X-Internal-Api-Key"] == "voice-key"
    assert stt_requests[0].headers["X-Caller-Service"] == "messaging-gateway"
    assert stt_requests[0].headers["X-Trace-Id"] == "trc_s1"
    body = json.loads(stt_requests[0].content)
    assert body["audio_media_id"] == "med_1"
    assert body["turn_id"] == "trn_1"
    assert body["part_index"] == 0
