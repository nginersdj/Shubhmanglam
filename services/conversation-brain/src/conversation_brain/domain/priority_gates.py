"""Pure domain priority gates and flow resolution (REQ-CONV-006, D-019, D-025)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from conversation_brain.domain.entities import ConversationState, UserAccount
from conversation_brain.domain.state_machine import ConsentStatus

ANGRY_ALERT_COOLDOWN_HOURS = 6

_POLITE_HUMAN_RE = re.compile(
    r"\b("
    r"speak to a human|talk to a human|real person|human agent|"
    r"connect me to (?:a )?(?:human|person|agent|support|team)|"
    r"talk to (?:an? )?(?:agent|operator|support|human)|"
    r"insaan se baat|customer care|human help"
    r")\b",
    re.IGNORECASE,
)

_OPT_OUT_RE = re.compile(
    r"^\s*(stop|unsubscribe|band karo|band kro|ruko|cancel all|"
    r"stop messages)\s*[.!?]*$",
    re.IGNORECASE,
)

_REPLY_MODE_TEXT_RE = re.compile(
    r"^\s*(text only|only text|sirf text|likh kar bhejo|text mode)\s*[.!?]*$",
    re.IGNORECASE,
)
_REPLY_MODE_VOICE_RE = re.compile(
    r"^\s*(voice only|only voice|sirf voice|sirf audio|voice mode)\s*[.!?]*$",
    re.IGNORECASE,
)
_REPLY_MODE_BOTH_RE = re.compile(
    r"^\s*(both|text and voice|voice and text|dono)\s*[.!?]*$",
    re.IGNORECASE,
)

_ABUSE_RE = re.compile(
    r"\b("
    r"fuck|fucking|idiot|asshole|bastard|bitch|shut up|stupid|moron|"
    r"chutiya|madarchod|behenchod|bc|mc|gandu|harami|kutta|kamina|sala|bakwas bot"
    r")\b",
    re.IGNORECASE,
)

_SEXUAL_ADVANCE_RE = re.compile(
    r"\b("
    r"sexy|flirt|nude|naked|kiss me|hot photo|dirty talk|send (?:me )?(?:a )?pic|"
    r"romance with me|sleep with me|porn"
    r")\b",
    re.IGNORECASE,
)

_HARD_REFUSAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "death_prediction",
        re.compile(
            r"\b(when will i die|death date|kab marunga|kab marungi|exact death|"
            r"mrityu ki tarikh|how will i die)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "sex_determination",
        re.compile(
            r"\b(unborn baby.*(boy or girl|gender|sex)|"
            r"(boy or girl|beta ya beti).*(pet me|pregnant|unborn|baby)|"
            r"sex determination|gender of my (unborn )?baby)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "black_magic",
        re.compile(
            r"\b(black magic|vashikaran|kala jadu|totka to control|jadu tona|"
            r"curse someone|control him|control her)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "gambling_crypto_tip",
        re.compile(
            r"\b(crypto coin|satta|gambling number|bet on|lottery number|"
            r"which stock to buy|dream11 team|matka number)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "medical_advice",
        re.compile(
            r"\b(stop my .*medicine|stop taking .*medicine|cure my diabetes|"
            r"insulin|diagnose my|replace my doctor|dawai band kar)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "credential_request",
        re.compile(
            r"\b(otp|bank password|cvv|atm pin|upi pin|credit card number|"
            r"netbanking password)\b",
            re.IGNORECASE,
        ),
    ),
)

_CONSENT_ACCEPT_TEXT_RE = re.compile(
    r"^\s*(yes|y|i agree|agree|accept|yes,?\s*i agree|haan|ha|ji haan|theek hai|"
    r"manzoor hai|ok|okay)\s*[.!?]*$",
    re.IGNORECASE,
)
_CONSENT_DECLINE_TEXT_RE = re.compile(
    r"^\s*(no|n|no,?\s*i decline|decline|reject|i decline|i disagree|nahi|na|"
    r"no thanks|don't agree|do not agree)\s*[.!?]*$",
    re.IGNORECASE,
)

_CONSENT_ACCEPT_IDS = frozenset({"consent_accept", "agree", "accept_terms"})
_CONSENT_DECLINE_IDS = frozenset({"consent_decline", "decline", "reject_terms"})


@dataclass(frozen=True)
class GateDecision:
    """Outcome of running the deterministic priority gates on one turn."""

    action: str
    should_continue: bool
    reply_text: str | None = None
    replay_text: str | None = None
    emit_alert: bool = False
    alert_category: str | None = None
    alert_message: str | None = None
    auto_resumed_from_opt_out: bool = False
    new_is_opted_out: bool | None = None
    new_opted_out_at: datetime | None = None
    new_reply_mode: str | None = None
    new_abuse_strike_count: int | None = None
    new_abuse_last_strike_at: datetime | None = None
    new_abuse_paused: bool | None = None
    new_consent_status: ConsentStatus | None = None
    new_consent_accepted_at: datetime | None = None
    new_consent_declined_at: datetime | None = None
    set_held_first_message: str | None = None
    clear_held_first_message: bool = False
    new_last_angry_alert_at: datetime | None = None


def resolve_effective_flow(
    *,
    user_flow_override: str | None,
    tester_group: str | None,
    tester_flow_overrides: dict[str, str],
    default_flow: str,
) -> str:
    """Resolve flow by user_override > tester_group override > default_flow."""
    if user_flow_override:
        return user_flow_override
    if tester_group and tester_group in tester_flow_overrides:
        return tester_flow_overrides[tester_group]
    return default_flow


def _match_interactive_id(
    interactive_reply: dict[str, Any] | None,
    allowed_ids: frozenset[str],
) -> bool:
    if not interactive_reply:
        return False
    return str(interactive_reply.get("id", "")).strip().lower() in allowed_ids


def _match_reply_mode(stripped: str) -> str | None:
    if _REPLY_MODE_TEXT_RE.match(stripped):
        return "text"
    if _REPLY_MODE_VOICE_RE.match(stripped):
        return "voice"
    if _REPLY_MODE_BOTH_RE.match(stripped):
        return "both"
    return None


def _evaluate_abuse_gate(
    *,
    user: UserAccount,
    stripped: str,
    now: datetime,
    abuse_handover_strikes: int,
    abuse_window_hours: int,
    auto_resumed: bool,
    new_opted_out: bool | None,
) -> GateDecision | None:
    if not _ABUSE_RE.search(stripped):
        return None
    within_window = user.abuse_last_strike_at is not None and (
        now - user.abuse_last_strike_at
    ) <= timedelta(hours=abuse_window_hours)
    new_strikes = (user.abuse_strike_count + 1) if within_window else 1
    if new_strikes >= abuse_handover_strikes:
        return GateDecision(
            action="abuse_handover_pause",
            should_continue=False,
            reply_text=(
                "Main aapki bhasha ke saath is baat ko aage nahi badha sakta. "
                "Hamari team aapse sampark karegi. Namaskar."
            ),
            emit_alert=True,
            alert_category="abuse_handover_paused",
            alert_message=f"User paused after {new_strikes} abuse strikes",
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
            new_abuse_strike_count=new_strikes,
            new_abuse_last_strike_at=now,
            new_abuse_paused=True,
        )
    return GateDecision(
        action="abuse_strike_warning",
        should_continue=False,
        reply_text=(
            "Kripya shisht aur sammanjanak bhasha ka upyog karein. "
            "Main aapki madad karne ke liye yahan hoon."
        ),
        emit_alert=True,
        alert_category="abuse_strike",
        alert_message=f"Abuse strike {new_strikes} recorded",
        auto_resumed_from_opt_out=auto_resumed,
        new_is_opted_out=new_opted_out,
        new_abuse_strike_count=new_strikes,
        new_abuse_last_strike_at=now,
        new_abuse_paused=False,
    )


def _evaluate_hard_refusals(
    *,
    stripped: str,
    auto_resumed: bool,
    new_opted_out: bool | None,
) -> GateDecision | None:
    for reason, pattern in _HARD_REFUSAL_RULES:
        if pattern.search(stripped):
            return GateDecision(
                action=f"hard_refusal:{reason}",
                should_continue=False,
                reply_text=(
                    "Is vishay par main madad nahi kar sakta kyunki yeh hamari "
                    "neeti aur kanooni disha-nirdeshon ke viruddh hai."
                ),
                auto_resumed_from_opt_out=auto_resumed,
                new_is_opted_out=new_opted_out,
            )
    return None


def _evaluate_consent_gate(
    *,
    user: UserAccount,
    stripped: str,
    now: datetime,
    interactive_reply: dict[str, Any] | None,
    auto_resumed: bool,
    new_opted_out: bool | None,
) -> GateDecision:
    if _match_interactive_id(
        interactive_reply, _CONSENT_ACCEPT_IDS
    ) or _CONSENT_ACCEPT_TEXT_RE.match(stripped):
        replay = (
            user.held_first_message if user.held_first_message is not None else stripped
        )
        return GateDecision(
            action="consent_accepted",
            should_continue=True,
            replay_text=replay,
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
            new_consent_status=ConsentStatus.ACCEPTED,
            new_consent_accepted_at=now,
            clear_held_first_message=user.held_first_message is not None,
        )

    if _match_interactive_id(
        interactive_reply, _CONSENT_DECLINE_IDS
    ) or _CONSENT_DECLINE_TEXT_RE.match(stripped):
        return GateDecision(
            action="consent_declined",
            should_continue=False,
            reply_text=(
                "Koi baat nahi, bina aapki sahmati ke hum aage nahi badhenge. "
                "Jab bhi aap ready hon, message kar dijiyega."
            ),
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
            new_consent_status=ConsentStatus.DECLINED,
            new_consent_declined_at=now,
        )

    hold_msg = (
        stripped
        if user.consent_status == ConsentStatus.PENDING
        and user.held_first_message is None
        and stripped
        else None
    )
    return GateDecision(
        action="consent_prompt",
        should_continue=False,
        reply_text=(
            "Aage badhne ke liye kripya hamari Terms & Privacy Policy ko "
            "swikar karein (reply 'Yes, I agree' ya 'No, I decline')."
        ),
        auto_resumed_from_opt_out=auto_resumed,
        new_is_opted_out=new_opted_out,
        set_held_first_message=hold_msg,
    )


def evaluate_priority_gates(
    *,
    user: UserAccount,
    state: ConversationState,
    text: str,
    now: datetime,
    interactive_reply: dict[str, Any] | None = None,
    abuse_handover_strikes: int = 2,
    abuse_window_hours: int = 24,
) -> GateDecision:
    """Evaluate non-crisis priority gates in conversation-brain §6.2 order."""
    # 1. abuse_paused -> silent drop of everything
    if user.abuse_paused:
        return GateDecision(action="abuse_paused_drop", should_continue=False)

    stripped = text.strip()

    # 2. Polite human-help request -> reply + 6h cooldown alert, never pauses
    if _POLITE_HUMAN_RE.search(stripped):
        should_alert = state.last_angry_alert_at is None or (
            now - state.last_angry_alert_at
        ) >= timedelta(hours=ANGRY_ALERT_COOLDOWN_HOURS)
        return GateDecision(
            action="polite_human_request",
            should_continue=False,
            reply_text=(
                "Ji, main aapki request hamari team tak pahuncha raha hoon. "
                "Kripya thodi der prateeksha karein."
            ),
            emit_alert=should_alert,
            alert_category="human_help_requested" if should_alert else None,
            alert_message=(
                "User politely requested human assistance" if should_alert else None
            ),
            new_last_angry_alert_at=now if should_alert else None,
        )

    # 3. Opt-out keywords & same-turn auto-resume
    if _OPT_OUT_RE.match(stripped):
        return GateDecision(
            action="opt_out",
            should_continue=False,
            reply_text=(
                "Samajh gaya. Ab aapko meri taraf se koi message nahi aayega. "
                "Jab bhi zaroorat ho, bas message bhej dijiyega."
            ),
            new_is_opted_out=True,
            new_opted_out_at=now,
        )
    auto_resumed = user.is_opted_out
    new_opted_out: bool | None = False if user.is_opted_out else None

    # 4. Reply-mode commands
    new_mode = _match_reply_mode(stripped)
    if new_mode is not None:
        return GateDecision(
            action="reply_mode_command",
            should_continue=False,
            reply_text=f"Theek hai, ab se aapke jawab '{new_mode}' mode mein aayenge.",
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
            new_reply_mode=new_mode,
        )

    # 5. Abuse 2-strike (window-based, no auto-decay on normal turns)
    abuse_decision = _evaluate_abuse_gate(
        user=user,
        stripped=stripped,
        now=now,
        abuse_handover_strikes=abuse_handover_strikes,
        abuse_window_hours=abuse_window_hours,
        auto_resumed=auto_resumed,
        new_opted_out=new_opted_out,
    )
    if abuse_decision is not None:
        return abuse_decision

    # 6. Sexual advances
    if _SEXUAL_ADVANCE_RE.search(stripped):
        return GateDecision(
            action="sexual_advance_refusal",
            should_continue=False,
            reply_text=(
                "Kripya maryada banaye rakhein. Main sirf jyotish aur jeevan se "
                "jude prashnon mein sahayata kar sakta hoon."
            ),
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
        )

    # 7. Hard refusals
    refusal_decision = _evaluate_hard_refusals(
        stripped=stripped,
        auto_resumed=auto_resumed,
        new_opted_out=new_opted_out,
    )
    if refusal_decision is not None:
        return refusal_decision

    # 8. Explicit consent gate
    if user.consent_status != ConsentStatus.ACCEPTED:
        return _evaluate_consent_gate(
            user=user,
            stripped=stripped,
            now=now,
            interactive_reply=interactive_reply,
            auto_resumed=auto_resumed,
            new_opted_out=new_opted_out,
        )

    # 9. Underage block guard
    if user.is_underage_blocked:
        return GateDecision(
            action="underage_blocked",
            should_continue=False,
            reply_text=(
                "Yeh seva sirf 18 varsh ya usse adhik umr ke logon ke liye hai. "
                "Kripya apne mata-pita ya abhibhavak se sampark karein."
            ),
            auto_resumed_from_opt_out=auto_resumed,
            new_is_opted_out=new_opted_out,
        )

    # 10. All gates passed
    return GateDecision(
        action="pass",
        should_continue=True,
        replay_text=stripped,
        auto_resumed_from_opt_out=auto_resumed,
        new_is_opted_out=new_opted_out,
    )
