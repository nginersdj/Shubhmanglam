"""Application service executing the opt-in Goal-Guided Responder (`goal_guided`)."""

from __future__ import annotations

import contextlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from shared.logging import get_logger

from conversation_brain.domain.birth_rules import evaluate_age_guard, has_child_context
from conversation_brain.domain.copy.catalog import MessageKey, render_reply
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.goal_guided_flow import (
    GoalGuidedOutput,
    TurnBrief,
    build_turn_brief,
    parse_goal_guided_output,
    validate_goal_guided_slots,
    validate_selected_buttons,
    will_guided_readback_fire,
)
from conversation_brain.domain.persona_guardrails import evaluate_draft
from conversation_brain.domain.prompts.registry import PromptKey, render_prompt
from conversation_brain.ports.clients import (
    AstrologyClient,
    LlmClient,
    LocationResolveResult,
)

logger = get_logger("conversation_brain.application.goal_guided_responder")


_NUMBER_TOKEN_RE = re.compile(r"\b\d{2,}\b")


@dataclass(frozen=True)
class GoalGuidedOutcome:
    """Typed outcome returned by GoalGuidedResponder without holding DB locks."""

    status: str  # "handled" | "underage_blocked" | "age_clarification" | "fallback"
    reply_text: str | None = None
    verified_slots: dict[str, Any] = field(default_factory=dict)
    detour_handled: bool = False
    selected_buttons: tuple[str, ...] = ()
    goal_signal: str = "continue"
    is_underage_blocked: bool = False
    is_under_12: bool = False
    location_result: LocationResolveResult | None = None
    fallback_reason: str | None = None
    turn_brief: TurnBrief | None = None


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        with contextlib.suppress(ValueError):
            return date.fromisoformat(raw.strip())
    return None


def _build_recent_turns(
    history: list[ChatMessage],
    *,
    exclude_turn_id: str | None = None,
) -> tuple[dict[str, str], ...]:
    turns: list[dict[str, str]] = []
    filtered = [
        msg
        for msg in history
        if exclude_turn_id is None or msg.turn_id != exclude_turn_id
    ]
    for msg in filtered[-6:]:
        role = "user" if msg.direction == "inbound" else "assistant"
        content = (msg.content_text or "").strip()
        if content:
            turns.append({"role": role, "text": content})
    return tuple(turns)


def _extract_chart_facts(
    state: ConversationState,
    profile: BirthProfile | None,
) -> tuple[str, ...]:
    facts: list[str] = []
    chart_ctx = state.fetched_chart_context_json
    if isinstance(chart_ctx, dict):
        for key, value in chart_ctx.items():
            if isinstance(value, str) and value.strip():
                facts.append(f"{key}: {value.strip()}")
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, str) and entry.strip():
                        facts.append(entry.strip())
    if profile is not None:
        if profile.birth_date is not None:
            facts.append(profile.birth_date.isoformat())
        if profile.birth_time is not None:
            facts.append(profile.birth_time.strftime("%H:%M"))
        if profile.resolved_city:
            facts.append(profile.resolved_city)
    return tuple(facts)


def _extract_allowed_numbers(
    *,
    user_text: str,
    chart_facts: tuple[str, ...],
    listed_prices: tuple[str, ...],
) -> tuple[str, ...]:
    nums: set[str] = set(_NUMBER_TOKEN_RE.findall(user_text or ""))
    for fact in chart_facts:
        nums.update(_NUMBER_TOKEN_RE.findall(fact))
    for price in listed_prices:
        if price.strip():
            nums.add(price.strip())
    return tuple(sorted(nums))


class GoalGuidedResponder:
    """Orchestrates one opt-in goal_guided turn outside any FOR UPDATE DB lock."""

    def __init__(
        self,
        *,
        llm_client: LlmClient | None,
        astrology_client: AstrologyClient | None = None,
    ) -> None:
        self._llm_client = llm_client
        self._astrology_client = astrology_client

    async def respond(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile | None,
        memory: UserLongTermMemory | None,
        text: str,
        item: TurnQueueItem,
        compacted_summary: CompactedSummary | None,
        history: list[ChatMessage],
        reference_date: date,
        underage_cutoff_years: int = 18,
        child_safe_cutoff_years: int = 12,
        require_cta: bool = True,
    ) -> GoalGuidedOutcome:
        """Run TurnBrief -> LLM -> validation -> age gate -> city resolution."""
        if self._llm_client is None:
            return GoalGuidedOutcome(status="fallback", fallback_reason="no_llm_client")

        recent_turns = _build_recent_turns(history, exclude_turn_id=item.turn_id)
        recent_bot_replies = tuple(
            m.content_text
            for m in history
            if m.direction == "outbound" and (m.content_text or "").strip()
        )[-5:]
        summary_text = compacted_summary.summary_text if compacted_summary else ""
        brief = build_turn_brief(
            state=state,
            profile=profile,
            memory=memory,
            language=user.language,
            text=text,
            compacted_summary=summary_text,
            recent_turns=recent_turns,
        )

        prompt_spec = render_prompt(PromptKey.GOAL_GUIDED_RESPONDER)
        inputs: list[dict[str, str]] = [
            {
                "role": "system",
                "content": json.dumps(brief.to_payload(), ensure_ascii=False),
            },
            {"role": "user", "content": text},
        ]

        logger.info(
            "llm_prompt_invoked",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            **prompt_spec.log_fields(),
        )

        try:
            llm_resp = await self._llm_client.generate(
                task_type=prompt_spec.task_type,
                inputs=inputs,
                instructions=prompt_spec.instructions,
                expected_output_format=prompt_spec.expected_output_format,
                output_schema=prompt_spec.output_schema,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except Exception as exc:
            logger.warning(
                "goal_guided_llm_error",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                **prompt_spec.log_fields(),
                error_type=type(exc).__name__,
            )
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="llm_error",
                turn_brief=brief,
            )

        raw_json = (
            llm_resp.get("result_json") or llm_resp.get("structured_output")
            if isinstance(llm_resp, dict)
            else None
        )
        parsed: GoalGuidedOutput | None = parse_goal_guided_output(raw_json)
        if parsed is None:
            logger.warning(
                "goal_guided_malformed_output",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                **prompt_spec.log_fields(),
            )
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="malformed_output",
                turn_brief=brief,
            )

        if parsed.goal_signal == "escalate_deterministic":
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="escalate_deterministic",
                turn_brief=brief,
            )

        verification = validate_goal_guided_slots(
            user_text=text,
            extracted_slots=parsed.extracted_slots,
        )
        if verification.discarded_fields:
            logger.warning(
                "goal_guided_hallucinated_slots_rejected",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                discarded=list(verification.discarded_fields),
                **prompt_spec.log_fields(),
            )
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="hallucinated_slots",
                turn_brief=brief,
            )

        # C3.2: On ready_for_confirm during birth goals, orchestrator owns the
        # deterministic [birth_confirm, birth_fix] pair, so LLM selected_buttons
        # must never cause a fallback that drops the read-back button pair.
        effective_selected_buttons = parsed.selected_buttons
        if parsed.goal_signal == "ready_for_confirm" and brief.current_goal in (
            "collect_birth_details",
            "confirm_birth_details",
        ):
            if parsed.selected_buttons:
                logger.info(
                    "goal_guided_buttons_ignored_for_readback",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    selected=list(parsed.selected_buttons),
                    **prompt_spec.log_fields(),
                )
            effective_selected_buttons = ()
        elif not validate_selected_buttons(
            selected_buttons=effective_selected_buttons,
            allowed_buttons=brief.allowed_buttons,
        ):
            logger.warning(
                "goal_guided_disallowed_button_rejected",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                selected=list(parsed.selected_buttons),
                **prompt_spec.log_fields(),
            )
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="disallowed_button",
                turn_brief=brief,
            )

        verified_slots = dict(verification.verified_fields)
        is_under_12 = False
        extracted_dob = _parse_iso_date(verified_slots.get("birth_date"))
        if extracted_dob is not None:
            rel_val = verified_slots.get("relationship")
            relationship = (
                rel_val.strip().lower()
                if isinstance(rel_val, str) and rel_val.strip()
                else (profile.relationship if profile is not None else "self")
            )
            age_result = evaluate_age_guard(
                birth_date=extracted_dob,
                reference_date=reference_date,
                relationship=relationship,
                child_context_mentioned=has_child_context(text),
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
            )
            if age_result.needs_clarification:
                return GoalGuidedOutcome(
                    status="age_clarification",
                    reply_text=age_result.reply_text
                    or render_reply(
                        MessageKey.BIRTH_AGE_CLARIFY_CHILD, user.language
                    ).text,
                    is_under_12=age_result.is_under_12,
                    turn_brief=brief,
                )
            if age_result.is_underage_blocked:
                return GoalGuidedOutcome(
                    status="underage_blocked",
                    reply_text=age_result.reply_text
                    or render_reply(MessageKey.GATES_UNDERAGE_BLOCKED).text,
                    is_underage_blocked=True,
                    is_under_12=age_result.is_under_12,
                    turn_brief=brief,
                )
            is_under_12 = age_result.is_under_12

        location_result: LocationResolveResult | None = None
        birthplace = verified_slots.get("birthplace")
        if (
            isinstance(birthplace, str)
            and birthplace.strip()
            and self._astrology_client is not None
        ):
            try:
                location_result = await self._astrology_client.resolve_location(
                    query=birthplace.strip(),
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
            except Exception as loc_exc:
                logger.warning(
                    "goal_guided_location_resolve_failed",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    error_type=type(loc_exc).__name__,
                )
                return GoalGuidedOutcome(
                    status="fallback",
                    fallback_reason="location_unresolved",
                    turn_brief=brief,
                )
            if location_result is not None and location_result.match_type in (
                "not_found",
                "boundary_review",
            ):
                logger.info(
                    "goal_guided_location_unresolved_fallback",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    match_type=location_result.match_type,
                )
                return GoalGuidedOutcome(
                    status="fallback",
                    fallback_reason="location_unresolved",
                    turn_brief=brief,
                )

        known_chart_facts = _extract_chart_facts(state, profile)
        listed_prices: tuple[str, ...] = ()
        allowed_numbers = _extract_allowed_numbers(
            user_text=text,
            chart_facts=known_chart_facts,
            listed_prices=listed_prices,
        )
        location_match_type = (
            location_result.match_type if location_result is not None else None
        )
        readback_will_fire = will_guided_readback_fire(
            profile=profile,
            verified_slots=verified_slots,
            location_match_type=location_match_type,
        )
        ambiguous_city_handoff = location_match_type == "ambiguous"
        effective_require_cta = require_cta and not (
            (
                parsed.goal_signal == "ready_for_confirm"
                and brief.current_goal
                in ("collect_birth_details", "confirm_birth_details")
                and readback_will_fire
            )
            or ambiguous_city_handoff
        )
        guardrail = evaluate_draft(
            parsed.reply_text,
            recent_bot_replies=recent_bot_replies,
            known_chart_facts=known_chart_facts,
            listed_prices=listed_prices,
            allowed_numbers=allowed_numbers,
            current_goal=brief.current_goal,
            require_cta=effective_require_cta,
        )
        if not guardrail.passed:
            logger.warning(
                "goal_guided_guardrail_rejected",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                flags=list(guardrail.flags),
                **prompt_spec.log_fields(),
            )
            return GoalGuidedOutcome(
                status="fallback",
                fallback_reason="guardrail_rejected",
                turn_brief=brief,
            )

        return GoalGuidedOutcome(
            status="handled",
            reply_text=parsed.reply_text,
            verified_slots=verified_slots,
            detour_handled=parsed.detour_handled,
            selected_buttons=effective_selected_buttons,
            goal_signal=parsed.goal_signal,
            is_under_12=is_under_12,
            location_result=location_result,
            turn_brief=brief,
        )
