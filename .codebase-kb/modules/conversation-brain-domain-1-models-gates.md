---
doc: modules/conversation-brain-domain-1-models-gates
title: Conversation Brain Domain — Models, Errors, Config, Compaction & Safety Gates
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/domain/__init__.py
  - services/conversation-brain/src/conversation_brain/domain/entities.py
  - services/conversation-brain/src/conversation_brain/domain/errors.py
  - services/conversation-brain/src/conversation_brain/domain/config_rules.py
  - services/conversation-brain/src/conversation_brain/domain/compaction_rules.py
  - services/conversation-brain/src/conversation_brain/domain/crisis_gate.py
  - services/conversation-brain/src/conversation_brain/domain/priority_gates.py
  - services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py
verified: true
---

# Conversation Brain Domain — Models, Errors, Config, Compaction & Safety Gates

## 1. Purpose
This subset of the `conversation-brain` pure domain layer defines core dataclasses, domain exception types, runtime config validation, context compaction and memory merging rules, pre-queue crisis classification, non-crisis priority gates, and persona draft guardrails. [services/conversation-brain/src/conversation_brain/domain/__init__.py:1-1]

## 2. Responsibilities and behaviour
- The module defines mutable `@dataclass` domain entities representing users, conversation state, turn queues, memory, chat messages, crisis/delayed jobs, hold settlement outbox items, birth profiles, compacted summaries, outbound notifications, and shadow trial logs. [services/conversation-brain/src/conversation_brain/domain/entities.py:21-22] [services/conversation-brain/src/conversation_brain/domain/entities.py:199-230]
- The module defines `BrainError` (subclass of `DomainError`) and specialized subclasses for orders, users, config, astrology, and LLM errors. [services/conversation-brain/src/conversation_brain/domain/errors.py:10-15] [services/conversation-brain/src/conversation_brain/domain/errors.py:165-166]
- `validate_admin_config_patch` rejects empty updates, unknown keys, type mismatches (`bool`, `int`, `str`, `dict`), and invalid enum strings for `default_flow`, `agent_trial_mode`, `default_reply_mode`, and `tester_flow_overrides`. [services/conversation-brain/src/conversation_brain/domain/config_rules.py:15-80]
- `select_messages_for_compaction` triggers compaction only when uncompacted message tokens reach `threshold_pct` of `context_window_tokens` and more than `min_recent_messages` uncompacted messages exist. [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:31-66]
- `merge_long_term_memory` deduplicates facts case-insensitively, refreshes recency by moving duplicates to the end, and caps `facts_json` at `max_facts` (default `MAX_LONG_TERM_MEMORY_FACTS` = `14`). [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:9-9] [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:69-100]
- `classify_crisis` normalizes text (NFC, zero-width stripping, spaced single-letter collapsing, leetspeak translation) and checks self-harm and domestic violence Latin/Unicode regexes with no external calls. [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:112-168]
- `build_crisis_helpline_message` and `build_crisis_checkin_message` build deterministic support messages using configured helpline numbers or defaults (`14416`, `112`, `181`). [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:94-98] [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:172-211]
- `evaluate_priority_gates` evaluates non-crisis gates in strict order: `abuse_paused_drop`, `polite_human_request`, `opt_out` (and same-turn auto-resume), `reply_mode_command`, abuse strikes, `sexual_advance_refusal`, hard refusals, consent gate, `underage_blocked`, and `pass`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:318-439]
- `resolve_effective_flow` resolves flow precedence as `user_flow_override` > `tester_flow_overrides[tester_group]` > `default_flow`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:160-172]
- `evaluate_draft` checks draft replies for `excessive_apology`, `raw_url`, `fear_guarantee`, `ai_human_claim`, `invented_astrology_fact`, `unlisted_price`, `invented_number`, `repeated_phrasing` (Jaccard >= `0.85`), `too_many_words`, `too_many_questions`, and when `current_goal` is in `INPUT_EXPECTING_GOALS`, `teaser_dead_end` and (if `require_cta`) `missing_question_or_cta`. [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:72-157]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `UserAccount` | class | `@dataclass` | Stores user identity, consent, opt-out, abuse strikes, language, reply mode, flow overrides, and active profile | [services/conversation-brain/src/conversation_brain/domain/entities.py:21-45] |
| `ConversationState` | class | `@dataclass` | Stores `active_flow`, `stage`, free-overview flag, probing/city/precautionary/chart/reading JSON, payment/hold/turn fields, and paywall/anger tracking | [services/conversation-brain/src/conversation_brain/domain/entities.py:48-74] |
| `TurnQueueItem` | class | `@dataclass` | Queued turn payload, `trace_id`, `status`, `attempts`, and lock timestamps | [services/conversation-brain/src/conversation_brain/domain/entities.py:77-89] |
| `UserLongTermMemory` | class | `@dataclass` | Holds `facts_json`, `core_worry`, and `current_mood` for a user | [services/conversation-brain/src/conversation_brain/domain/entities.py:92-98] |
| `ChatMessage` | class | `@dataclass` | Message direction, text, media ids, `delivery_status`, `is_compacted`, and `token_estimate` | [services/conversation-brain/src/conversation_brain/domain/entities.py:101-115] |
| `CrisisCheckInJob` | class | `@dataclass` | Scheduled crisis check-in job with `run_at`, `status`, `attempts`, and lock fields | [services/conversation-brain/src/conversation_brain/domain/entities.py:118-130] |
| `DelayedFlowJob` | class | `@dataclass` | Scheduled delayed flow job with `job_type`, `run_at`, `payload_json`, and `status` | [services/conversation-brain/src/conversation_brain/domain/entities.py:133-143] |
| `HoldSettlementOutboxItem` | class | `@dataclass` | Outbox item for hold settlement with `action`, `idempotency_key`, `status`, `attempts`, and `last_error` | [services/conversation-brain/src/conversation_brain/domain/entities.py:146-158] |
| `BirthProfile` | class | `@dataclass` | Birth date/time/place coordinates, `kundli_id`, `chart_media_id`, confirmation, `boundary_caution`, `is_under_12`, and `partial_dob_json` | [services/conversation-brain/src/conversation_brain/domain/entities.py:161-186] |
| `CompactedSummary` | class | `@dataclass` | Summarized chat history through `compacted_through_message_id` | [services/conversation-brain/src/conversation_brain/domain/entities.py:189-196] |
| `OutboundNotification` | class | `@dataclass` | Scheduled outbound notification with `notification_type`, `idempotency_key`, `payload_json`, `status`, `attempts`, lock timestamps, `last_error`, and `completed_at` | [services/conversation-brain/src/conversation_brain/domain/entities.py:199-214] |
| `ShadowTrialLog` | class | `@dataclass` | Shadow/trial comparison record with replies, actions, guardrail flags, cost, and latency | [services/conversation-brain/src/conversation_brain/domain/entities.py:217-230] |
| `BrainError` | class | `(DomainError)` | Base domain error for `conversation-brain` | [services/conversation-brain/src/conversation_brain/domain/errors.py:10-11] |
| `OrdersPermanentError` | class | `(message, *, status_code=404, http_status=None, domain_status="Hold Expired / Not Found", details=None)` | Non-retryable `400`/`404` orders error | [services/conversation-brain/src/conversation_brain/domain/errors.py:14-32] |
| `OrdersTransientError` | class | `(message, *, status_code=503, domain_status="Service Unavailable", details=None)` | Retryable orders error | [services/conversation-brain/src/conversation_brain/domain/errors.py:35-51] |
| `UserNotFoundError` | class | `(user_id: str)` | `404` error with code `USER_NOT_FOUND` | [services/conversation-brain/src/conversation_brain/domain/errors.py:54-64] |
| `InvalidConfigError` | class | `(message, *, details=None)` | `422` error with code `INVALID_CONFIG` | [services/conversation-brain/src/conversation_brain/domain/errors.py:67-82] |
| `OrdersConflictError` | class | `(message, *, domain_status="Insufficient Credits", code="ORDERS_CONFLICT", details=None)` | `409` orders conflict error | [services/conversation-brain/src/conversation_brain/domain/errors.py:85-102] |
| `AstrologyLocationError` | class | `(message, *, code="not_found_in_india_gazetteer", domain_status="Needs Location / Boundary Review", details=None)` | `422` astrology location error | [services/conversation-brain/src/conversation_brain/domain/errors.py:105-122] |
| `AstrologyError` | class | `(message, *, status_code=503, domain_status="All Providers Failed", code="ASTROLOGY_ERROR", details=None)` | Astrology service error | [services/conversation-brain/src/conversation_brain/domain/errors.py:125-143] |
| `AstrologyNotFoundError` | class | `(message="Kundli not found", *, code="NOT_FOUND", details=None)` | `404` subclass of `AstrologyError` | [services/conversation-brain/src/conversation_brain/domain/errors.py:146-162] |
| `LlmError` | class | `(message, *, status_code=503, domain_status="All Providers Failed", code="LLM_ERROR", details=None)` | LLM service error | [services/conversation-brain/src/conversation_brain/domain/errors.py:165-183] |
| `validate_admin_config_patch` | function | `(updates: dict[str, Any], defaults: dict[str, Any]) -> None` | Validates partial config patch against `defaults`; raises `InvalidConfigError` | [services/conversation-brain/src/conversation_brain/domain/config_rules.py:15-80] |
| `CompactionSelection` | class | `@dataclass(frozen=True)` | Selection outcome with `should_compact`, `messages_to_compact`, `messages_to_keep`, `total_tokens`, `threshold_tokens` | [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:12-20] |
| `estimate_message_tokens` | function | `(text: str) -> int` | Returns `1` for empty text, else `max(1, (len(stripped) + 3) // 4)` | [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:23-28] |
| `select_messages_for_compaction` | function | `(messages, *, context_window_tokens, threshold_pct=60, min_recent_messages=4) -> CompactionSelection` | Splits uncompacted messages into oldest to compact and newest `keep_count` to retain | [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:31-66] |
| `merge_long_term_memory` | function | `(memory, *, new_facts, core_worry=None, current_mood=None, max_facts=MAX_LONG_TERM_MEMORY_FACTS) -> UserLongTermMemory` | Deduplicates and caps facts at `max_facts` | [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:69-100] |
| `CrisisResult` | class | `@dataclass(frozen=True)` | Holds `category: CrisisCategory`, `matched_rule`, and property `is_crisis` | [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:101-110] |
| `classify_crisis` | function | `(text: str) -> CrisisResult` | Classifies text into `SELF_HARM`, `DOMESTIC_VIOLENCE`, or `NONE` | [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:133-169] |
| `resolve_helplines` | function | `(helplines: Mapping[str, Any] | None) -> dict[str, str]` | Merges valid string helpline overrides onto `_DEFAULT_HELPLINES` | [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:172-180] |
| `build_crisis_helpline_message` | function | `(category: CrisisCategory, helplines=None) -> str` | Builds helpline text for `SELF_HARM` or `DOMESTIC_VIOLENCE`, else `""` | [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:183-200] |
| `build_crisis_checkin_message` | function | `(helplines=None) -> str` | Builds follow-up check-in message referencing `self_harm` helpline | [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:203-211] |
| `GateDecision` | class | `@dataclass(frozen=True)` | Outcome of priority gates including `action`, `should_continue`, reply/replay text, alert fields, and state updates | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:133-157] |
| `resolve_effective_flow` | function | `(*, user_flow_override, tester_group, tester_flow_overrides, default_flow) -> str` | Picks effective flow by precedence | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:160-172] |
| `evaluate_priority_gates` | function | `(*, user, state, text, now, interactive_reply=None, abuse_handover_strikes=2, abuse_window_hours=24) -> GateDecision` | Evaluates non-crisis gates in strict order | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:318-439] |
| `GuardrailResult` | class | `@dataclass(frozen=True)` | Holds `passed: bool` and `flags: tuple[str, ...]` | [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:62-65] |
| `evaluate_draft` | function | `(draft_text, *, recent_bot_replies=(), known_chart_facts=(), listed_prices=(), allowed_numbers=(), max_words=70, max_questions=1, current_goal=None, require_cta=True) -> GuardrailResult` | Evaluates draft reply against persona, safety, and input-goal CTA rules | [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:72-157] |

## 4. Data and state
- Default entity values include `UserAccount.consent_status = ConsentStatus.PENDING`, `language = "hinglish"`, `reply_mode = "voice"`, `ConversationState.active_flow = "legacy"`, `stage = FlowStage.ONBOARDING`, `BirthProfile.timezone = "Asia/Kolkata"`, `confirmation_status = "collecting"`, and `OutboundNotification.status = OutboundNotificationStatus.PENDING`. [services/conversation-brain/src/conversation_brain/domain/entities.py:26-40] [services/conversation-brain/src/conversation_brain/domain/entities.py:51-52] [services/conversation-brain/src/conversation_brain/domain/entities.py:177-180] [services/conversation-brain/src/conversation_brain/domain/entities.py:208-208]
- Config enums are frozen sets: `VALID_FLOWS` (`"legacy"`, `"conv_v2"`, `"agent_trial"`, `"goal_guided"`), `VALID_TRIAL_MODES` (`"off"`, `"shadow"`, `"live"`, `"lead"`), `VALID_REPLY_MODES` (`"voice"`, `"text"`, `"both"`), and `ZERO_ALLOWED_INT_KEYS` (`"max_free_followups_per_reading"`). [services/conversation-brain/src/conversation_brain/domain/config_rules.py:9-12]
- Default helplines in `_DEFAULT_HELPLINES` are `self_harm: "14416"`, `emergency: "112"`, and `women: "181"`. [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:94-98]
- `ANGRY_ALERT_COOLDOWN_HOURS` is `6`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:19-19]

## 5. Key flows
### Non-crisis priority gates
1. If `user.abuse_paused` is truthy, return `abuse_paused_drop` with `should_continue=False`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:330-331]
2. If `_POLITE_HUMAN_RE` matches, return `polite_human_request` and emit `angry_human_request` alert only if `ANGRY_ALERT_COOLDOWN_HOURS` elapsed. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:336-350]
3. If `_OPT_OUT_RE` matches, return `opt_out` with `new_is_opted_out=True`; otherwise if `user.is_opted_out` is true, mark `auto_resumed = True` and `new_opted_out = False`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:353-362]
4. Reply-mode commands (`text`, `voice`, `both`) return `reply_mode_command`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:184-191] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:365-377]
5. `_evaluate_abuse_gate` increments `abuse_strike_count` within `abuse_window_hours` (otherwise resets to `1`); reaching `abuse_handover_strikes` sets `new_abuse_paused=True`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:194-236] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:380-390]
6. `_SEXUAL_ADVANCE_RE` returns `sexual_advance_refusal`; `_HARD_REFUSAL_RULES` (`death_prediction`, `sex_determination`, `black_magic`, `gambling_crypto_tip`, `medical_advice`, `credential_request`) returns `hard_refusal:{reason}`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:58-116] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:239-254] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:393-409]
7. If `user.consent_status != ConsentStatus.ACCEPTED`, `_evaluate_consent_gate` handles accept (replaying `held_first_message` if present), decline, or prompt (storing first non-empty message when `PENDING` and unset). [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:257-315] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:412-420]
8. If `user.is_underage_blocked` is truthy, return `underage_blocked`; otherwise return `pass` with `should_continue=True`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:423-439]

### Crisis classification
1. Empty or whitespace-only text returns `CrisisCategory.NONE`. [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:134-135]
2. `classify_crisis` checks `_SELF_HARM_LATIN_RULES`, `_SELF_HARM_UNICODE_RULES`, `_DOMESTIC_VIOLENCE_LATIN_RULES`, and `_DOMESTIC_VIOLENCE_UNICODE_RULES` in order, returning the first match. [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:140-168]

## 6. Dependencies
- Internal: `shared.errors.DomainError` [services/conversation-brain/src/conversation_brain/domain/errors.py:7-7], `conversation_brain.domain.copy` (`MessageKey`, `consent_buttons`, `render_reply`, `wrap_interactive_buttons`) [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:11-11] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:10-15], `conversation_brain.domain.state_machine` enums (`ConsentStatus`, `CrisisCategory`, `CrisisJobStatus`, `DelayedJobStatus`, `FlowStage`, `OutboundNotificationStatus`, `OutboxAction`, `OutboxStatus`, `TurnStatus`) [services/conversation-brain/src/conversation_brain/domain/entities.py:9-18] [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:12-12] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:17-17], and intra-shard imports of `entities` and `errors`. [services/conversation-brain/src/conversation_brain/domain/config_rules.py:7-7] [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:7-7] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:16-16]
- External: Python standard library only (`dataclasses`, `re`, `typing`, `unicodedata`, `collections.abc`). [services/conversation-brain/src/conversation_brain/domain/crisis_gate.py:5-9]

## 7. Configuration
- `validate_admin_config_patch` treats `max_free_followups_per_reading` as allowing integer `0`; all other `int` keys require `>= 1` and reject `bool`. [services/conversation-brain/src/conversation_brain/domain/config_rules.py:12-12] [services/conversation-brain/src/conversation_brain/domain/config_rules.py:36-42]
- `select_messages_for_compaction` defaults: `threshold_pct = 60`, `min_recent_messages = 4`. [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:35-36]
- `evaluate_priority_gates` defaults: `abuse_handover_strikes = 2`, `abuse_window_hours = 24`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:325-326]
- `evaluate_draft` defaults: `max_words = 70`, `max_questions = 1`, `current_goal = None`, `require_cta = True`. [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:79-82]
- NOT_IN_CODE: no environment variables are read directly in these files. searched: `grep "os\.environ|getenv|Settings" --path services/conversation-brain/src/conversation_brain/domain` (0 matches).

## 8. Errors and edge cases handled
- `validate_admin_config_patch` raises `InvalidConfigError` for empty patch, unknown keys, booleans passed for ints, blank strings, invalid enum values, and non-dict or invalid `tester_flow_overrides` entries. [services/conversation-brain/src/conversation_brain/domain/config_rules.py:20-80]
- `merge_long_term_memory` ignores whitespace-only facts and returns `[]` when `max_facts <= 0`. [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:82-84] [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:93-93]
- `select_messages_for_compaction` falls back to `estimate_message_tokens` when `token_estimate <= 0` and clamps `keep_count` to `max(1, min_recent_messages)`. [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:40-44] [services/conversation-brain/src/conversation_brain/domain/compaction_rules.py:57-57]
- `evaluate_draft` skips `invented_number` checks when `allowed_numbers` is empty, and excludes numbers already matched as prices (`price_numbers_seen`). [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:108-126]
- When `current_goal` is in `INPUT_EXPECTING_GOALS` (`collect_birth_details`, `confirm_birth_details`, `probe_worry`), `evaluate_draft` flags `teaser_dead_end` on empty text or `_TEASER_DEAD_END_RE` without `"?"`, and flags `missing_question_or_cta` when `require_cta` is true and neither `"?"` nor `_CTA_PHRASE_RE` matches. [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:36-42] [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:151-155]

## 9. Tests
- `test_3_1a_2_self_harm_direct_and_obfuscated`, `test_3_1a_2_domestic_violence_inputs`, `test_3_1a_2_benign_astrology_and_stress_inputs`. [services/conversation-brain/tests/unit/test_crisis_gate_unit.py:20-52]
- `test_3_1b_1_abuse_two_strike_handover_and_silent_drop`, `test_3_1b_2_abuse_window_no_auto_decay_and_reset_outside_24h`, `test_3_1b_3_polite_human_request_alert_cooldown_without_pause`, `test_3_1b_4_opt_out_and_immediate_auto_resume`, `test_3_1b_5_reply_mode_commands`, `test_3_1b_6_sexual_advances_and_hard_refusals`, `test_3_1b_7_strict_gate_order`, `test_3_1b_8_consent_pending_holds_first_message_without_overwrite`, `test_3_1b_9_consent_decline_reprompt_and_accept_replay`, `test_3_1b_11_effective_flow_resolution_precedence`. [services/conversation-brain/tests/unit/test_priority_gates_and_admin_unit.py:149-535]
- `test_3_2a_11_long_term_memory_dedup_and_14_fact_cap`. [services/conversation-brain/tests/unit/test_language_chart_compaction_unit.py:428-428]

## 10. Unknowns and gaps
- UNKNOWN: Runtime values of `defaults` passed to `validate_admin_config_patch` and `helplines` passed to crisis message builders are supplied by callers outside this shard.
- UNKNOWN: The full list of regex patterns in `_SELF_HARM_LATIN_RULES`, `_SELF_HARM_UNICODE_RULES`, `_DOMESTIC_VIOLENCE_LATIN_RULES`, and `_DOMESTIC_VIOLENCE_UNICODE_RULES` in `crisis_gate.py:34-91` was not enumerated line by line.
