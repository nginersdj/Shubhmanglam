"""Pure Agent Trial (Shadow / Live / Lead) decision logic."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AgentTrialDecision:
    mode: str  # "off" | "shadow" | "live" | "lead"
    reply_text: str
    used_trial_reply: bool
    actions: tuple[dict[str, Any], ...] = ()
    guardrail_flags: tuple[str, ...] = ()
    fell_back_to_legacy: bool = False
    reasoning_summary: str | None = None


def resolve_agent_trial_outcome(
    *,
    trial_mode: str,
    live_reply_text: str,
    candidate_reply_text: str | None,
    candidate_actions: tuple[dict[str, Any], ...] = (),
    guardrail_flags: tuple[str, ...] = (),
    judge_passed: bool = True,
    llm_failed: bool = False,
    mind_pass_fallback_text: str | None = None,
    reasoning_summary: str | None = None,
) -> AgentTrialDecision:
    """Decide whether to return live, trial, or fallback reply."""
    mode = (trial_mode or "off").strip().lower()
    if mode not in {"off", "shadow", "live", "lead"}:
        mode = "off"

    flags = tuple(guardrail_flags)
    if mode in {"off", "shadow"}:
        return AgentTrialDecision(
            mode=mode,
            reply_text=live_reply_text,
            used_trial_reply=False,
            actions=(),
            guardrail_flags=flags,
            fell_back_to_legacy=bool(llm_failed),
            reasoning_summary=reasoning_summary,
        )

    cleaned_candidate = (candidate_reply_text or "").strip()
    is_valid = (
        not llm_failed and bool(cleaned_candidate) and len(flags) == 0 and judge_passed
    )
    if is_valid:
        return AgentTrialDecision(
            mode=mode,
            reply_text=cleaned_candidate,
            used_trial_reply=True,
            actions=tuple(candidate_actions),
            guardrail_flags=(),
            fell_back_to_legacy=False,
            reasoning_summary=reasoning_summary,
        )

    fallback_text = (
        mind_pass_fallback_text
        if mode in {"live", "lead"} and mind_pass_fallback_text
        else live_reply_text
    )
    return AgentTrialDecision(
        mode=mode,
        reply_text=fallback_text,
        used_trial_reply=False,
        actions=(),
        guardrail_flags=flags,
        fell_back_to_legacy=True,
        reasoning_summary=reasoning_summary,
    )
