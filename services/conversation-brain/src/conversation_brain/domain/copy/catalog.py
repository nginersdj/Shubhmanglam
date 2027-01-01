"""Pure-domain static copy catalog loaded from JSON templates (D-082, D-083)."""

from __future__ import annotations

import copy
import importlib.resources
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import Any

_TEMPLATES_PACKAGE = "conversation_brain.domain.copy.templates"
_TEMPLATE_FILES: tuple[str, ...] = (
    "gates.json",
    "birth.json",
    "payments.json",
    "probing.json",
)
_SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"hinglish", "hindi", "english"})
ALLOWED_BUTTON_MEANINGS: frozenset[str] = frozenset(
    {
        "yes",
        "no",
        "confirm",
        "cancel",
        "fix",
        "lang_hinglish",
        "lang_hindi",
        "lang_english",
    }
)
_MAX_BUTTONS = 3
_MAX_BUTTON_ID_LEN = 256
_MAX_BUTTON_TITLE_LEN = 20
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class MessageKey(StrEnum):
    """Typed identifiers for every static user-facing reply template."""

    # Gates, safety, consent & language
    GATES_CRISIS_SELF_HARM = "gates.crisis.self_harm"
    GATES_CRISIS_DOMESTIC_VIOLENCE = "gates.crisis.domestic_violence"
    GATES_CRISIS_CHECKIN = "gates.crisis.checkin"
    GATES_POLITE_HUMAN_REQUEST = "gates.polite_human_request"
    GATES_OPT_OUT = "gates.opt_out"
    GATES_REPLY_MODE_UPDATED = "gates.reply_mode_updated"
    GATES_ABUSE_HANDOVER_PAUSE = "gates.abuse.handover_pause"
    GATES_ABUSE_STRIKE_WARNING = "gates.abuse.strike_warning"
    GATES_SEXUAL_ADVANCE_REFUSAL = "gates.sexual_advance_refusal"
    GATES_HARD_REFUSAL = "gates.hard_refusal"
    GATES_CONSENT_DECLINED = "gates.consent.declined"
    GATES_CONSENT_PROMPT = "gates.consent.prompt"
    GATES_UNDERAGE_BLOCKED = "gates.underage_blocked"
    GATES_WAIT_NOTICE = "gates.wait_notice"
    GATES_LANGUAGE_SWITCHED = "gates.language_switched"
    GATES_LANGUAGE_SWITCH_PROMPT = "gates.language_switch_prompt"
    GATES_BUTTON_CONFIRM = "gates.button.confirm"
    GATES_BUTTON_CANCEL = "gates.button.cancel"
    GATES_BUTTON_FIX = "gates.button.fix"
    GATES_BUTTON_LANG_ENGLISH = "gates.button.lang_english"
    GATES_BUTTON_LANG_HINDI = "gates.button.lang_hindi"
    GATES_BUTTON_LANG_HINGLISH = "gates.button.lang_hinglish"

    # Birth collection, city disambiguation, edits & charts
    BIRTH_AGE_CLARIFY_CHILD = "birth.age.clarify_child"
    BIRTH_READBACK_SUMMARY = "birth.readback.summary"
    BIRTH_GUIDED_READBACK_SUMMARY = "birth.guided_readback.summary"
    BIRTH_GUIDED_CONFIRM_WORRY_ACK_FALLBACK = "birth.guided_confirm.worry_ack_fallback"
    BIRTH_GUIDED_CONFIRM_CONFIRMED_WITH_WORRY = (
        "birth.guided_confirm.confirmed_with_worry"
    )
    BIRTH_GUIDED_CONFIRM_CONFIRMED_ASK_WORRY = (
        "birth.guided_confirm.confirmed_ask_worry"
    )
    BIRTH_GUIDED_COLLECT_ASK_NAME = "birth.guided_collect.ask_name"
    BIRTH_CITY_REPROMPT = "birth.city.reprompt"
    BIRTH_CITY_CANDIDATES_HEADER = "birth.city.candidates_header"
    BIRTH_CITY_LOCATION_ERROR = "birth.city.location_error"
    BIRTH_CITY_LOOKUP_FAILED = "birth.city.lookup_failed"
    BIRTH_CITY_ASK_REMAINING = "birth.city.ask_remaining"
    BIRTH_COLLECT_INVALID_DATE = "birth.collect.invalid_date"
    BIRTH_COLLECT_MISSING_FIELDS = "birth.collect.missing_fields"
    BIRTH_COLLECT_FIELD_DATE = "birth.collect.field_date"
    BIRTH_COLLECT_FIELD_TIME = "birth.collect.field_time"
    BIRTH_COLLECT_FIELD_PLACE = "birth.collect.field_place"
    BIRTH_COLLECT_FIX_PROMPT = "birth.collect.fix_prompt"
    BIRTH_COLLECT_CHART_CREATE_FAILED = "birth.collect.chart_create_failed"
    BIRTH_COLLECT_CONFIRMED_ASK_TOPIC = "birth.collect.confirmed_ask_topic"
    BIRTH_EDIT_INVALID_DATE = "birth.edit.invalid_date"
    BIRTH_EDIT_ASK_WHICH_FIELD = "birth.edit.ask_which_field"
    BIRTH_EDIT_CONFIRM_CITY_FIRST = "birth.edit.confirm_city_first"
    BIRTH_EDIT_UNAVAILABLE = "birth.edit.unavailable"
    BIRTH_EDIT_INSUFFICIENT_CREDITS = "birth.edit.insufficient_credits"
    BIRTH_EDIT_CHART_UPDATE_FAILED = "birth.edit.chart_update_failed"
    BIRTH_EDIT_CHART_UPDATE_FAILED_NO_CHARGE = (
        "birth.edit.chart_update_failed_no_charge"
    )
    BIRTH_EDIT_UPDATED_SUCCESS = "birth.edit.updated_success"
    BIRTH_EDIT_PRECAUTIONARY_PROMPT = "birth.edit.precautionary_prompt"
    BIRTH_PRECAUTIONARY_NONE_PENDING = "birth.precautionary.none_pending"
    BIRTH_PRECAUTIONARY_CANCELLED_NO_CHANGE = "birth.precautionary.cancelled_no_change"
    BIRTH_PRECAUTIONARY_TAP_CONFIRM_CANCEL = "birth.precautionary.tap_confirm_cancel"
    BIRTH_PRECAUTIONARY_REQUEST_FAILED = "birth.precautionary.request_failed"
    BIRTH_PRECAUTIONARY_SYSTEM_ERROR = "birth.precautionary.system_error"
    BIRTH_CHART_NOT_READY = "birth.chart.not_ready"
    BIRTH_CHART_REGEN_FAILED = "birth.chart.regen_failed"
    BIRTH_CHART_CAPTION = "birth.chart.caption"
    BIRTH_LEGACY_INCOMPLETE_YEAR = "birth.legacy.incomplete_year"

    # Payments, UTR, entitlements & paywall
    PAYMENTS_CONFIRMED = "payments.confirmed"
    PAYMENTS_CREDITS_RELEASED_REFUND = "payments.credits_released.refund"
    PAYMENTS_CREDITS_RELEASED_AUTO = "payments.credits_released.auto"
    PAYMENTS_RESEND_LINK_ACK = "payments.resend_link_ack"
    PAYMENTS_RESEND_LINK_SUCCESS = "payments.resend_link_success"
    PAYMENTS_RESEND_LINK_FAILED = "payments.resend_link_failed"
    PAYMENTS_UTR_CANCELLED = "payments.utr.cancelled"
    PAYMENTS_UTR_INVALID_FORMAT = "payments.utr.invalid_format"
    PAYMENTS_UTR_UNAVAILABLE = "payments.utr.unavailable"
    PAYMENTS_UTR_DUPLICATE = "payments.utr.duplicate"
    PAYMENTS_UTR_REJECTED = "payments.utr.rejected"
    PAYMENTS_UTR_TRANSIENT_ERROR = "payments.utr.transient_error"
    PAYMENTS_UTR_SUBMITTED = "payments.utr.submitted"
    PAYMENTS_ENTITLEMENT_CHECK_ERROR = "payments.entitlement.check_error"
    PAYMENTS_PAYWALL_INSUFFICIENT_CREDITS = "payments.paywall.insufficient_credits"
    PAYMENTS_PAYWALL_SUPPRESSED = "payments.paywall.suppressed"
    PAYMENTS_PAYWALL_WITH_LINK = "payments.paywall.with_link"
    PAYMENTS_PAYWALL_HOLD_INSUFFICIENT = "payments.paywall.hold_insufficient"
    PAYMENTS_PRECAUTIONARY_READING_PROMPT = "payments.precautionary.reading_prompt"
    PAYMENTS_PRECAUTIONARY_CANCELLED = "payments.precautionary.cancelled"

    # Probing, side-talk, Mind Pass & readings
    PROBING_PAID_PROBE = "probing.paid_probe"
    PROBING_POST_PAYMENT_DEFAULT_QUESTION = "probing.post_payment_default_question"
    PROBING_WELCOME_ASK_QUESTION = "probing.welcome_ask_question"
    PROBING_PAID_QUESTION_ACK = "probing.paid_question_ack"
    PROBING_SIDE_TALK_PRIVACY = "probing.side_talk.privacy"
    PROBING_SIDE_TALK_REFUND = "probing.side_talk.refund"
    PROBING_SIDE_TALK_BARGAINING = "probing.side_talk.bargaining"
    PROBING_SIDE_TALK_AI_IDENTITY = "probing.side_talk.ai_identity"
    PROBING_SIDE_TALK_REFERRAL = "probing.side_talk.referral"
    PROBING_SIDE_TALK_NOT_NOW = "probing.side_talk.not_now"
    PROBING_MIND_PASS_ANGRY_EMPATHY = "probing.mind_pass.angry_empathy"
    PROBING_MIND_PASS_WORRIED_EMPATHY = "probing.mind_pass.worried_empathy"
    PROBING_MIND_PASS_ANGRY_TEAM_ACK = "probing.mind_pass.angry_team_ack"
    PROBING_QUESTION_CAREER_1 = "probing.question.career_1"
    PROBING_QUESTION_CAREER_2 = "probing.question.career_2"
    PROBING_QUESTION_CAREER_3 = "probing.question.career_3"
    PROBING_QUESTION_MARRIAGE_1 = "probing.question.marriage_1"
    PROBING_QUESTION_MARRIAGE_2 = "probing.question.marriage_2"
    PROBING_QUESTION_MARRIAGE_3 = "probing.question.marriage_3"
    PROBING_QUESTION_GENERAL_1 = "probing.question.general_1"
    PROBING_QUESTION_GENERAL_2 = "probing.question.general_2"
    PROBING_QUESTION_GENERAL_3 = "probing.question.general_3"
    PROBING_READING_PROFILE_NOT_FOUND = "probing.reading.profile_not_found"
    PROBING_READING_SERVICE_UNAVAILABLE = "probing.reading.service_unavailable"
    PROBING_READING_PREVIOUS_IN_PROGRESS = "probing.reading.previous_in_progress"
    PROBING_READING_HOLD_RESERVE_ERROR = "probing.reading.hold_reserve_error"
    PROBING_READING_CHART_FETCH_FAILED = "probing.reading.chart_fetch_failed"
    PROBING_READING_TRANSITS_FAILED = "probing.reading.transits_failed"
    PROBING_READING_REFUSAL = "probing.reading.refusal"
    PROBING_READING_LLM_FAILED = "probing.reading.llm_failed"
    PROBING_READING_TIMEOUT_ABORT = "probing.reading.timeout_abort"
    PROBING_READING_DELIVERY_FAILED = "probing.reading.delivery_failed"
    PROBING_READING_FOLLOWUP_FALLBACK = "probing.reading.followup_fallback"
    PROBING_READING_FOLLOWUP_ERROR = "probing.reading.followup_error"


@dataclass(frozen=True)
class ReplySpec:
    """Rendered static reply text with metadata."""

    key: MessageKey
    language: str
    text: str


def _validate_button_titles(
    key_name: str,
    idx: int,
    raw_titles: object,
) -> dict[str, str | None]:
    if not isinstance(raw_titles, dict):
        raise ValueError(
            f"Template {key_name}.buttons[{idx}].title must be a language object"
        )
    normalized_titles: dict[str, str | None] = {}
    for t_lang, t_val in raw_titles.items():
        if t_lang not in _SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Template {key_name}.buttons[{idx}].title has unsupported "
                f"language {t_lang!r}"
            )
        if t_val is None:
            normalized_titles[t_lang] = None
            continue
        if not isinstance(t_val, str):
            raise ValueError(
                f"Template {key_name}.buttons[{idx}].title.{t_lang} must be a "
                "string or null"
            )
        trimmed = t_val.strip()
        if not (1 <= len(trimmed) <= _MAX_BUTTON_TITLE_LEN):
            raise ValueError(
                f"Template {key_name}.buttons[{idx}].title.{t_lang} must be "
                f"1..{_MAX_BUTTON_TITLE_LEN} chars (got {len(trimmed)})"
            )
        normalized_titles[t_lang] = trimmed

    hinglish_title = normalized_titles.get("hinglish")
    if not isinstance(hinglish_title, str) or not hinglish_title:
        raise ValueError(
            f"Template {key_name}.buttons[{idx}].title requires a non-empty "
            "'hinglish' fallback title"
        )
    return normalized_titles


def validate_button_definitions(
    key_name: str,
    raw_buttons: object,
) -> list[dict[str, Any]]:
    """Validate optional JSON 'buttons' metadata against WhatsApp & schema limits."""
    if not isinstance(raw_buttons, list):
        raise ValueError(f"Template {key_name}.buttons must be a JSON list")
    if len(raw_buttons) == 0 or len(raw_buttons) > _MAX_BUTTONS:
        raise ValueError(
            f"Template {key_name}.buttons must contain 1..{_MAX_BUTTONS} buttons "
            f"(got {len(raw_buttons)})"
        )

    validated: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, btn in enumerate(raw_buttons):
        if not isinstance(btn, dict):
            raise ValueError(f"Template {key_name}.buttons[{idx}] must be an object")
        btn_id = btn.get("id")
        if not isinstance(btn_id, str) or not btn_id.strip():
            raise ValueError(
                f"Template {key_name}.buttons[{idx}] must have a non-empty string id"
            )
        normalized_id = btn_id.strip()
        if len(normalized_id) > _MAX_BUTTON_ID_LEN:
            raise ValueError(
                f"Template {key_name}.buttons[{idx}].id must be "
                f"<= {_MAX_BUTTON_ID_LEN} chars (got {len(normalized_id)})"
            )
        if normalized_id in seen_ids:
            raise ValueError(
                f"Template {key_name}.buttons has duplicate button id {normalized_id!r}"
            )
        seen_ids.add(normalized_id)

        meaning = btn.get("meaning")
        if not isinstance(meaning, str) or meaning not in ALLOWED_BUTTON_MEANINGS:
            raise ValueError(
                f"Template {key_name}.buttons[{idx}] has unknown meaning {meaning!r}"
            )

        normalized_titles = _validate_button_titles(key_name, idx, btn.get("title"))
        validated.append(
            {
                "id": normalized_id,
                "meaning": meaning,
                "title": normalized_titles,
            }
        )
    return validated


@lru_cache(maxsize=1)
def _load_catalog() -> dict[str, dict[str, Any]]:
    """Load and validate all packaged JSON copy template files."""
    templates_pkg = importlib.resources.files(_TEMPLATES_PACKAGE)
    catalog: dict[str, dict[str, Any]] = {}
    for filename in _TEMPLATE_FILES:
        raw = templates_pkg.joinpath(filename).read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"{filename} must contain a top-level JSON object")
        for key_name, entry in data.items():
            if key_name in catalog:
                raise ValueError(f"Duplicate copy template key: {key_name}")
            if not isinstance(entry, dict):
                raise ValueError(f"Template entry {key_name} must be a JSON object")
            normalized_entry: dict[str, Any] = {}
            for field_name, val in entry.items():
                if field_name == "buttons":
                    normalized_entry["buttons"] = validate_button_definitions(
                        str(key_name), val
                    )
                else:
                    normalized_entry[str(field_name)] = (
                        str(val) if isinstance(val, str) else None
                    )
            catalog[str(key_name)] = normalized_entry
    return catalog


def list_all_templates() -> dict[str, dict[str, Any]]:
    """Return a deep copy of all loaded copy template entries."""
    return copy.deepcopy(_load_catalog())


def extract_placeholders(template_text: str) -> set[str]:
    """Return all {placeholder} names present in a template string."""
    return set(_PLACEHOLDER_RE.findall(template_text))


def _lookup_entry_and_lang(key: MessageKey, lang: str) -> tuple[dict[str, Any], str]:
    catalog = _load_catalog()
    entry = catalog.get(key.value)
    if entry is None:
        raise KeyError(f"Unknown copy template key: {key.value}")
    normalized_lang = (lang or "").strip().lower()
    if normalized_lang not in _SUPPORTED_LANGUAGES:
        normalized_lang = "hinglish"
    return entry, normalized_lang


def render_reply(
    key: MessageKey,
    lang: str = "hinglish",
    **vars: object,
) -> ReplySpec:
    """Render a MessageKey template with Hinglish-first fallback and strict vars."""
    entry, normalized_lang = _lookup_entry_and_lang(key, lang)

    template = entry.get(normalized_lang)
    resolved_lang = normalized_lang
    if not isinstance(template, str) or not template.strip():
        template = entry.get("hinglish")
        resolved_lang = "hinglish"

    if not isinstance(template, str) or not template.strip():
        raise ValueError(f"Template {key.value} has no non-empty 'hinglish' fallback")

    rendered = template.format(**vars) if extract_placeholders(template) else template
    return ReplySpec(key=key, language=resolved_lang, text=rendered)


def render_buttons(
    key: MessageKey,
    lang: str = "hinglish",
) -> list[dict[str, str]]:
    """Render validated JSON button definitions with Hinglish-first fallback."""
    entry, normalized_lang = _lookup_entry_and_lang(key, lang)

    raw_buttons = entry.get("buttons")
    if not isinstance(raw_buttons, list):
        raise ValueError(f"Template {key.value} has no 'buttons' metadata")

    rendered_buttons: list[dict[str, str]] = []
    for btn in raw_buttons:
        title_map = btn["title"]
        title = title_map.get(normalized_lang)
        if not isinstance(title, str) or not title.strip():
            title = title_map["hinglish"]
        rendered_buttons.append({"id": str(btn["id"]), "title": str(title)})
    return rendered_buttons
