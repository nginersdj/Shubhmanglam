"""Contract tests for Task 3.2c-fix2 (3.2c-fix2#07, #08, #09)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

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
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import OrdersPermanentError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    ReserveHoldResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


class _StrictUnlockContractOrdersClient(FakeOrdersClient):
    """Mirrors orders-payments hold_use_case.py:291-300 HTTP 400 contract."""

    def __init__(self, *, unlocked_profile_ids: set[str]) -> None:
        super().__init__()
        self.unlocked_profile_ids = unlocked_profile_ids

    async def reserve_hold(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReserveHoldResult:
        if (
            action_type == "profile_unlock_and_reading"
            and profile_id is not None
            and profile_id in self.unlocked_profile_ids
        ):
            self.reserve_hold_calls.append(
                {
                    "user_id": user_id,
                    "action_type": action_type,
                    "idempotency_key": idempotency_key,
                    "profile_id": profile_id,
                    "turn_id": turn_id,
                    "trace_id": trace_id,
                }
            )
            raise OrdersPermanentError(
                f"Profile {profile_id} is already unlocked; use deep_question instead",
                status_code=400,
                domain_status="Invalid Input",
            )
        return await super().reserve_hold(
            user_id=user_id,
            action_type=action_type,
            idempotency_key=idempotency_key,
            profile_id=profile_id,
            turn_id=turn_id,
            trace_id=trace_id,
        )


def _make_config_store() -> RuntimeConfigStore:
    return RuntimeConfigStore(
        InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_family_profile(
    store: InMemoryBrainStore,
    *,
    relationship: str = "spouse",
    display_name: str = "Priya Sharma",
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode="text",
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship=relationship,
        display_name=display_name,
        birth_date=date(1994, 4, 20),
        birth_time=time(9, 15),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_fix2_c1",
        chart_media_id="med_fix2_c1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, pid


def _build_uc(
    store: InMemoryBrainStore,
    *,
    gateway: FakeMessagingGatewayClient,
    orders: FakeOrdersClient,
    llm: FakeLlmClient,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )


def _paid_response() -> list[dict[str, Any] | Exception]:
    return [
        {
            "status": "Success",
            "result_text": "1. Summary\n2. Dasha\n3. Remedies\n4. Guidance",
        }
    ]


async def test_3_2c_fix2_07_post_payment_unlocked_uses_deep_question() -> None:
    """Case 3.2c-fix2#07: pre_payment_confirmed=True resolves deep_question."""
    store = InMemoryBrainStore()
    uid, pid = _seed_family_profile(store, relationship="spouse")
    gateway = FakeMessagingGatewayClient()
    orders = _StrictUnlockContractOrdersClient(unlocked_profile_ids={pid})
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=4,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
        profile_already_unlocked=True,
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = _paid_response()
    uc = _build_uc(store, gateway=gateway, orders=orders, llm=llm)

    await uc.reading_orchestrator.start_post_payment_reading(
        user_id=uid,
        question="Priya ke career mein promotion kab hoga?",
        job_id=generate_id("djob_"),
        pre_payment_confirmed=True,
    )

    assert len(orders.entitlement_calls) == 1
    assert orders.entitlement_calls[0]["profile_id"] == pid
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "deep_question"
    assert orders.reserve_hold_calls[0]["profile_id"] == pid
    assert any(c.action == "commit" for c in orders.calls)


async def test_3_2c_fix2_08_post_payment_confirmed_locked_profile_uses_unlock() -> None:
    """Case 3.2c-fix2#08: pre_payment_confirmed=True on locked profile unlocks."""
    store = InMemoryBrainStore()
    uid, pid = _seed_family_profile(
        store, relationship="daughter", display_name="Riya Sharma"
    )
    gateway = FakeMessagingGatewayClient()
    orders = _StrictUnlockContractOrdersClient(unlocked_profile_ids=set())
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=2,
        available_credits=4,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="profile_unlock_and_reading",
        profile_already_unlocked=False,
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = _paid_response()
    uc = _build_uc(store, gateway=gateway, orders=orders, llm=llm)

    await uc.reading_orchestrator.start_post_payment_reading(
        user_id=uid,
        question="Riya ki shaadi kab hogi?",
        job_id=generate_id("djob_"),
        pre_payment_confirmed=True,
    )

    assert len(orders.entitlement_calls) == 1
    assert orders.entitlement_calls[0]["profile_id"] == pid
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "profile_unlock_and_reading"
    assert orders.reserve_hold_calls[0]["profile_id"] == pid
    assert any(c.action == "commit" for c in orders.calls)


async def test_3_2c_fix2_09_post_payment_ineligible_routes_paywall() -> None:
    """Case 3.2c-fix2#09: pre_payment_confirmed=True when ineligible reserves 0 hold."""
    store = InMemoryBrainStore()
    uid, pid = _seed_family_profile(store, relationship="spouse")
    gateway = FakeMessagingGatewayClient()
    orders = _StrictUnlockContractOrdersClient(unlocked_profile_ids={pid})
    orders.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=1,
        available_credits=0,
        held_credits=0,
        shortfall_credits=1,
        resolved_action_type="deep_question",
        profile_already_unlocked=True,
    )
    llm = FakeLlmClient()
    uc = _build_uc(store, gateway=gateway, orders=orders, llm=llm)

    await uc.reading_orchestrator.start_post_payment_reading(
        user_id=uid,
        question="Priya ke career mein promotion kab hoga?",
        job_id=generate_id("djob_"),
        pre_payment_confirmed=True,
    )

    assert len(orders.entitlement_calls) == 1
    assert orders.reserve_hold_calls == []
    assert len(gateway.sent_messages) >= 1
