"""Contract tests for Task 3.3-fix1 (P8 verification fixes).

Covers cases 3.3-fix1#01, 3.3-fix1#02, 3.3-fix1#03, 3.3-fix1#04, and 3.3-fix1#14.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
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
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.domain.entities import (
    ConversationState,
    ShadowTrialLog,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

ADMIN_KEY = "test-admin-key-3-3-fix1"
INTERNAL_KEY = "test-internal-key-3-3-fix1"


def _assert_valid_structured_json_schema(schema: Any) -> None:
    """Validate llm_service structured_json contract rule (rules.py:100-103)."""
    assert isinstance(schema, dict), (
        "output_schema is required when expected_output_format is structured_json"
    )
    assert schema.get("type") == "object"
    assert isinstance(schema.get("properties"), dict)
    assert len(schema["properties"]) > 0


async def test_3_3_fix1_01_conv_v2_passes_output_schema() -> None:
    """Case 3.3-fix1#01: _try_conv_v2_turn passes valid output_schema to live_agent."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876500001",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="conv_v2",
        reply_mode="text",
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="conv_v2",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    tid = generate_id("trn_")
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876500001",
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876500001",
            "items": [{"type": "text", "text": "Mera naam Ravi hai"}],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste Ravi ji, janm tithi batayein?",
                "extracted": {"display_name": "Ravi"},
                "live_sheet": {"name": "Ravi"},
            },
        }
    ]
    cfg = dict(DEFAULT_RUNTIME_CONFIG)
    cfg["agent_trial_mode"] = "off"
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(cfg),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
    )

    await uc.claim_and_process_next()

    live_agent_calls = [
        c
        for c in llm.calls
        if c["task_type"] == "live_agent"
        and c["expected_output_format"] == "structured_json"
    ]
    assert len(live_agent_calls) >= 1
    _assert_valid_structured_json_schema(live_agent_calls[0]["output_schema"])


async def test_3_3_fix1_02_shadow_trial_live_agent_passes_output_schema() -> None:
    """Case 3.3-fix1#02: ShadowTrialRunner live_agent call passes output_schema."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste ji, aapki baat samajh gaya.",
                "actions": [],
                "reasoning_summary": "warm ack",
            },
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]
    runner = ShadowTrialRunner(llm_client=llm)

    await runner.run(
        trial_mode="shadow",
        user_id="usr_fix1_02",
        turn_id="trn_fix1_02",
        user_text="Namaste Pandit ji",
        live_reply_text="Namaste ji, kaise madad karoon?",
    )

    live_calls = [
        c
        for c in llm.calls
        if c["task_type"] == "live_agent"
        and c["expected_output_format"] == "structured_json"
    ]
    assert len(live_calls) == 1
    _assert_valid_structured_json_schema(live_calls[0]["output_schema"])


async def test_3_3_fix1_03_shadow_trial_quality_judge_passes_output_schema() -> None:
    """Case 3.3-fix1#03: ShadowTrialRunner quality_judge call passes output_schema."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste ji, aapki kundli dekh kar batata hoon.",
                "actions": [],
                "reasoning_summary": "live draft",
            },
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]
    runner = ShadowTrialRunner(llm_client=llm)

    await runner.run(
        trial_mode="live",
        user_id="usr_fix1_03",
        turn_id="trn_fix1_03",
        user_text="Mera bhavishya kaisa hoga?",
        live_reply_text="Namaste ji, kripya janm vivaran dein.",
    )

    judge_calls = [
        c
        for c in llm.calls
        if c["task_type"] == "quality_judge"
        and c["expected_output_format"] == "structured_json"
    ]
    assert len(judge_calls) == 1
    _assert_valid_structured_json_schema(judge_calls[0]["output_schema"])


def test_3_3_fix1_04_llm_yaml_documents_required_output_schema() -> None:
    """Case 3.3-fix1#04: llm.yaml requires output_schema for structured_json."""
    repo_root = Path(__file__).resolve().parents[4]
    spec = yaml.safe_load(
        (repo_root / "docs" / "tech" / "contracts" / "api" / "llm.yaml").read_text(
            encoding="utf-8"
        )
    )
    props = spec["paths"]["/v1/generate"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]["properties"]
    output_schema_prop = props["output_schema"]
    desc = str(output_schema_prop.get("description", "")).lower()
    assert "required" in desc
    assert "structured_json" in desc


async def test_3_3_fix1_14_admin_metrics_includes_shadow_trial_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.3-fix1#14: GET /v1/admin/metrics includes shadow_trial_logs counts."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    store = InMemoryBrainStore()
    now = datetime.now(UTC)
    store.shadow_trial_logs.append(
        ShadowTrialLog(
            id="shd_test_001",
            user_id="usr_m1",
            turn_id="trn_m1",
            trial_mode="shadow",
            live_reply_text="live",
            shadow_reply_text="shadow",
            shadow_actions_json=[],
            guardrail_flags_json=[],
            reasoning_summary="cmp",
            cost_usd_micros=1500,
            latency_ms=250,
            created_at=now,
        )
    )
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
    headers = {
        "X-Admin-Api-Key": ADMIN_KEY,
        "X-Operator-Id": "op_fix1",
        "X-Trace-Id": "trc_fix1_14",
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/v1/admin/metrics", headers=headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "shadow_trial_logs" in data
    assert isinstance(data["shadow_trial_logs"], dict)
    assert sum(data["shadow_trial_logs"].values()) >= 1
