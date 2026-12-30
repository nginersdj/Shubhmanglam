"""Contract tests for C2.3b: Opt-in Goal-Guided Responder (`goal_guided`).

Covers approved cases:
- C2.3b#2: OpenAPI spec & PATCH /v1/admin/users/{user_id}/routing contract
- C2.3b#3: Prompt registry template, schema, task_type & structlog metadata
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog.testing
import yaml
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.prompts import schemas as prompt_schemas
from conversation_brain.domain.prompts.registry import PromptKey, render_prompt
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = (
    REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "conversation-brain.yaml"
)
INTERNAL_KEY = "test-internal-key-c2-3b"
ADMIN_KEY = "test-admin-key-c2-3b"


async def test_c2_3b_02_routing_endpoint_and_openapi_accept_goal_guided(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.3b#2: OpenAPI & routing PATCH accept goal_guided."""
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    routing_schema = spec["paths"]["/v1/admin/users/{user_id}/routing"]["patch"][
        "requestBody"
    ]["content"]["application/json"]["schema"]
    flow_enum = routing_schema["properties"]["flow_override"]["enum"]
    assert "goal_guided" in flow_enum

    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
    )
    store.states[uid] = ConversationState(user_id=uid)
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(DEFAULT_RUNTIME_CONFIG),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    settings = BrainSettings(
        internal_api_key=INTERNAL_KEY,
        admin_api_key=ADMIN_KEY,
        enable_workers=False,
    )

    async def _db_ok() -> bool:
        return True

    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        db_healthcheck=_db_ok,
    )
    transport = httpx.ASGITransport(app=app)
    headers = {
        "X-Admin-Api-Key": ADMIN_KEY,
        "X-Operator-Id": "op_c2_3b",
        "X-Trace-Id": "trc_c2_3b_02",
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ok = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "goal_guided"},
            headers=headers,
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["status"] == "Success"
        assert body["data"]["flow_override"] == "goal_guided"

        bad = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "unknown_flow"},
            headers=headers,
        )
        assert bad.status_code == 422
        assert bad.json()["error"] is not None


async def test_c2_3b_03_goal_guided_prompt_registry_schema_and_logging() -> None:
    """Case C2.3b#3: PromptKey, template, schema, task_type & structlog fields."""
    assert "GOAL_GUIDED_RESPONDER" in PromptKey.__members__, (
        "PromptKey.GOAL_GUIDED_RESPONDER missing in domain/prompts/registry.py"
    )
    key = PromptKey["GOAL_GUIDED_RESPONDER"]
    assert key.value == "goal_guided_responder"

    assert hasattr(prompt_schemas, "GOAL_GUIDED_OUTPUT_SCHEMA"), (
        "GOAL_GUIDED_OUTPUT_SCHEMA must be defined in domain/prompts/schemas.py"
    )
    schema: dict[str, Any] = prompt_schemas.GOAL_GUIDED_OUTPUT_SCHEMA
    required_fields = set(schema.get("required", ()))
    expected_fields = {
        "reply_text",
        "extracted_slots",
        "detour_handled",
        "selected_buttons",
        "goal_signal",
    }
    assert expected_fields.issubset(required_fields)

    spec = render_prompt(key)
    assert spec.prompt_id == "goal_guided_responder"
    assert spec.version
    assert spec.task_type == "live_agent"
    assert spec.expected_output_format == "structured_json"
    assert spec.output_schema is not None
    assert expected_fields.issubset(set(spec.output_schema.get("required", ())))

    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="goal_guided",
        reply_mode="text",
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    tid = generate_id("trn_")
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "items": [{"type": "text", "text": "Namaste, mera naam Rohan hai"}],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste Rohan ji, apni janm tithi batayein.",
                "extracted_slots": {"display_name": "Rohan"},
                "detour_handled": False,
                "selected_buttons": [],
                "goal_signal": "continue",
            },
        }
    ]
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(DEFAULT_RUNTIME_CONFIG),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        media_client=FakeMediaClient(),
        orders_client=FakeOrdersClient(),
    )

    with structlog.testing.capture_logs() as logs:
        await uc.claim_and_process_next()

    live_calls = [c for c in llm.calls if c["task_type"] == "live_agent"]
    assert len(live_calls) == 1
    assert any(
        entry.get("prompt_id") == "goal_guided_responder"
        and bool(entry.get("prompt_version"))
        for entry in logs
    )
