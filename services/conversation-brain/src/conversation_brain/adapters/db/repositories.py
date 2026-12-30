"""Async SQLAlchemy repository implementations for conversation-brain."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from conversation_brain.adapters.db.models import (
    BirthProfileModel,
    ChatMessageModel,
    CompactedSummaryModel,
    ConversationStateModel,
    CrisisCheckInJobModel,
    DelayedFlowJobModel,
    HoldSettlementOutboxModel,
    NotifiedReleasedHoldModel,
    OutboundNotificationModel,
    ProcessedEventModel,
    ShadowTrialLogModel,
    TurnQueueItemModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    ConversationState,
    CrisisCheckInJob,
    DelayedFlowJob,
    HoldSettlementOutboxItem,
    OutboundNotification,
    ShadowTrialLog,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    CrisisJobStatus,
    DelayedJobStatus,
    FlowStage,
    OutboundNotificationStatus,
    OutboxAction,
    OutboxStatus,
    TurnStatus,
)


def _to_user(row: UserAccountModel) -> UserAccount:
    return UserAccount(
        user_id=row.user_id,
        channel=row.channel,
        channel_user_id=row.channel_user_id,
        consent_status=ConsentStatus(row.consent_status),
        consent_accepted_at=row.consent_accepted_at,
        consent_declined_at=row.consent_declined_at,
        held_first_message=row.held_first_message,
        is_underage_blocked=row.is_underage_blocked,
        is_opted_out=row.is_opted_out,
        opted_out_at=row.opted_out_at,
        abuse_strike_count=row.abuse_strike_count,
        abuse_last_strike_at=row.abuse_last_strike_at,
        abuse_paused=row.abuse_paused,
        language=row.language,
        language_locked=row.language_locked,
        non_hinglish_streak=row.non_hinglish_streak,
        last_detected_non_hinglish=row.last_detected_non_hinglish,
        reply_mode=row.reply_mode,
        tester_group=row.tester_group,
        flow_override=row.flow_override,
        active_profile_id=row.active_profile_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_state(row: ConversationStateModel) -> ConversationState:
    return ConversationState(
        user_id=row.user_id,
        active_flow=row.active_flow,
        stage=FlowStage(row.stage),
        has_received_free_overview=row.has_received_free_overview,
        probing_state_json=dict(row.probing_state_json or {}),
        pending_city_candidates_json=row.pending_city_candidates_json,
        pending_precautionary_json=row.pending_precautionary_json,
        pending_utr_claim=row.pending_utr_claim,
        pending_payment_order_id=row.pending_payment_order_id,
        pending_payment_question=row.pending_payment_question,
        fetched_chart_context_json=row.fetched_chart_context_json,
        last_reading_cache_json=row.last_reading_cache_json,
        live_sheet_json=row.live_sheet_json,
        active_turn_id=row.active_turn_id,
        active_turn_locked_until=row.active_turn_locked_until,
        active_turn_is_paid=row.active_turn_is_paid,
        active_hold_id=row.active_hold_id,
        suppress_delivery=row.suppress_delivery,
        last_wait_notice_at=row.last_wait_notice_at,
        paywall_pitches_today=row.paywall_pitches_today,
        paywall_pitch_date_ist=row.paywall_pitch_date_ist,
        last_paywall_pitch_at=row.last_paywall_pitch_at,
        non_ack_turns_since_pitch=row.non_ack_turns_since_pitch,
        last_angry_alert_at=row.last_angry_alert_at,
        updated_at=row.updated_at,
    )


def _to_turn(row: TurnQueueItemModel) -> TurnQueueItem:
    return TurnQueueItem(
        turn_id=row.turn_id,
        user_id=row.user_id,
        channel=row.channel,
        channel_user_id=row.channel_user_id,
        payload_json=dict(row.payload_json),
        trace_id=row.trace_id,
        status=TurnStatus(row.status),
        attempts=row.attempts,
        locked_until=row.locked_until,
        created_at=row.created_at,
        processed_at=row.processed_at,
    )


def _to_memory(row: UserLongTermMemoryModel) -> UserLongTermMemory:
    return UserLongTermMemory(
        user_id=row.user_id,
        facts_json=list(row.facts_json or []),
        core_worry=row.core_worry,
        current_mood=row.current_mood,
        updated_at=row.updated_at,
    )


def _to_birth_profile(row: BirthProfileModel) -> BirthProfile:
    return BirthProfile(
        profile_id=row.profile_id,
        user_id=row.user_id,
        relationship=row.relationship,
        display_name=row.display_name,
        gender=row.gender,
        birth_date=row.birth_date,
        birth_date_is_estimated=row.birth_date_is_estimated,
        birth_time=row.birth_time,
        time_accuracy=row.time_accuracy,
        raw_birthplace=row.raw_birthplace,
        resolved_city=row.resolved_city,
        resolved_state=row.resolved_state,
        latitude=row.latitude,
        longitude=row.longitude,
        timezone=row.timezone,
        kundli_id=row.kundli_id,
        chart_media_id=row.chart_media_id,
        confirmation_status=row.confirmation_status,
        readback_count=row.readback_count,
        boundary_caution=row.boundary_caution,
        is_under_12=row.is_under_12,
        partial_dob_json=dict(row.partial_dob_json)
        if isinstance(row.partial_dob_json, dict)
        else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_compacted_summary(row: CompactedSummaryModel) -> CompactedSummary:
    return CompactedSummary(
        id=row.id,
        user_id=row.user_id,
        summary_text=row.summary_text,
        compacted_through_message_id=row.compacted_through_message_id,
        token_estimate=row.token_estimate,
        created_at=row.created_at,
    )


def _to_chat_message(row: ChatMessageModel) -> ChatMessage:
    return ChatMessage(
        id=row.id,
        user_id=row.user_id,
        direction=row.direction,
        content_text=row.content_text,
        turn_id=row.turn_id,
        gateway_message_id=row.gateway_message_id,
        original_modality=row.original_modality,
        audio_media_id=row.audio_media_id,
        chart_media_id=row.chart_media_id,
        delivery_status=row.delivery_status,
        is_compacted=row.is_compacted,
        token_estimate=row.token_estimate,
        created_at=row.created_at,
    )


def _to_crisis_job(row: CrisisCheckInJobModel) -> CrisisCheckInJob:
    return CrisisCheckInJob(
        job_id=row.job_id,
        user_id=row.user_id,
        turn_id=row.turn_id,
        channel=row.channel,
        channel_user_id=row.channel_user_id,
        run_at=row.run_at,
        status=CrisisJobStatus(row.status),
        attempts=row.attempts,
        locked_until=row.locked_until,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


def _to_delayed_job(row: DelayedFlowJobModel) -> DelayedFlowJob:
    return DelayedFlowJob(
        job_id=row.job_id,
        user_id=row.user_id,
        job_type=row.job_type,
        run_at=row.run_at,
        payload_json=dict(row.payload_json or {}),
        status=DelayedJobStatus(row.status),
        attempts=row.attempts,
        locked_until=row.locked_until,
        created_at=row.created_at,
    )


def _to_outbox(row: HoldSettlementOutboxModel) -> HoldSettlementOutboxItem:
    return HoldSettlementOutboxItem(
        id=row.id,
        hold_id=row.hold_id,
        action=OutboxAction(row.action),
        idempotency_key=row.idempotency_key,
        reason=row.reason,
        status=OutboxStatus(row.status),
        attempts=row.attempts,
        run_at=row.run_at,
        locked_until=row.locked_until,
        last_error=row.last_error,
        created_at=row.created_at,
    )


class SqlAlchemyUserAccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: str) -> UserAccount | None:
        row = await self._session.get(UserAccountModel, user_id)
        return _to_user(row) if row is not None else None

    async def get_by_channel_user(
        self,
        channel: str,
        channel_user_id: str,
    ) -> UserAccount | None:
        stmt = select(UserAccountModel).where(
            UserAccountModel.channel == channel,
            UserAccountModel.channel_user_id == channel_user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_user(row) if row is not None else None

    async def create(self, user: UserAccount) -> UserAccount:
        now = datetime.now(UTC)
        model = UserAccountModel(
            user_id=user.user_id,
            channel=user.channel,
            channel_user_id=user.channel_user_id,
            consent_status=user.consent_status.value,
            consent_accepted_at=user.consent_accepted_at,
            consent_declined_at=user.consent_declined_at,
            held_first_message=user.held_first_message,
            is_underage_blocked=user.is_underage_blocked,
            is_opted_out=user.is_opted_out,
            opted_out_at=user.opted_out_at,
            abuse_strike_count=user.abuse_strike_count,
            abuse_last_strike_at=user.abuse_last_strike_at,
            abuse_paused=user.abuse_paused,
            language=user.language,
            language_locked=user.language_locked,
            non_hinglish_streak=user.non_hinglish_streak,
            last_detected_non_hinglish=user.last_detected_non_hinglish,
            reply_mode=user.reply_mode,
            tester_group=user.tester_group,
            flow_override=user.flow_override,
            active_profile_id=user.active_profile_id,
            created_at=user.created_at or now,
            updated_at=user.updated_at or now,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_user(model)

    async def save(self, user: UserAccount) -> UserAccount:
        row = await self._session.get(UserAccountModel, user.user_id)
        if row is None:
            return await self.create(user)
        row.consent_status = user.consent_status.value
        row.consent_accepted_at = user.consent_accepted_at
        row.consent_declined_at = user.consent_declined_at
        row.held_first_message = user.held_first_message
        row.is_underage_blocked = user.is_underage_blocked
        row.is_opted_out = user.is_opted_out
        row.opted_out_at = user.opted_out_at
        row.abuse_strike_count = user.abuse_strike_count
        row.abuse_last_strike_at = user.abuse_last_strike_at
        row.abuse_paused = user.abuse_paused
        row.language = user.language
        row.language_locked = user.language_locked
        row.non_hinglish_streak = user.non_hinglish_streak
        row.last_detected_non_hinglish = user.last_detected_non_hinglish
        row.reply_mode = user.reply_mode
        row.tester_group = user.tester_group
        row.flow_override = user.flow_override
        row.active_profile_id = user.active_profile_id
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_user(row)

    async def delete(self, user_id: str) -> bool:
        stmt = delete(UserAccountModel).where(UserAccountModel.user_id == user_id)
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        await self._session.flush()
        return int(result.rowcount or 0) > 0


class SqlAlchemyConversationStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: str) -> ConversationState | None:
        row = await self._session.get(ConversationStateModel, user_id)
        return _to_state(row) if row is not None else None

    async def get_for_update(self, user_id: str) -> ConversationState | None:
        stmt = (
            select(ConversationStateModel)
            .where(ConversationStateModel.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_state(row) if row is not None else None

    async def create(self, state: ConversationState) -> ConversationState:
        model = ConversationStateModel(
            user_id=state.user_id,
            active_flow=state.active_flow,
            stage=state.stage.value,
            has_received_free_overview=state.has_received_free_overview,
            probing_state_json=state.probing_state_json,
            pending_city_candidates_json=state.pending_city_candidates_json,
            pending_precautionary_json=state.pending_precautionary_json,
            pending_utr_claim=state.pending_utr_claim,
            pending_payment_order_id=state.pending_payment_order_id,
            pending_payment_question=state.pending_payment_question,
            fetched_chart_context_json=state.fetched_chart_context_json,
            last_reading_cache_json=state.last_reading_cache_json,
            live_sheet_json=state.live_sheet_json,
            active_turn_id=state.active_turn_id,
            active_turn_locked_until=state.active_turn_locked_until,
            active_turn_is_paid=state.active_turn_is_paid,
            active_hold_id=state.active_hold_id,
            suppress_delivery=state.suppress_delivery,
            last_wait_notice_at=state.last_wait_notice_at,
            paywall_pitches_today=state.paywall_pitches_today,
            paywall_pitch_date_ist=state.paywall_pitch_date_ist,
            last_paywall_pitch_at=state.last_paywall_pitch_at,
            non_ack_turns_since_pitch=state.non_ack_turns_since_pitch,
            last_angry_alert_at=state.last_angry_alert_at,
            updated_at=state.updated_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return _to_state(model)

    async def save(self, state: ConversationState) -> ConversationState:
        row = await self._session.get(ConversationStateModel, state.user_id)
        if row is None:
            return await self.create(state)
        row.active_flow = state.active_flow
        row.stage = state.stage.value
        row.has_received_free_overview = state.has_received_free_overview
        row.probing_state_json = state.probing_state_json
        row.pending_city_candidates_json = state.pending_city_candidates_json
        row.pending_precautionary_json = state.pending_precautionary_json
        row.pending_utr_claim = state.pending_utr_claim
        row.pending_payment_order_id = state.pending_payment_order_id
        row.pending_payment_question = state.pending_payment_question
        row.fetched_chart_context_json = state.fetched_chart_context_json
        row.last_reading_cache_json = state.last_reading_cache_json
        row.live_sheet_json = state.live_sheet_json
        row.active_turn_id = state.active_turn_id
        row.active_turn_locked_until = state.active_turn_locked_until
        row.active_turn_is_paid = state.active_turn_is_paid
        row.active_hold_id = state.active_hold_id
        row.suppress_delivery = state.suppress_delivery
        row.last_wait_notice_at = state.last_wait_notice_at
        row.paywall_pitches_today = state.paywall_pitches_today
        row.paywall_pitch_date_ist = state.paywall_pitch_date_ist
        row.last_paywall_pitch_at = state.last_paywall_pitch_at
        row.non_ack_turns_since_pitch = state.non_ack_turns_since_pitch
        row.last_angry_alert_at = state.last_angry_alert_at
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_state(row)


class SqlAlchemyUserMemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: str) -> UserLongTermMemory | None:
        row = await self._session.get(UserLongTermMemoryModel, user_id)
        return _to_memory(row) if row is not None else None

    async def create(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        model = UserLongTermMemoryModel(
            user_id=memory.user_id,
            facts_json=memory.facts_json,
            core_worry=memory.core_worry,
            current_mood=memory.current_mood,
            updated_at=memory.updated_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return _to_memory(model)

    async def save(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        row = await self._session.get(UserLongTermMemoryModel, memory.user_id)
        if row is None:
            return await self.create(memory)
        row.facts_json = list(memory.facts_json)
        row.core_worry = memory.core_worry
        row.current_mood = memory.current_mood
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_memory(row)


class SqlAlchemyBirthProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, profile_id: str) -> BirthProfile | None:
        row = await self._session.get(BirthProfileModel, profile_id)
        return _to_birth_profile(row) if row is not None else None

    async def list_for_user(self, user_id: str) -> list[BirthProfile]:
        stmt = (
            select(BirthProfileModel)
            .where(BirthProfileModel.user_id == user_id)
            .order_by(BirthProfileModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_birth_profile(r) for r in rows]

    async def get_self_profile(self, user_id: str) -> BirthProfile | None:
        stmt = (
            select(BirthProfileModel)
            .where(
                BirthProfileModel.user_id == user_id,
                BirthProfileModel.relationship == "self",
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_birth_profile(row) if row is not None else None

    async def create(self, profile: BirthProfile) -> BirthProfile:
        now = datetime.now(UTC)
        model = BirthProfileModel(
            profile_id=profile.profile_id,
            user_id=profile.user_id,
            relationship=profile.relationship,
            display_name=profile.display_name,
            gender=profile.gender,
            birth_date=profile.birth_date,
            birth_date_is_estimated=profile.birth_date_is_estimated,
            birth_time=profile.birth_time,
            time_accuracy=profile.time_accuracy,
            raw_birthplace=profile.raw_birthplace,
            resolved_city=profile.resolved_city,
            resolved_state=profile.resolved_state,
            latitude=profile.latitude,
            longitude=profile.longitude,
            timezone=profile.timezone,
            kundli_id=profile.kundli_id,
            chart_media_id=profile.chart_media_id,
            confirmation_status=profile.confirmation_status,
            readback_count=profile.readback_count,
            boundary_caution=profile.boundary_caution,
            is_under_12=profile.is_under_12,
            partial_dob_json=profile.partial_dob_json,
            created_at=profile.created_at or now,
            updated_at=profile.updated_at or now,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_birth_profile(model)

    async def save(self, profile: BirthProfile) -> BirthProfile:
        row = await self._session.get(BirthProfileModel, profile.profile_id)
        if row is None:
            return await self.create(profile)
        row.relationship = profile.relationship
        row.display_name = profile.display_name
        row.gender = profile.gender
        row.birth_date = profile.birth_date
        row.birth_date_is_estimated = profile.birth_date_is_estimated
        row.birth_time = profile.birth_time
        row.time_accuracy = profile.time_accuracy
        row.raw_birthplace = profile.raw_birthplace
        row.resolved_city = profile.resolved_city
        row.resolved_state = profile.resolved_state
        row.latitude = profile.latitude
        row.longitude = profile.longitude
        row.timezone = profile.timezone
        row.kundli_id = profile.kundli_id
        row.chart_media_id = profile.chart_media_id
        row.confirmation_status = profile.confirmation_status
        row.readback_count = profile.readback_count
        row.boundary_caution = profile.boundary_caution
        row.is_under_12 = profile.is_under_12
        row.partial_dob_json = profile.partial_dob_json
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_birth_profile(row)


class SqlAlchemyCompactedSummaryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, summary: CompactedSummary) -> CompactedSummary:
        model = CompactedSummaryModel(
            id=summary.id,
            user_id=summary.user_id,
            summary_text=summary.summary_text,
            compacted_through_message_id=summary.compacted_through_message_id,
            token_estimate=summary.token_estimate,
            created_at=summary.created_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return _to_compacted_summary(model)

    async def list_for_user(self, user_id: str) -> list[CompactedSummary]:
        stmt = (
            select(CompactedSummaryModel)
            .where(CompactedSummaryModel.user_id == user_id)
            .order_by(CompactedSummaryModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_compacted_summary(r) for r in rows]


class SqlAlchemyTurnQueueRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, turn_id: str) -> TurnQueueItem | None:
        row = await self._session.get(TurnQueueItemModel, turn_id)
        return _to_turn(row) if row is not None else None

    async def insert_if_absent(self, item: TurnQueueItem) -> bool:
        now = datetime.now(UTC)
        stmt = (
            pg_insert(TurnQueueItemModel)
            .values(
                turn_id=item.turn_id,
                user_id=item.user_id,
                channel=item.channel,
                channel_user_id=item.channel_user_id,
                payload_json=item.payload_json,
                status=item.status.value,
                attempts=item.attempts,
                locked_until=item.locked_until,
                trace_id=item.trace_id,
                created_at=item.created_at or now,
                processed_at=item.processed_at,
            )
            .on_conflict_do_nothing(index_elements=["turn_id"])
            .returning(TurnQueueItemModel.turn_id)
        )
        inserted_id = (await self._session.execute(stmt)).scalar_one_or_none()
        return inserted_id is not None

    async def claim_next_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> TurnQueueItem | None:
        # Lock both conversation_states and turn_queue_items with SKIP LOCKED
        # so two concurrent workers can never claim two turns for the same user.
        claim_sql = text(
            """
            SELECT t.turn_id
            FROM turn_queue_items t
            JOIN conversation_states cs ON cs.user_id = t.user_id
            WHERE (
                (
                    t.status = 'processing'
                    AND (t.locked_until IS NULL OR t.locked_until < :now)
                )
                OR (
                    t.status = 'queued'
                    AND (
                        cs.active_turn_id IS NULL
                        OR cs.active_turn_locked_until IS NULL
                        OR cs.active_turn_locked_until < :now
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM turn_queue_items p
                        WHERE p.user_id = t.user_id
                          AND p.status = 'processing'
                          AND p.locked_until >= :now
                    )
                )
            )
            ORDER BY t.created_at ASC
            FOR UPDATE OF cs, t SKIP LOCKED
            LIMIT 1
            """
        )
        turn_id = (
            await self._session.execute(claim_sql, {"now": now})
        ).scalar_one_or_none()
        if turn_id is None:
            return None

        row = await self._session.get(TurnQueueItemModel, str(turn_id))
        if row is None:
            return None

        lease_until = now + timedelta(seconds=lease_seconds)
        row.status = TurnStatus.PROCESSING.value
        row.attempts = row.attempts + 1
        row.locked_until = lease_until

        await self._session.flush()
        return _to_turn(row)

    async def save(self, item: TurnQueueItem) -> TurnQueueItem:
        row = await self._session.get(TurnQueueItemModel, item.turn_id)
        if row is None:
            await self.insert_if_absent(item)
            return item
        row.status = item.status.value
        row.attempts = item.attempts
        row.locked_until = item.locked_until
        row.processed_at = item.processed_at
        await self._session.flush()
        return _to_turn(row)

    async def renew_lease(
        self,
        turn_id: str,
        *,
        locked_until: datetime,
    ) -> None:
        row = await self._session.get(TurnQueueItemModel, turn_id)
        if row is not None:
            row.locked_until = locked_until
            await self._session.execute(
                update(ConversationStateModel)
                .where(
                    ConversationStateModel.user_id == row.user_id,
                    ConversationStateModel.active_turn_id == turn_id,
                )
                .values(active_turn_locked_until=locked_until)
            )
            await self._session.flush()

    async def release_lease(self, turn_id: str) -> None:
        """Release a processing lease without touching attempts or active_hold_id."""
        row = await self._session.get(TurnQueueItemModel, turn_id)
        if row is None:
            return
        if row.status == TurnStatus.PROCESSING.value:
            row.status = TurnStatus.QUEUED.value
            row.locked_until = None
        await self._session.execute(
            update(ConversationStateModel)
            .where(
                ConversationStateModel.user_id == row.user_id,
                ConversationStateModel.active_turn_id == turn_id,
            )
            .values(
                active_turn_id=None,
                active_turn_locked_until=None,
                active_turn_is_paid=False,
            )
        )
        await self._session.flush()

    async def count_by_status(self) -> dict[str, int]:
        stmt = select(
            TurnQueueItemModel.status,
            func.count(TurnQueueItemModel.turn_id),
        ).group_by(TurnQueueItemModel.status)
        rows = (await self._session.execute(stmt)).all()
        return {str(status): int(count) for status, count in rows}


class SqlAlchemyChatMessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, message: ChatMessage) -> ChatMessage:
        model = ChatMessageModel(
            id=message.id,
            user_id=message.user_id,
            turn_id=message.turn_id,
            gateway_message_id=message.gateway_message_id,
            direction=message.direction,
            original_modality=message.original_modality,
            content_text=message.content_text,
            audio_media_id=message.audio_media_id,
            chart_media_id=message.chart_media_id,
            delivery_status=message.delivery_status,
            is_compacted=message.is_compacted,
            token_estimate=message.token_estimate,
            created_at=message.created_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return _to_chat_message(model)

    async def get_by_gateway_message_id(
        self,
        gateway_message_id: str,
    ) -> ChatMessage | None:
        stmt = (
            select(ChatMessageModel)
            .where(ChatMessageModel.gateway_message_id == gateway_message_id)
            .order_by(ChatMessageModel.created_at.desc())
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_chat_message(row) if row is not None else None

    async def save(self, message: ChatMessage) -> ChatMessage:
        row = await self._session.get(ChatMessageModel, message.id)
        if row is None:
            return await self.create(message)
        row.delivery_status = message.delivery_status
        row.gateway_message_id = message.gateway_message_id
        row.content_text = message.content_text
        row.is_compacted = message.is_compacted
        row.token_estimate = message.token_estimate
        await self._session.flush()
        return _to_chat_message(row)

    async def list_for_user(self, user_id: str) -> list[ChatMessage]:
        stmt = (
            select(ChatMessageModel)
            .where(ChatMessageModel.user_id == user_id)
            .order_by(ChatMessageModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_chat_message(r) for r in rows]

    async def list_uncompacted_for_user(self, user_id: str) -> list[ChatMessage]:
        stmt = (
            select(ChatMessageModel)
            .where(
                ChatMessageModel.user_id == user_id,
                ChatMessageModel.is_compacted.is_(False),
            )
            .order_by(ChatMessageModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_chat_message(r) for r in rows]

    async def mark_compacted(self, message_ids: list[str]) -> int:
        if not message_ids:
            return 0
        stmt = (
            update(ChatMessageModel)
            .where(
                ChatMessageModel.id.in_(message_ids),
                ChatMessageModel.is_compacted.is_(False),
            )
            .values(is_compacted=True)
        )
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        await self._session.flush()
        return int(result.rowcount or 0)

    async def list_private_audio_media_ids(self, user_id: str) -> list[str]:
        stmt = (
            select(ChatMessageModel.audio_media_id)
            .where(
                ChatMessageModel.user_id == user_id,
                ChatMessageModel.audio_media_id.is_not(None),
            )
            .distinct()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [str(mid) for mid in rows if mid is not None]


class SqlAlchemyCrisisCheckInJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        model = CrisisCheckInJobModel(
            job_id=job.job_id,
            user_id=job.user_id,
            turn_id=job.turn_id,
            channel=job.channel,
            channel_user_id=job.channel_user_id,
            run_at=job.run_at,
            status=job.status.value,
            attempts=job.attempts,
            locked_until=job.locked_until,
            created_at=job.created_at or datetime.now(UTC),
            completed_at=job.completed_at,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_crisis_job(model)

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[CrisisCheckInJob]:
        stmt = (
            select(CrisisCheckInJobModel)
            .where(
                or_(
                    and_(
                        CrisisCheckInJobModel.status == CrisisJobStatus.PENDING.value,
                        CrisisCheckInJobModel.run_at <= now,
                    ),
                    and_(
                        CrisisCheckInJobModel.status
                        == CrisisJobStatus.PROCESSING.value,
                        or_(
                            CrisisCheckInJobModel.locked_until.is_(None),
                            CrisisCheckInJobModel.locked_until < now,
                        ),
                    ),
                )
            )
            .order_by(CrisisCheckInJobModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        lease_until = now + timedelta(seconds=lease_seconds)
        claimed: list[CrisisCheckInJob] = []
        for row in rows:
            row.status = CrisisJobStatus.PROCESSING.value
            row.attempts = row.attempts + 1
            row.locked_until = lease_until
            claimed.append(_to_crisis_job(row))
        await self._session.flush()
        return claimed

    async def save(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        row = await self._session.get(CrisisCheckInJobModel, job.job_id)
        if row is None:
            return await self.create(job)
        row.status = job.status.value
        row.attempts = job.attempts
        row.locked_until = job.locked_until
        row.completed_at = job.completed_at
        await self._session.flush()
        return _to_crisis_job(row)

    async def list_for_user(self, user_id: str) -> list[CrisisCheckInJob]:
        stmt = select(CrisisCheckInJobModel).where(
            CrisisCheckInJobModel.user_id == user_id
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_crisis_job(r) for r in rows]

    async def count_by_status(self) -> dict[str, int]:
        stmt = select(
            CrisisCheckInJobModel.status,
            func.count(CrisisCheckInJobModel.job_id),
        ).group_by(CrisisCheckInJobModel.status)
        rows = (await self._session.execute(stmt)).all()
        return {str(status): int(count) for status, count in rows}


class SqlAlchemyDelayedFlowJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, job: DelayedFlowJob) -> DelayedFlowJob:
        model = DelayedFlowJobModel(
            job_id=job.job_id,
            user_id=job.user_id,
            job_type=job.job_type,
            payload_json=job.payload_json,
            run_at=job.run_at,
            status=job.status.value,
            attempts=job.attempts,
            locked_until=job.locked_until,
            created_at=job.created_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return _to_delayed_job(model)

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[DelayedFlowJob]:
        stmt = (
            select(DelayedFlowJobModel)
            .where(
                or_(
                    and_(
                        DelayedFlowJobModel.status == DelayedJobStatus.PENDING.value,
                        DelayedFlowJobModel.run_at <= now,
                    ),
                    and_(
                        DelayedFlowJobModel.status == DelayedJobStatus.PROCESSING.value,
                        or_(
                            DelayedFlowJobModel.locked_until.is_(None),
                            DelayedFlowJobModel.locked_until < now,
                        ),
                    ),
                )
            )
            .order_by(DelayedFlowJobModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        lease_until = now + timedelta(seconds=lease_seconds)
        claimed: list[DelayedFlowJob] = []
        for row in rows:
            row.status = DelayedJobStatus.PROCESSING.value
            row.attempts = row.attempts + 1
            row.locked_until = lease_until
            claimed.append(_to_delayed_job(row))
        await self._session.flush()
        return claimed

    async def save(self, job: DelayedFlowJob) -> DelayedFlowJob:
        row = await self._session.get(DelayedFlowJobModel, job.job_id)
        if row is None:
            return await self.create(job)
        row.status = job.status.value
        row.attempts = job.attempts
        row.locked_until = job.locked_until
        row.payload_json = job.payload_json
        row.run_at = job.run_at
        await self._session.flush()
        return _to_delayed_job(row)

    async def cancel_pending_for_user(self, user_id: str) -> int:
        stmt = (
            update(DelayedFlowJobModel)
            .where(
                DelayedFlowJobModel.user_id == user_id,
                DelayedFlowJobModel.status == DelayedJobStatus.PENDING.value,
            )
            .values(status=DelayedJobStatus.CANCELLED.value)
        )
        result = cast(CursorResult[Any], await self._session.execute(stmt))
        await self._session.flush()
        return int(result.rowcount or 0)

    async def list_for_user(self, user_id: str) -> list[DelayedFlowJob]:
        stmt = select(DelayedFlowJobModel).where(DelayedFlowJobModel.user_id == user_id)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_delayed_job(r) for r in rows]


class SqlAlchemyHoldSettlementOutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def enqueue(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        now = datetime.now(UTC)
        stmt = (
            pg_insert(HoldSettlementOutboxModel)
            .values(
                id=item.id,
                hold_id=item.hold_id,
                action=item.action.value,
                idempotency_key=item.idempotency_key,
                reason=item.reason,
                status=item.status.value,
                attempts=item.attempts,
                run_at=item.run_at or now,
                locked_until=item.locked_until,
                last_error=item.last_error,
                created_at=item.created_at or now,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
        )
        await self._session.execute(stmt)
        await self._session.flush()
        existing_stmt = select(HoldSettlementOutboxModel).where(
            HoldSettlementOutboxModel.idempotency_key == item.idempotency_key
        )
        row = (await self._session.execute(existing_stmt)).scalar_one()
        return _to_outbox(row)

    async def claim_due_items(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[HoldSettlementOutboxItem]:
        stmt = (
            select(HoldSettlementOutboxModel)
            .where(
                HoldSettlementOutboxModel.status == OutboxStatus.PENDING.value,
                HoldSettlementOutboxModel.run_at <= now,
                or_(
                    HoldSettlementOutboxModel.locked_until.is_(None),
                    HoldSettlementOutboxModel.locked_until < now,
                ),
            )
            .order_by(HoldSettlementOutboxModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        lease_until = now + timedelta(seconds=lease_seconds)
        claimed: list[HoldSettlementOutboxItem] = []
        for row in rows:
            row.locked_until = lease_until
            claimed.append(_to_outbox(row))
        await self._session.flush()
        return claimed

    async def save(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        row = await self._session.get(HoldSettlementOutboxModel, item.id)
        if row is None:
            return await self.enqueue(item)
        row.status = item.status.value
        row.attempts = item.attempts
        row.run_at = item.run_at or datetime.now(UTC)
        row.locked_until = item.locked_until
        row.last_error = item.last_error
        await self._session.flush()
        return _to_outbox(row)

    async def list_all(self) -> list[HoldSettlementOutboxItem]:
        stmt = select(HoldSettlementOutboxModel).order_by(
            HoldSettlementOutboxModel.created_at.asc()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_outbox(r) for r in rows]


class SqlAlchemyNotifiedReleasedHoldRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, hold_id: str) -> None:
        stmt = (
            pg_insert(NotifiedReleasedHoldModel)
            .values(hold_id=hold_id, notified_at=datetime.now(UTC))
            .on_conflict_do_nothing(index_elements=["hold_id"])
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def exists(self, hold_id: str) -> bool:
        row = await self._session.get(NotifiedReleasedHoldModel, hold_id)
        return row is not None


class SqlAlchemyProcessedEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists(self, event_id: str) -> bool:
        row = await self._session.get(ProcessedEventModel, event_id)
        return row is not None

    async def record(self, event_id: str, event_type: str) -> bool:
        stmt = (
            pg_insert(ProcessedEventModel)
            .values(
                event_id=event_id,
                event_type=event_type,
                processed_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(ProcessedEventModel.event_id)
        )
        inserted = (await self._session.execute(stmt)).scalar_one_or_none()
        await self._session.flush()
        return inserted is not None


def _to_shadow_trial_log(row: ShadowTrialLogModel) -> ShadowTrialLog:
    return ShadowTrialLog(
        id=row.id,
        user_id=row.user_id,
        turn_id=row.turn_id,
        trial_mode=row.trial_mode,
        live_reply_text=row.live_reply_text,
        shadow_reply_text=row.shadow_reply_text,
        shadow_actions_json=list(row.shadow_actions_json or []),
        guardrail_flags_json=list(row.guardrail_flags_json or []),
        reasoning_summary=row.reasoning_summary,
        cost_usd_micros=row.cost_usd_micros,
        latency_ms=row.latency_ms,
        created_at=row.created_at,
    )


def _to_outbound_notification(row: OutboundNotificationModel) -> OutboundNotification:
    return OutboundNotification(
        id=row.id,
        user_id=row.user_id,
        channel=row.channel,
        channel_user_id=row.channel_user_id,
        notification_type=row.notification_type,
        idempotency_key=row.idempotency_key,
        payload_json=dict(row.payload_json or {}),
        status=row.status,
        attempts=row.attempts,
        run_at=row.run_at,
        locked_until=row.locked_until,
        last_error=row.last_error,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


class SqlAlchemyOutboundNotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def enqueue(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification:
        now = datetime.now(UTC)
        stmt = (
            pg_insert(OutboundNotificationModel)
            .values(
                id=notification.id,
                user_id=notification.user_id,
                channel=notification.channel,
                channel_user_id=notification.channel_user_id,
                notification_type=notification.notification_type,
                idempotency_key=notification.idempotency_key,
                payload_json=notification.payload_json,
                status=notification.status,
                attempts=notification.attempts,
                run_at=notification.run_at or now,
                locked_until=notification.locked_until,
                last_error=notification.last_error,
                created_at=notification.created_at or now,
                completed_at=notification.completed_at,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
        )
        await self._session.execute(stmt)
        await self._session.flush()
        existing_stmt = select(OutboundNotificationModel).where(
            OutboundNotificationModel.idempotency_key == notification.idempotency_key
        )
        row = (await self._session.execute(existing_stmt)).scalar_one()
        return _to_outbound_notification(row)

    async def claim_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[OutboundNotification]:
        stmt = (
            select(OutboundNotificationModel)
            .where(
                OutboundNotificationModel.status
                == OutboundNotificationStatus.PENDING.value,
                OutboundNotificationModel.run_at <= now,
                or_(
                    OutboundNotificationModel.locked_until.is_(None),
                    OutboundNotificationModel.locked_until < now,
                ),
            )
            .order_by(OutboundNotificationModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        lease_until = now + timedelta(seconds=lease_seconds)
        claimed: list[OutboundNotification] = []
        for row in rows:
            row.locked_until = lease_until
            claimed.append(_to_outbound_notification(row))
        await self._session.flush()
        return claimed

    async def save(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification:
        row = await self._session.get(OutboundNotificationModel, notification.id)
        if row is None:
            return await self.enqueue(notification)
        row.status = notification.status
        row.attempts = notification.attempts
        row.run_at = notification.run_at or datetime.now(UTC)
        row.locked_until = notification.locked_until
        row.last_error = notification.last_error
        row.completed_at = notification.completed_at
        await self._session.flush()
        return _to_outbound_notification(row)

    async def list_all(self) -> list[OutboundNotification]:
        stmt = select(OutboundNotificationModel).order_by(
            OutboundNotificationModel.created_at.asc()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_outbound_notification(r) for r in rows]


class SqlAlchemyShadowTrialLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, entry: ShadowTrialLog) -> ShadowTrialLog:
        model = ShadowTrialLogModel(
            id=entry.id,
            user_id=entry.user_id,
            turn_id=entry.turn_id,
            trial_mode=entry.trial_mode,
            live_reply_text=entry.live_reply_text,
            shadow_reply_text=entry.shadow_reply_text,
            shadow_actions_json=list(entry.shadow_actions_json),
            guardrail_flags_json=list(entry.guardrail_flags_json),
            reasoning_summary=entry.reasoning_summary,
            cost_usd_micros=entry.cost_usd_micros,
            latency_ms=entry.latency_ms,
            created_at=entry.created_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.flush()
        return entry

    async def list_for_user(self, user_id: str) -> list[ShadowTrialLog]:
        stmt = (
            select(ShadowTrialLogModel)
            .where(ShadowTrialLogModel.user_id == user_id)
            .order_by(ShadowTrialLogModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_shadow_trial_log(r) for r in rows]

    async def count_by_mode(self) -> dict[str, int]:
        stmt = select(
            ShadowTrialLogModel.trial_mode,
            func.count(ShadowTrialLogModel.id),
        ).group_by(ShadowTrialLogModel.trial_mode)
        rows = (await self._session.execute(stmt)).all()
        return {str(mode): int(count) for mode, count in rows}
