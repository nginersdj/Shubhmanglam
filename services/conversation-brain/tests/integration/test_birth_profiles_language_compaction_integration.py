"""Postgres 18 integration tests for conversation-brain Task 3.2a (3.2a#16-#17)."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
)
from conversation_brain.adapters.db.models import (
    BirthProfileModel,
    ChatMessageModel,
    CompactedSummaryModel,
    ConversationStateModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.compaction_rules import merge_long_term_memory
from conversation_brain.domain.entities import (
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    LocationCandidate,
    LocationResolveResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_DIR = Path(__file__).resolve().parents[2]
FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)

TRUNCATE_TABLES = (
    "birth_profiles, chat_messages, compacted_summaries, conversation_states, "
    "crisis_checkin_jobs, delayed_flow_jobs, hold_settlement_outbox, "
    "notified_released_holds, processed_events, shadow_trial_logs, "
    "turn_queue_items, user_accounts, user_long_term_memories"
)


def _run_alembic_upgrade(database_url: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"alembic upgrade head failed (rc={result.returncode}):\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


async def _truncate_all(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {TRUNCATE_TABLES} CASCADE"))


async def _enqueue_db_turn(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: str,
    text_body: str = "",
    interactive_reply: dict[str, Any] | None = None,
) -> str:
    tid = generate_id("trn_")
    item: dict[str, Any] = {
        "item_type": "interactive" if interactive_reply else "text",
        "text": text_body,
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
        await uow.turn_queue.insert_if_absent(
            TurnQueueItem(
                turn_id=tid,
                user_id=user_id,
                channel="whatsapp",
                channel_user_id="919876543210",
                payload_json={"items": [item]},
                trace_id=generate_id("trc_"),
                status=TurnStatus.QUEUED,
                created_at=FIXED_NOW,
            )
        )
        await uow.commit()
    return tid


async def test_3_2a_16_postgres_birth_collection_edit_and_family_profile() -> None:
    """Case 3.2a#16: Birth collection, paid edit & daughter profile in PG."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        uid = generate_id("usr_")
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status=ConsentStatus.ACCEPTED,
                )
            )
            await uow.states.create(
                ConversationState(user_id=uid, stage=FlowStage.BIRTH_COLLECTION)
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        cand_mh = LocationCandidate(
            city="Aurangabad",
            district="Aurangabad",
            state="Maharashtra",
            latitude=19.8762,
            longitude=75.3433,
        )
        cand_br = LocationCandidate(
            city="Aurangabad",
            district="Aurangabad",
            state="Bihar",
            latitude=24.7520,
            longitude=84.3742,
        )
        astro = FakeAstrologyClient()
        astro.location_responses["aurangabad"] = LocationResolveResult(
            match_type="ambiguous",
            resolved=None,
            candidates=(cand_mh, cand_br),
        )
        orders = FakeOrdersClient()
        gateway = FakeMessagingGatewayClient()
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=astro,
            orders_client=orders,
            media_client=FakeMediaClient(),
            clock=lambda: FIXED_NOW,
        )

        # (a) Partial DOB + evening + ambiguous city -> pick 2 -> auto-confirm
        await _enqueue_db_turn(
            session_factory, user_id=uid, text_body="Mera janam 1992 mein hua"
        )
        await uc.claim_and_process_next()

        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="15 August, evening, Aurangabad",
        )
        await uc.claim_and_process_next()

        await _enqueue_db_turn(session_factory, user_id=uid, text_body="2")
        await uc.claim_and_process_next()

        await _enqueue_db_turn(
            session_factory, user_id=uid, text_body="theek hai aage badho"
        )
        await uc.claim_and_process_next()

        async with session_factory() as verify_sess:
            self_prof = (
                await verify_sess.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.user_id == uid,
                        BirthProfileModel.relationship == "self",
                    )
                )
            ).scalar_one()
            assert self_prof.profile_id.startswith("prf_")
            assert self_prof.birth_date == date(1992, 8, 15)
            assert self_prof.birth_time == time(19, 0, 0)
            assert self_prof.time_accuracy == "Approximate"
            assert self_prof.resolved_state == "Bihar"
            assert self_prof.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
            assert self_prof.kundli_id is not None
            assert self_prof.chart_media_id is not None
            old_kundli_id = self_prof.kundli_id

        # (b) 2nd post-confirm edit -> confirm -> kundli updated + 1 spend
        orders.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="post_confirm_edit",
        )
        await _enqueue_db_turn(
            session_factory, user_id=uid, text_body="Edit my birth time to 20:15"
        )
        await uc.claim_and_process_next()

        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Confirm",
            interactive_reply={
                "reply_type": "button_reply",
                "id": "precautionary_confirm",
                "title": "Confirm",
            },
        )
        await uc.claim_and_process_next()

        assert len(orders.spend_calls) == 1
        async with session_factory() as verify_sess:
            updated_self = (
                await verify_sess.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.user_id == uid,
                        BirthProfileModel.relationship == "self",
                    )
                )
            ).scalar_one()
            assert updated_self.kundli_id != old_kundli_id
            assert updated_self.birth_time == time(20, 15, 0)

        # (c) New daughter profile (<12) free -> switch active -> unlock hold
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Meri beti ke liye, DOB 10-05-2018, 09:30 AM, Jaipur",
        )
        await uc.claim_and_process_next()

        async with session_factory() as verify_sess:
            daughter_row = (
                await verify_sess.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.user_id == uid,
                        BirthProfileModel.relationship.in_(["daughter", "child"]),
                    )
                )
            ).scalar_one()
            assert daughter_row.is_under_12 is True
            user_row = (
                await verify_sess.execute(
                    select(UserAccountModel).where(UserAccountModel.user_id == uid)
                )
            ).scalar_one()
            assert user_row.active_profile_id == daughter_row.profile_id
            daughter_row.confirmation_status = ProfileConfirmStatus.CONFIRMED.value
            daughter_row.kundli_id = "knd_daughter_pg"
            state_row = (
                await verify_sess.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            state_row.stage = FlowStage.POST_OVERVIEW.value
            await verify_sess.commit()

        orders.entitlement_responses.append(
            EntitlementCheckResult(
                eligible=True,
                credits_required=2,
                available_credits=4,
                held_credits=0,
                shortfall_credits=0,
                resolved_action_type="profile_unlock_and_reading",
                profile_already_unlocked=False,
            )
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Please give my daughter's education reading now",
        )
        await uc.claim_and_process_next()
        assert len(orders.reserve_hold_calls) == 0

        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="confirm",
        )
        await uc.claim_and_process_next()

        assert len(orders.reserve_hold_calls) == 1
        assert (
            orders.reserve_hold_calls[0]["action_type"] == "profile_unlock_and_reading"
        )
    finally:
        await engine.dispose()


async def test_3_2a_17_postgres_language_chart_regen_compaction_and_memory() -> None:
    """Case 3.2a#17: Language lock, chart regen, compaction & memory in PG."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        uid = generate_id("usr_")
        prof_id = generate_id("prf_")
        async with session_factory() as seed_sess:
            seed_sess.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status=ConsentStatus.ACCEPTED.value,
                    active_profile_id=prof_id,
                )
            )
            await seed_sess.flush()
            seed_sess.add(
                ConversationStateModel(
                    user_id=uid,
                    stage=FlowStage.POST_OVERVIEW.value,
                )
            )
            seed_sess.add(
                BirthProfileModel(
                    profile_id=prof_id,
                    user_id=uid,
                    relationship="self",
                    birth_date=date(1992, 8, 15),
                    birth_time=time(10, 0, 0),
                    kundli_id="knd_pg_1",
                    chart_media_id="med_expired",
                    confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
                )
            )
            seed_sess.add(
                UserLongTermMemoryModel(
                    user_id=uid,
                    facts_json=[f"Seed fact {i}" for i in range(1, 13)],
                )
            )
            for i in range(8):
                seed_sess.add(
                    ChatMessageModel(
                        id=generate_id("cmsg_"),
                        user_id=uid,
                        direction="inbound" if i % 2 == 0 else "outbound",
                        content_text=f"Historical message {i}",
                        token_estimate=1500,
                        is_compacted=False,
                    )
                )
            await seed_sess.commit()

        media = FakeMediaClient()
        media.media_status_by_id["med_expired"] = "expired"
        astro = FakeAstrologyClient()
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=astro,
            orders_client=FakeOrdersClient(),
            media_client=media,
            clock=lambda: FIXED_NOW,
        )

        # (a) 2 English messages + switch button tap -> language="english", locked=True
        await _enqueue_db_turn(
            session_factory, user_id=uid, text_body="Hello, how is my career this year?"
        )
        await uc.claim_and_process_next()
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Please tell me about my job growth.",
        )
        await uc.claim_and_process_next()
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="English",
            interactive_reply={
                "reply_type": "button_reply",
                "id": "lang_switch_english",
                "title": "English",
            },
        )
        await uc.claim_and_process_next()

        # (b) Chart request with expired media -> regenerated chart_media_id persisted
        await _enqueue_db_turn(
            session_factory, user_id=uid, text_body="Please send my kundli chart"
        )
        await uc.claim_and_process_next()

        # (c) Verify language lock, chart_media_id, compaction & memory in PG
        async with session_factory() as verify_sess:
            user_row = (
                await verify_sess.execute(
                    select(UserAccountModel).where(UserAccountModel.user_id == uid)
                )
            ).scalar_one()
            assert user_row.language == "english"
            assert user_row.language_locked is True
            assert user_row.non_hinglish_streak == 0

            prof_row = (
                await verify_sess.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.profile_id == prof_id
                    )
                )
            ).scalar_one()
            assert prof_row.chart_media_id is not None
            assert prof_row.chart_media_id != "med_expired"

            summaries = (
                (
                    await verify_sess.execute(
                        select(CompactedSummaryModel).where(
                            CompactedSummaryModel.user_id == uid
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(summaries) >= 1
            assert summaries[0].id.startswith("csum_")
            assert summaries[0].compacted_through_message_id.startswith("cmsg_")

            msgs = (
                (
                    await verify_sess.execute(
                        select(ChatMessageModel).where(ChatMessageModel.user_id == uid)
                    )
                )
                .scalars()
                .all()
            )
            assert any(m.is_compacted for m in msgs)
            assert any(not m.is_compacted for m in msgs)

            mem_row = (
                await verify_sess.execute(
                    select(UserLongTermMemoryModel).where(
                        UserLongTermMemoryModel.user_id == uid
                    )
                )
            ).scalar_one()
            merged = merge_long_term_memory(
                UserLongTermMemory(user_id=uid, facts_json=list(mem_row.facts_json)),
                new_facts=[f"Extra fact {i}" for i in range(1, 17)],
                core_worry="Career",
                current_mood="hopeful",
            )
            mem_row.facts_json = list(merged.facts_json)
            mem_row.core_worry = merged.core_worry
            mem_row.current_mood = merged.current_mood
            await verify_sess.commit()

        async with session_factory() as verify_mem_sess:
            mem_final = (
                await verify_mem_sess.execute(
                    select(UserLongTermMemoryModel).where(
                        UserLongTermMemoryModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert len(mem_final.facts_json) <= 14
            assert mem_final.core_worry == "Career"
    finally:
        await engine.dispose()
