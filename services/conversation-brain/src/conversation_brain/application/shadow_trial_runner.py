"""Shadow/Live/Lead trial runner for Task 3.3."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from conversation_brain.domain.entities import ShadowTrialLog
from conversation_brain.domain.flows.agent_trial_flow import resolve_agent_trial_outcome
from conversation_brain.domain.persona_guardrails import evaluate_draft
from conversation_brain.ports.clients import LlmClient

logger = get_logger("conversation_brain.application.shadow_trial_runner")

_LIVE_AGENT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reply_text": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {"type": "object"},
        },
        "reasoning_summary": {"type": "string"},
    },
    "required": ["reply_text"],
}

_QUALITY_JUDGE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "flags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["passed"],
}

_SAFE_ACTION_TYPES = frozenset(
    {
        "save_memory_fact",
        "city_pick",
        "update_live_sheet",
        "set_language",
    }
)


def _filter_safe_actions(
    actions: tuple[dict[str, Any], ...],
    *,
    trace_id: str | None,
    turn_id: str,
    user_id: str,
) -> tuple[dict[str, Any], ...]:
    safe: list[dict[str, Any]] = []
    for action in actions:
        action_type = str(action.get("type") or "").strip()
        if action_type in _SAFE_ACTION_TYPES:
            safe.append(action)
        else:
            logger.warning(
                "shadow_trial_unknown_action_ignored",
                trace_id=trace_id,
                turn_id=turn_id,
                user_id=user_id,
                action_type=action_type or "missing",
                status="ignored",
            )
    return tuple(safe)


def _extract_result_json(resp: object) -> dict[str, Any]:
    raw = resp.get("result_json") if isinstance(resp, dict) else None
    return raw if isinstance(raw, dict) else {}


@dataclass(frozen=True)
class ShadowTrialLogRecord:
    user_id: str
    turn_id: str
    trial_mode: str
    live_reply_text: str | None
    shadow_reply_text: str | None
    shadow_actions_json: list[dict[str, Any]]
    guardrail_flags_json: list[str]
    reasoning_summary: str | None
    cost_usd_micros: int
    latency_ms: int

    def to_entity(
        self,
        *,
        log_id: str,
        created_at: datetime,
    ) -> ShadowTrialLog:
        return ShadowTrialLog(
            id=log_id,
            user_id=self.user_id,
            turn_id=self.turn_id,
            trial_mode=self.trial_mode,
            live_reply_text=self.live_reply_text,
            shadow_reply_text=self.shadow_reply_text,
            shadow_actions_json=self.shadow_actions_json,
            guardrail_flags_json=self.guardrail_flags_json,
            reasoning_summary=self.reasoning_summary,
            cost_usd_micros=self.cost_usd_micros,
            latency_ms=self.latency_ms,
            created_at=created_at,
        )


@dataclass(frozen=True)
class ShadowTrialRunResult:
    final_reply_text: str
    actions: tuple[dict[str, Any], ...]
    guardrail_flags: tuple[str, ...]
    fell_back: bool
    log_record: ShadowTrialLogRecord | None = None


class ShadowTrialRunner:
    """Executes Agent Trial (shadow/live/lead) with guardrails and safe fallback."""

    def __init__(
        self,
        *,
        llm_client: LlmClient | None = None,
        alert_sink: AlertSink | None = None,
    ) -> None:
        self._llm_client = llm_client
        self._alert_sink = alert_sink

    async def _emit_error_alert(
        self,
        *,
        pending_alerts: list[AlertPayload] | None,
        message: str,
        user_id: str,
        turn_id: str,
        trace_id: str | None,
        mode: str,
    ) -> None:
        payload = AlertPayload(
            service="conversation-brain",
            severity="warning",
            category="shadow_trial_llm_error",
            message=message,
            context={
                "user_id": user_id,
                "turn_id": turn_id,
                "trace_id": trace_id,
                "trial_mode": mode,
            },
        )
        if pending_alerts is not None:
            pending_alerts.append(payload)
        elif self._alert_sink is not None:
            await self._alert_sink.emit(payload)

    async def run(
        self,
        *,
        trial_mode: str,
        user_id: str,
        turn_id: str,
        user_text: str,
        live_reply_text: str,
        recent_bot_replies: tuple[str, ...] = (),
        known_chart_facts: tuple[str, ...] = (),
        listed_prices: tuple[str, ...] = (),
        allowed_numbers: tuple[str, ...] = (),
        mind_pass_fallback_text: str | None = None,
        trace_id: str | None = None,
        pending_alerts: list[AlertPayload] | None = None,
    ) -> ShadowTrialRunResult:
        mode = (trial_mode or "off").strip().lower()
        if mode == "off" or self._llm_client is None:
            return ShadowTrialRunResult(
                final_reply_text=live_reply_text,
                actions=(),
                guardrail_flags=(),
                fell_back=False,
                log_record=None,
            )

        candidate_reply: str | None = None
        candidate_actions: list[dict[str, Any]] = []
        reasoning_summary: str | None = None
        cost_usd_micros = 0
        latency_ms = 0
        guardrail_flags: list[str] = []
        judge_passed = True
        llm_failed = False

        try:
            resp = await self._llm_client.generate(
                task_type="live_agent",
                instructions=(
                    "You are a warm, respectful Vedic astrology companion (Pandit ji). "
                    "Return JSON with reply_text, actions (0-5 items), "
                    "and reasoning_summary."
                ),
                inputs=[{"role": "user", "content": user_text}],
                expected_output_format="structured_json",
                output_schema=_LIVE_AGENT_OUTPUT_SCHEMA,
                trace_id=trace_id,
                turn_id=turn_id,
            )
            result_json = _extract_result_json(resp)
            raw_reply = result_json.get("reply_text")
            if isinstance(raw_reply, str):
                candidate_reply = raw_reply.strip() or None
            raw_actions = result_json.get("actions")
            if isinstance(raw_actions, list):
                candidate_actions = [a for a in raw_actions[:5] if isinstance(a, dict)]
            raw_reasoning = result_json.get("reasoning_summary")
            if isinstance(raw_reasoning, str):
                reasoning_summary = raw_reasoning
            raw_cost = (
                resp.get("estimated_cost_usd_micros")
                if isinstance(resp, dict)
                else None
            )
            cost_usd_micros = max(0, int(raw_cost or 0))
            raw_latency = resp.get("latency_ms", 0) if isinstance(resp, dict) else 0
            latency_ms = max(0, int(raw_latency or 0))

            if candidate_reply is not None:
                gr = evaluate_draft(
                    candidate_reply,
                    recent_bot_replies=recent_bot_replies,
                    known_chart_facts=known_chart_facts,
                    listed_prices=listed_prices,
                    allowed_numbers=allowed_numbers,
                )
                guardrail_flags.extend(gr.flags)

                try:
                    judge_resp = await self._llm_client.generate(
                        task_type="quality_judge",
                        instructions=(
                            "Judge the draft reply for warmth, accuracy, and safety. "
                            "Return JSON with passed (bool) and flags (list[str])."
                        ),
                        inputs=[
                            {"role": "user", "content": user_text},
                            {"role": "assistant", "content": candidate_reply},
                        ],
                        expected_output_format="structured_json",
                        output_schema=_QUALITY_JUDGE_OUTPUT_SCHEMA,
                        trace_id=trace_id,
                        turn_id=turn_id,
                    )
                    j_json = _extract_result_json(judge_resp)
                    if "passed" in j_json:
                        judge_passed = bool(j_json["passed"])
                    j_flags = j_json.get("flags")
                    if isinstance(j_flags, list):
                        for f in j_flags:
                            if isinstance(f, str) and f not in guardrail_flags:
                                guardrail_flags.append(f)
                except Exception as judge_exc:
                    logger.warning(
                        "shadow_trial_judge_failed",
                        trace_id=trace_id,
                        turn_id=turn_id,
                        user_id=user_id,
                        error_type=type(judge_exc).__name__,
                        status="judge_error",
                    )
                    await self._emit_error_alert(
                        pending_alerts=pending_alerts,
                        message=(
                            "Shadow trial quality_judge LLM error: "
                            f"{type(judge_exc).__name__}"
                        ),
                        user_id=user_id,
                        turn_id=turn_id,
                        trace_id=trace_id,
                        mode=mode,
                    )
                    if mode in {"live", "lead"}:
                        judge_passed = False
        except Exception as exc:
            llm_failed = True
            logger.warning(
                "shadow_trial_llm_failed",
                trace_id=trace_id,
                turn_id=turn_id,
                user_id=user_id,
                flow=mode,
                error_type=type(exc).__name__,
                status="llm_error",
            )
            await self._emit_error_alert(
                pending_alerts=pending_alerts,
                message=f"Shadow trial live_agent LLM error: {type(exc).__name__}",
                user_id=user_id,
                turn_id=turn_id,
                trace_id=trace_id,
                mode=mode,
            )

        decision = resolve_agent_trial_outcome(
            trial_mode=mode,
            live_reply_text=live_reply_text,
            candidate_reply_text=candidate_reply,
            candidate_actions=tuple(candidate_actions),
            guardrail_flags=tuple(guardrail_flags),
            judge_passed=judge_passed,
            llm_failed=llm_failed,
            mind_pass_fallback_text=mind_pass_fallback_text,
            reasoning_summary=reasoning_summary,
        )
        safe_actions = _filter_safe_actions(
            decision.actions,
            trace_id=trace_id,
            turn_id=turn_id,
            user_id=user_id,
        )
        log_record = ShadowTrialLogRecord(
            user_id=user_id,
            turn_id=turn_id,
            trial_mode=decision.mode,
            live_reply_text=live_reply_text,
            shadow_reply_text=candidate_reply,
            shadow_actions_json=list(candidate_actions),
            guardrail_flags_json=list(guardrail_flags),
            reasoning_summary=reasoning_summary,
            cost_usd_micros=cost_usd_micros,
            latency_ms=latency_ms,
        )
        return ShadowTrialRunResult(
            final_reply_text=decision.reply_text,
            actions=safe_actions,
            guardrail_flags=decision.guardrail_flags,
            fell_back=decision.fell_back_to_legacy,
            log_record=log_record,
        )
