"""Application service for birth collection, disambiguation, edits & family profiles."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.birth_rules import (
    BirthUncertaintyDefaults,
    evaluate_age_guard,
    extract_birth_details,
    format_readback_summary,
    has_child_context,
    is_birth_fix_intent,
    parse_city_choice,
)
from conversation_brain.domain.copy import (
    MessageKey,
    birth_readback_buttons,
    render_reply,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    AstrologyLocationError,
    BrainError,
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.probing_rules import (
    build_interactive_buttons,
    parse_precautionary_choice,
    precautionary_buttons,
)
from conversation_brain.domain.state_machine import FlowStage, ProfileConfirmStatus
from conversation_brain.ports.clients import AstrologyClient, KundliResult, OrdersClient
from conversation_brain.ports.repositories import TurnWorkRepos

logger = get_logger("conversation_brain.application.birth_collection")


@dataclass(frozen=True)
class TurnReply:
    """Outbound reply produced by a turn handler."""

    text: str | None = None
    media_id: str | None = None
    message_type: str = "text"
    caption: str | None = None
    interactive: dict[str, Any] | None = None


class BirthCollectionService:
    """Handles birth collection, city disambiguation, edits & family profiles."""

    def __init__(
        self,
        *,
        astrology_client: AstrologyClient | None,
        orders_client: OrdersClient | None,
        alert_sink: AlertSink,
        stage_guard: StageTransitionGuard | None = None,
    ) -> None:
        self._astrology_client = astrology_client
        self._orders_client = orders_client
        self._alert_sink = alert_sink
        self._stage_guard = stage_guard or StageTransitionGuard(
            strict=False, alert_sink=alert_sink
        )

    async def handle_birth_collection(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
        reference_date: date,
        defaults: BirthUncertaintyDefaults,
        auto_confirm_readback_count: int = 2,
        underage_cutoff_years: int = 18,
        child_safe_cutoff_years: int = 12,
    ) -> TurnReply:
        profile = await self._get_or_create_active_profile(uow, user=user)

        if profile.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value:
            return await self._handle_readback_response(
                uow,
                user=user,
                state=state,
                profile=profile,
                item=item,
                text=text,
                interactive_reply=interactive_reply,
                reference_date=reference_date,
                defaults=defaults,
                auto_confirm_readback_count=auto_confirm_readback_count,
            )

        return await self._collect_and_progress(
            uow,
            user=user,
            state=state,
            profile=profile,
            item=item,
            text=text,
            interactive_reply=interactive_reply,
            reference_date=reference_date,
            defaults=defaults,
            underage_cutoff_years=underage_cutoff_years,
            child_safe_cutoff_years=child_safe_cutoff_years,
        )

    async def handle_city_disambiguation(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
        max_attempts: int = 2,
    ) -> TurnReply:
        _ = item
        pending = state.pending_city_candidates_json or {}
        candidates_raw = pending.get("candidates")
        candidates: list[dict[str, Any]] = (
            [c for c in candidates_raw if isinstance(c, dict)]
            if isinstance(candidates_raw, list)
            else []
        )
        profile_id = str(pending.get("profile_id") or user.active_profile_id or "")
        profile = await uow.profiles.get_by_id(profile_id) if profile_id else None
        if profile is None or not candidates:
            state.pending_city_candidates_json = None
            self._stage_guard.transition(
                state,
                FlowStage.BIRTH_COLLECTION,
                reason="city_disambiguation_missing_candidates",
            )
            return TurnReply(text=render_reply(MessageKey.BIRTH_CITY_REPROMPT).text)

        chosen_idx = parse_city_choice(text, interactive_reply, len(candidates))
        if chosen_idx is None:
            attempts = int(pending.get("attempts") or 0) + 1
            if attempts >= max_attempts:
                chosen_idx = 0
            else:
                state.pending_city_candidates_json = {
                    "profile_id": profile.profile_id,
                    "attempts": attempts,
                    "candidates": candidates,
                }
                return TurnReply(text=_format_city_candidates(candidates))

        chosen = candidates[chosen_idx]
        profile.resolved_city = str(chosen.get("city") or "")
        profile.resolved_state = str(chosen.get("state") or "")
        profile.latitude = float(chosen.get("latitude") or 0.0)
        profile.longitude = float(chosen.get("longitude") or 0.0)
        profile.timezone = str(chosen.get("timezone") or "Asia/Kolkata")
        state.pending_city_candidates_json = None
        self._stage_guard.transition(
            state,
            FlowStage.BIRTH_COLLECTION,
            reason="city_disambiguation_resolved",
        )

        if _profile_has_required_fields(profile):
            profile.confirmation_status = ProfileConfirmStatus.PENDING_CONFIRM.value
            profile.readback_count = 1
            await uow.profiles.save(profile)
            summary = format_readback_summary(profile)
            return TurnReply(
                text=summary,
                message_type="interactive",
                interactive=_readback_buttons(summary),
            )

        await uow.profiles.save(profile)
        return TurnReply(text=render_reply(MessageKey.BIRTH_CITY_ASK_REMAINING).text)

    async def handle_new_family_profile(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        relationship: str,
        text: str,
        interactive_reply: dict[str, Any] | None,
        reference_date: date,
        defaults: BirthUncertaintyDefaults,
        underage_cutoff_years: int = 18,
        child_safe_cutoff_years: int = 12,
    ) -> TurnReply:
        profile = BirthProfile(
            profile_id=generate_id("prf_"),
            user_id=user.user_id,
            relationship=relationship,
            confirmation_status=ProfileConfirmStatus.COLLECTING.value,
        )
        await uow.profiles.create(profile)
        user.active_profile_id = profile.profile_id
        self._stage_guard.transition(
            state,
            FlowStage.BIRTH_COLLECTION,
            reason="new_family_profile",
        )

        return await self._collect_and_progress(
            uow,
            user=user,
            state=state,
            profile=profile,
            item=item,
            text=text,
            interactive_reply=interactive_reply,
            reference_date=reference_date,
            defaults=defaults,
            underage_cutoff_years=underage_cutoff_years,
            child_safe_cutoff_years=child_safe_cutoff_years,
        )

    async def handle_post_confirm_edit(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
        reference_date: date,
        defaults: BirthUncertaintyDefaults,
    ) -> TurnReply:
        extracted = extract_birth_details(
            text=text,
            interactive_reply=interactive_reply,
            reference_date=reference_date,
            defaults=defaults,
            existing_partial_dob=None,
        )
        if extracted.invalid_date_reason:
            return TurnReply(text=render_reply(MessageKey.BIRTH_EDIT_INVALID_DATE).text)

        new_date = extracted.birth_date or profile.birth_date
        new_time = extracted.birth_time or profile.birth_time
        new_accuracy = extracted.time_accuracy or profile.time_accuracy
        if new_date is None or new_time is None:
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_EDIT_ASK_WHICH_FIELD).text
            )
        if profile.latitude is None or profile.longitude is None:
            self._stage_guard.transition(
                state,
                FlowStage.BIRTH_COLLECTION,
                reason="post_confirm_edit_missing_city",
            )
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_EDIT_CONFIRM_CITY_FIRST).text
            )

        if self._orders_client is None or self._astrology_client is None:
            return TurnReply(text=render_reply(MessageKey.BIRTH_EDIT_UNAVAILABLE).text)

        try:
            ent = await self._orders_client.check_entitlement(
                user_id=user.user_id,
                action_type="post_confirm_edit",
                profile_id=profile.profile_id,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except (OrdersConflictError, OrdersTransientError, OrdersPermanentError) as exc:
            await self._emit_orders_alert(item=item, reason=exc.domain_status)
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_ENTITLEMENT_CHECK_ERROR).text
            )

        if not ent.eligible:
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_EDIT_INSUFFICIENT_CREDITS).text
            )

        if ent.credits_required == 0:
            kundli = await self._create_chart_safely(
                birth_date=new_date.isoformat(),
                birth_time=new_time.strftime("%H:%M:%S"),
                time_accuracy=new_accuracy,
                latitude=profile.latitude,
                longitude=profile.longitude,
                timezone=profile.timezone,
                item=item,
            )
            if kundli is None:
                return TurnReply(
                    text=render_reply(MessageKey.BIRTH_EDIT_CHART_UPDATE_FAILED).text
                )

            profile.birth_date = new_date
            profile.birth_time = new_time
            profile.time_accuracy = new_accuracy
            _apply_kundli_to_profile(profile, kundli)
            await uow.profiles.save(profile)
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_EDIT_UPDATED_SUCCESS).text
            )

        # Paid post-confirm edit: require explicit precautionary confirmation first.
        state.pending_precautionary_json = {
            "action_type": "post_confirm_edit",
            "credits_required": ent.credits_required,
            "profile_id": profile.profile_id,
            "birth_date": new_date.isoformat(),
            "birth_time": new_time.strftime("%H:%M:%S"),
            "time_accuracy": new_accuracy,
            "latitude": profile.latitude,
            "longitude": profile.longitude,
            "timezone": profile.timezone,
        }
        self._stage_guard.transition(
            state,
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            reason="post_confirm_edit_precautionary",
        )
        prompt = render_reply(
            MessageKey.BIRTH_EDIT_PRECAUTIONARY_PROMPT,
            credits_required=ent.credits_required,
        ).text
        return TurnReply(
            text=prompt,
            message_type="interactive",
            interactive=precautionary_buttons(prompt),
        )

    async def handle_precautionary_reply(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
    ) -> TurnReply:
        pending = state.pending_precautionary_json
        if not isinstance(pending, dict):
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_missing_pending",
            )
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_PRECAUTIONARY_NONE_PENDING).text
            )

        choice = parse_precautionary_choice(text, interactive_reply)
        if choice == "cancel":
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_edit_cancelled",
            )
            return TurnReply(
                text=render_reply(
                    MessageKey.BIRTH_PRECAUTIONARY_CANCELLED_NO_CHANGE
                ).text
            )

        if choice != "confirm":
            prompt = render_reply(
                MessageKey.BIRTH_PRECAUTIONARY_TAP_CONFIRM_CANCEL
            ).text
            return TurnReply(
                text=prompt,
                message_type="interactive",
                interactive=precautionary_buttons(prompt),
            )

        profile_id = str(pending.get("profile_id") or "")
        profile = await uow.profiles.get_by_id(profile_id)
        if (
            profile is None
            or self._astrology_client is None
            or self._orders_client is None
        ):
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_edit_unavailable",
            )
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_PRECAUTIONARY_REQUEST_FAILED).text
            )

        lat_raw = pending.get("latitude")
        lon_raw = pending.get("longitude")
        if lat_raw is None or lon_raw is None:
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.BIRTH_COLLECTION,
                reason="precautionary_edit_missing_city",
            )
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_EDIT_CONFIRM_CITY_FIRST).text
            )

        birth_date_str = str(pending["birth_date"])
        birth_time_str = str(pending["birth_time"])
        time_accuracy = str(pending.get("time_accuracy") or "Exact")
        lat = float(lat_raw)
        lon = float(lon_raw)
        tz = str(pending.get("timezone") or "Asia/Kolkata")

        # D-022 money invariant: compute chart FIRST; NEVER spend if astrology fails.
        kundli = await self._create_chart_safely(
            birth_date=birth_date_str,
            birth_time=birth_time_str,
            time_accuracy=time_accuracy,
            latitude=lat,
            longitude=lon,
            timezone=tz,
            item=item,
        )
        if kundli is None:
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_edit_chart_failed",
            )
            return TurnReply(
                text=render_reply(
                    MessageKey.BIRTH_EDIT_CHART_UPDATE_FAILED_NO_CHARGE
                ).text
            )

        try:
            await self._orders_client.spend_credits(
                user_id=user.user_id,
                action_type="post_confirm_edit",
                idempotency_key=f"spend:edit:{item.turn_id}",
                profile_id=profile.profile_id,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except OrdersConflictError:
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_edit_insufficient_credits",
            )
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_PAYWALL_HOLD_INSUFFICIENT).text
            )
        except (OrdersTransientError, OrdersPermanentError) as exc:
            await self._emit_orders_alert(item=item, reason=exc.domain_status)
            state.pending_precautionary_json = None
            self._stage_guard.transition(
                state,
                FlowStage.POST_OVERVIEW,
                reason="precautionary_edit_orders_error",
            )
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_PRECAUTIONARY_SYSTEM_ERROR).text
            )

        profile.birth_date = date.fromisoformat(birth_date_str)
        t_parts = [int(p) for p in birth_time_str.split(":")]
        profile.birth_time = time(
            t_parts[0],
            t_parts[1] if len(t_parts) > 1 else 0,
            t_parts[2] if len(t_parts) > 2 else 0,
        )
        profile.time_accuracy = time_accuracy
        _apply_kundli_to_profile(profile, kundli)
        await uow.profiles.save(profile)

        state.pending_precautionary_json = None
        self._stage_guard.transition(
            state,
            FlowStage.POST_OVERVIEW,
            reason="precautionary_edit_completed",
        )
        return TurnReply(text=render_reply(MessageKey.BIRTH_EDIT_UPDATED_SUCCESS).text)

    async def _collect_and_progress(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
        reference_date: date,
        defaults: BirthUncertaintyDefaults,
        underage_cutoff_years: int,
        child_safe_cutoff_years: int,
    ) -> TurnReply:
        extracted = extract_birth_details(
            text=text,
            interactive_reply=interactive_reply,
            reference_date=reference_date,
            defaults=defaults,
            existing_partial_dob=profile.partial_dob_json,
        )
        if extracted.invalid_date_reason:
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_COLLECT_INVALID_DATE).text
            )

        if extracted.display_name is not None:
            profile.display_name = extracted.display_name
        if extracted.gender is not None:
            profile.gender = extracted.gender
        if extracted.birth_date is not None:
            profile.birth_date = extracted.birth_date
            profile.birth_date_is_estimated = extracted.birth_date_is_estimated
            profile.partial_dob_json = extracted.partial_dob
        elif extracted.partial_dob is not None:
            profile.partial_dob_json = extracted.partial_dob

        if extracted.birth_time is not None:
            profile.birth_time = extracted.birth_time
            if extracted.time_accuracy is not None:
                profile.time_accuracy = extracted.time_accuracy

        place_changed = False
        if extracted.raw_birthplace is not None:
            if extracted.raw_birthplace != profile.raw_birthplace:
                place_changed = True
            profile.raw_birthplace = extracted.raw_birthplace

        if profile.birth_date is not None:
            age_result = evaluate_age_guard(
                birth_date=profile.birth_date,
                reference_date=reference_date,
                relationship=profile.relationship,
                child_context_mentioned=has_child_context(text),
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
            )
            if age_result.is_underage_blocked:
                user.is_underage_blocked = True
                await uow.profiles.save(profile)
                return TurnReply(text=age_result.reply_text)
            if age_result.needs_clarification:
                await uow.profiles.save(profile)
                return TurnReply(text=age_result.reply_text)
            profile.is_under_12 = age_result.is_under_12

        if profile.raw_birthplace and (profile.resolved_city is None or place_changed):
            loc_reply = await self._resolve_profile_location(
                uow, state=state, profile=profile, item=item
            )
            if loc_reply is not None:
                return loc_reply

        if _profile_has_required_fields(profile):
            profile.confirmation_status = ProfileConfirmStatus.PENDING_CONFIRM.value
            profile.readback_count = 1
            await uow.profiles.save(profile)
            summary = format_readback_summary(profile)
            return TurnReply(
                text=summary,
                message_type="interactive",
                interactive=_readback_buttons(summary),
            )

        await uow.profiles.save(profile)
        return TurnReply(text=_missing_fields_prompt(profile))

    async def confirm_profile(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        language: str = "hinglish",
        success_key: MessageKey = MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC,
        transition_reason: str = "birth_profile_confirmed",
        incomplete_reply_text: str | None = None,
    ) -> tuple[bool, TurnReply]:
        """Confirm profile, create Kundli + best-effort chart image, enter PROBING.

        Returns (confirmed, reply).
        """
        if (
            profile.birth_date is None
            or profile.birth_time is None
            or profile.latitude is None
            or profile.longitude is None
        ):
            profile.confirmation_status = ProfileConfirmStatus.COLLECTING.value
            profile.readback_count = 0
            await uow.profiles.save(profile)
            return False, TurnReply(
                text=incomplete_reply_text or _missing_fields_prompt(profile)
            )

        profile.confirmation_status = ProfileConfirmStatus.CONFIRMED.value
        if self._astrology_client is not None:
            try:
                kundli = await self._create_chart_safely(
                    birth_date=profile.birth_date.isoformat(),
                    birth_time=profile.birth_time.strftime("%H:%M:%S"),
                    time_accuracy=profile.time_accuracy,
                    latitude=profile.latitude,
                    longitude=profile.longitude,
                    timezone=profile.timezone,
                    item=item,
                )
            except (AstrologyError, BrainError) as exc:
                logger.warning(
                    "birth_confirm_kundli_unexpected_error",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    error_type=type(exc).__name__,
                )
                await self._emit_astrology_alert(
                    item=item, reason=f"unexpected_{type(exc).__name__}"
                )
                kundli = None
            if kundli is None:
                profile.confirmation_status = ProfileConfirmStatus.PENDING_CONFIRM.value
                await uow.profiles.save(profile)
                return False, TurnReply(
                    text=render_reply(
                        MessageKey.BIRTH_COLLECT_CHART_CREATE_FAILED,
                        language,
                    ).text
                )

            _apply_kundli_to_profile(profile, kundli)
            if not profile.chart_media_id:
                try:
                    chart_img = (
                        await self._astrology_client.generate_or_get_chart_image(
                            kundli_id=kundli.kundli_id,
                            trace_id=item.trace_id,
                            turn_id=item.turn_id,
                        )
                    )
                    profile.chart_media_id = chart_img.media_id
                except Exception as exc:
                    logger.warning(
                        "best_effort_chart_image_failed",
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                        user_id=user.user_id,
                        error_type=type(exc).__name__,
                    )

        await uow.profiles.save(profile)
        self._stage_guard.transition(
            state,
            FlowStage.PROBING,
            reason=transition_reason,
            turn_id=item.turn_id,
            trace_id=item.trace_id,
        )
        return True, TurnReply(text=render_reply(success_key, language).text)

    async def _handle_readback_response(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
        reference_date: date,
        defaults: BirthUncertaintyDefaults,
        auto_confirm_readback_count: int,
    ) -> TurnReply:
        if is_birth_fix_intent(text, interactive_reply):
            extracted = extract_birth_details(
                text=text,
                interactive_reply=None,
                reference_date=reference_date,
                defaults=defaults,
                existing_partial_dob=profile.partial_dob_json,
            )
            if extracted.birth_date is not None:
                profile.birth_date = extracted.birth_date
                profile.birth_date_is_estimated = extracted.birth_date_is_estimated
            if extracted.birth_time is not None:
                profile.birth_time = extracted.birth_time
                if extracted.time_accuracy is not None:
                    profile.time_accuracy = extracted.time_accuracy

            place_updated = False
            if extracted.raw_birthplace is not None:
                profile.raw_birthplace = extracted.raw_birthplace
                profile.resolved_city = None
                profile.resolved_state = None
                profile.latitude = None
                profile.longitude = None
                place_updated = True

            if (
                extracted.birth_date is None
                and extracted.birth_time is None
                and not place_updated
            ):
                profile.confirmation_status = ProfileConfirmStatus.COLLECTING.value
                profile.readback_count = 0
                await uow.profiles.save(profile)
                return TurnReply(
                    text=render_reply(MessageKey.BIRTH_COLLECT_FIX_PROMPT).text
                )

            if place_updated:
                loc_reply = await self._resolve_profile_location(
                    uow, state=state, profile=profile, item=item
                )
                if loc_reply is not None:
                    return loc_reply

            profile.confirmation_status = ProfileConfirmStatus.PENDING_CONFIRM.value
            profile.readback_count = 1
            await uow.profiles.save(profile)
            summary = format_readback_summary(profile)
            return TurnReply(
                text=summary,
                message_type="interactive",
                interactive=_readback_buttons(summary),
            )

        profile.readback_count += 1
        if profile.readback_count < auto_confirm_readback_count:
            await uow.profiles.save(profile)
            summary = format_readback_summary(profile)
            return TurnReply(
                text=summary,
                message_type="interactive",
                interactive=_readback_buttons(summary),
            )

        _, confirm_reply = await self.confirm_profile(
            uow,
            user=user,
            state=state,
            profile=profile,
            item=item,
            language="hinglish",
            success_key=MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC,
            transition_reason="birth_profile_confirmed",
        )
        return confirm_reply

    async def _resolve_profile_location(
        self,
        uow: TurnWorkRepos,
        *,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
    ) -> TurnReply | None:
        if not profile.raw_birthplace or self._astrology_client is None:
            return None
        try:
            loc = await self._astrology_client.resolve_location(
                query=profile.raw_birthplace,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except AstrologyLocationError:
            profile.resolved_city = None
            profile.resolved_state = None
            profile.latitude = None
            profile.longitude = None
            await uow.profiles.save(profile)
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_CITY_LOCATION_ERROR).text
            )
        except AstrologyError as exc:
            await self._emit_astrology_alert(item=item, reason=exc.domain_status)
            await uow.profiles.save(profile)
            return TurnReply(
                text=render_reply(MessageKey.BIRTH_CITY_LOOKUP_FAILED).text
            )

        if loc.match_type == "ambiguous" and loc.candidates:
            cand_dicts = [
                {
                    "city": c.city,
                    "district": c.district,
                    "state": c.state,
                    "latitude": c.latitude,
                    "longitude": c.longitude,
                    "timezone": c.timezone,
                }
                for c in loc.candidates
            ]
            state.pending_city_candidates_json = {
                "profile_id": profile.profile_id,
                "attempts": 0,
                "candidates": cand_dicts,
            }
            self._stage_guard.transition(
                state,
                FlowStage.CITY_DISAMBIGUATION,
                reason="city_lookup_ambiguous",
            )
            await uow.profiles.save(profile)
            return TurnReply(text=_format_city_candidates(cand_dicts))

        if loc.resolved is not None:
            profile.resolved_city = loc.resolved.city
            profile.resolved_state = loc.resolved.state
            profile.latitude = loc.resolved.latitude
            profile.longitude = loc.resolved.longitude
            profile.timezone = loc.resolved.timezone
        return None

    async def _create_chart_safely(
        self,
        *,
        birth_date: str,
        birth_time: str,
        time_accuracy: str,
        latitude: float,
        longitude: float,
        timezone: str,
        item: TurnQueueItem,
    ) -> KundliResult | None:
        if self._astrology_client is None:
            return None
        try:
            return await self._astrology_client.get_or_create_chart(
                birth_date=birth_date,
                birth_time=birth_time,
                time_accuracy=time_accuracy,
                latitude=latitude,
                longitude=longitude,
                timezone=timezone,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except (AstrologyError, AstrologyLocationError, BrainError) as exc:
            await self._emit_astrology_alert(item=item, reason=exc.domain_status)
            return None

    async def _get_or_create_active_profile(
        self,
        uow: TurnWorkRepos,
        *,
        user: UserAccount,
    ) -> BirthProfile:
        if user.active_profile_id:
            existing = await uow.profiles.get_by_id(user.active_profile_id)
            if existing is not None:
                return existing
        self_prof = await uow.profiles.get_self_profile(user.user_id)
        if self_prof is not None:
            user.active_profile_id = self_prof.profile_id
            return self_prof
        created = BirthProfile(
            profile_id=generate_id("prf_"),
            user_id=user.user_id,
            relationship="self",
            confirmation_status=ProfileConfirmStatus.COLLECTING.value,
        )
        await uow.profiles.create(created)
        user.active_profile_id = created.profile_id
        return created

    async def _emit_astrology_alert(
        self,
        *,
        item: TurnQueueItem,
        reason: str,
    ) -> None:
        await self._alert_sink.emit(
            AlertPayload(
                service="conversation-brain",
                severity="warning",
                category="astrology_error",
                message=f"Astrology service failed: {reason}",
                context={
                    "trace_id": item.trace_id,
                    "turn_id": item.turn_id,
                    "user_id": item.user_id,
                },
            )
        )

    async def _emit_orders_alert(
        self,
        *,
        item: TurnQueueItem,
        reason: str,
    ) -> None:
        await self._alert_sink.emit(
            AlertPayload(
                service="conversation-brain",
                severity="warning",
                category="orders_error",
                message=f"Orders service failed: {reason}",
                context={
                    "trace_id": item.trace_id,
                    "turn_id": item.turn_id,
                    "user_id": item.user_id,
                },
            )
        )


def _apply_kundli_to_profile(profile: BirthProfile, kundli: KundliResult) -> None:
    profile.kundli_id = kundli.kundli_id
    profile.boundary_caution = kundli.boundary_caution
    profile.chart_media_id = kundli.chart_image_media_id


def _profile_has_required_fields(profile: BirthProfile) -> bool:
    return (
        profile.birth_date is not None
        and profile.birth_time is not None
        and profile.resolved_city is not None
        and profile.latitude is not None
        and profile.longitude is not None
    )


def _readback_buttons(body_text: str) -> dict[str, Any]:
    return build_interactive_buttons(body_text, birth_readback_buttons())


def _format_city_candidates(candidates: list[dict[str, Any]]) -> str:
    lines = [render_reply(MessageKey.BIRTH_CITY_CANDIDATES_HEADER).text]
    for idx, cand in enumerate(candidates, start=1):
        city = cand.get("city") or ""
        state = cand.get("state") or ""
        lines.append(f"{idx}. {city}, {state}")
    return "\n".join(lines)


def _missing_fields_prompt(profile: BirthProfile) -> str:
    missing: list[str] = []
    if profile.birth_date is None:
        missing.append(render_reply(MessageKey.BIRTH_COLLECT_FIELD_DATE).text)
    if profile.birth_time is None:
        missing.append(render_reply(MessageKey.BIRTH_COLLECT_FIELD_TIME).text)
    if profile.resolved_city is None:
        missing.append(render_reply(MessageKey.BIRTH_COLLECT_FIELD_PLACE).text)
    return render_reply(
        MessageKey.BIRTH_COLLECT_MISSING_FIELDS,
        missing_fields=", ".join(missing),
    ).text
