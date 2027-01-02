---
doc: modules/conversation-brain-domain-1-rules-flows
title: Conversation Brain Domain — Birth, Language, Paywall, Probing Rules & Flows
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/domain/birth_rules.py
  - services/conversation-brain/src/conversation_brain/domain/language_rules.py
  - services/conversation-brain/src/conversation_brain/domain/paywall_rules.py
  - services/conversation-brain/src/conversation_brain/domain/probing_rules.py
  - services/conversation-brain/src/conversation_brain/domain/flows/__init__.py
  - services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py
  - services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py
  - services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py
  - services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py
verified: true
---

# Conversation Brain Domain — Birth, Language, Paywall, Probing Rules & Flows

## 1. Purpose
This subset of the conversation-brain domain layer provides pure rules for birth-detail extraction and age guards, language detection and switching, paywall anti-spam cadence and UTR parsing, probing/precautionary helpers, and the four flow engines (Legacy, Conv v2, Agent Trial, Goal-Guided). [services/conversation-brain/src/conversation_brain/domain/flows/__init__.py:1-1]

## 2. Responsibilities and behaviour
- `evaluate_age_guard` checks completed age against `underage_cutoff_years` (`18`) and `child_safe_cutoff_years` (`12`), asking for parent clarification when `age < 10` without child context or relationship (`child`, `daughter`, `son`). [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:272-323]
- `worry_text_from_confirmation` returns `""` for bare confirmations (button tap or confirm phrases, `_RE_CONFIRM_FILLER`, and emoji only) and otherwise returns the remaining text (stripping the matching confirm button title line when present). [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:418-421] [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:445-466]
- `extract_birth_details` delegates `flow_response` payloads to `_extract_from_flow_response`; otherwise extracts name, time, birthplace, and date with partial-DOB stitching. [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:503-549]
- `format_readback_summary` formats date, time (marking `Approximate`), and resolved place without exposing `boundary_caution`. [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:803-814]
- `detect_language` returns `hindi` if Devanagari characters are present, `hinglish` if any `_HINGLISH_MARKERS` hit, `english` when `english_hits >= 2` or `(len(words) >= 3 and english_hits >= 1)`, else `hinglish`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:183-204]
- `evaluate_language_turn` locks language on interactive button tap or explicit request, ignores auto-switching when locked, and offers switch buttons once `new_streak >= auto_switch_streak` (`2`). [services/conversation-brain/src/conversation_brain/domain/language_rules.py:215-297]
- `evaluate_paywall_pitch` resets daily counts by IST date, allows immediate pitches on explicit payment requests, suppresses simple acknowledgements, and enforces `paywall_daily_cap` (`3`), `paywall_min_gap_hours` (`6`), and `new_non_ack < 3`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:114-189]
- `extract_utr` extracts a 12-22 character alphanumeric UTR candidate (requiring a digit when scanned per token); `is_cancel_utr` checks normalized text against `_UTR_CANCEL_TERMS`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:192-210]
- `evaluate_probing_turn` tracks `probe_count`, `asked_questions`, `answers`, `topic`, and `worry`, clamping `max_free_probes` to `_MAX_ALLOWED_FREE_PROBES` (`3`) and stopping early on `is_hurried_or_detailed`. [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:16-16] [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:275-342]
- `evaluate_goal_guided_probing_turn` checks the hard cap (`probe_count >= effective_max`), `hurried_or_irritated`, `affirmative_with_worry`, and `detailed_worry` triggers without incrementing `probe_count`, returning `GoalGuidedProbingDecision`. [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:216-272]
- `evaluate_legacy_prechecks` detects incomplete 3-digit years, pending payment-link resends, and paid question acknowledgements; `evaluate_side_talk` matches static rules or signals `needs_llm_companion=True`. [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:111-176]
- `evaluate_mind_pass` skips `structured_probe` and `full_reading`, emits an angry alert on `ANGRY_ALERT_COOLDOWN_HOURS` cooldown, chooses angry/worried empathy prefixes, and merges memory facts. [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:83-83] [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:207-259]
- `verify_extracted_fields` discards Conv v2 `birth_date`, `birth_time`, or other extracted fields not grounded in `user_text`; `evaluate_conv_v2_stop_condition` stops on `probe_count >= 2`, `latest_answer_word_count >= 40`, `is_hurried_or_irritated`, or `exchange_count >= 4`. [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:60-118]
- `resolve_agent_trial_outcome` never serves trial replies in `off` or `shadow` mode, serves `candidate_reply_text` in `live` or `lead` only when valid (no `llm_failed`, non-empty, no `guardrail_flags`, `judge_passed`), and otherwise falls back to `mind_pass_fallback_text` or `live_reply_text`. [services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py:20-77]
- `is_goal_guided_eligible` returns `True` only when `consent_status == ConsentStatus.ACCEPTED`, not both `pending_utr_claim` and `pending_payment_order_id` are truthy, `pending_precautionary_json` is `None`, and `state.stage` is in `_ELIGIBLE_STAGES`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:169-185]
- `will_guided_readback_fire` returns `True` when `verified_slots` merged with `profile` satisfy name, DOB, time, birthplace, and either `location_match_type == "exact"` or saved coordinates. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:122-160]
- `build_turn_brief` assembles a `TurnBrief` deterministically by resolving `current_goal`, collecting persisted birth/worry slots, computing `missing_slots`, deriving `mood`, picking `allowed_buttons`, and copying truthy `memory.facts_json` entries. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:315-356]
- `parse_goal_guided_output` validates `reply_text`, `extracted_slots`, `detour_handled`, `selected_buttons`, and `goal_signal` against `VALID_GOAL_SIGNALS`, returning `None` on invalid payloads. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:359-388]
- `validate_goal_guided_slots` delegates slot grounding to `verify_extracted_fields`; `validate_selected_buttons` returns `True` only when every button ID is in `allowed_buttons`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:391-409]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `AgeGuardResult` | class | `@dataclass(frozen=True)` | Outcome of age-guard evaluation | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:181-189] |
| `BirthUncertaintyDefaults` | class | `@dataclass(frozen=True)` | Midpoint defaults with `from_config(raw)` classmethod | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:192-223] |
| `ExtractedBirthDetails` | class | `@dataclass(frozen=True)` | Normalized birth details from text or interactive form | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:226-238] |
| `has_child_context` | function | `(text: str) -> bool` | Checks `_CHILD_CONTEXT_MARKERS` | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:266-269] |
| `evaluate_age_guard` | function | `(*, birth_date, reference_date, relationship="self", child_context_mentioned=False, underage_cutoff_years=18, child_safe_cutoff_years=12) -> AgeGuardResult` | Evaluates 18+ and <12 age rules | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:272-323] |
| `filter_child_safe_topics` | function | `(topics: list[str]) -> list[str]` | Filters out `_CHILD_UNSAFE_TOPICS` | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:326-328] |
| `validate_birth_date` | function | `(birth_date: date, reference_date: date) -> str | None` | Rejects dates `< 1900-01-01` or `> reference_date` | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:331-337] |
| `detect_family_relationship` | function | `(text: str) -> str | None` | Matches `_RELATIONSHIP_KEYWORDS` | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:340-346] |
| `is_post_confirm_edit_request` | function | `(text: str) -> bool` | Matches both edit verb and edit field markers | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:349-358] |
| `is_birth_fix_intent` | function | `(text, interactive_reply=None) -> bool` | Checks fix button IDs or correction words | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:361-376] |
| `is_birth_confirm_intent` | function | `(text, interactive_reply=None) -> bool` | Checks confirm button IDs or confirm regex without negation | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:395-411] |
| `worry_text_from_confirmation` | function | `(text, interactive_reply=None) -> str` | Returns empty string for bare confirmations, else remaining text | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:445-466] |
| `is_chart_request` | function | `(text: str) -> bool` | Checks `_CHART_REQUEST_MARKERS` | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:469-472] |
| `parse_city_choice` | function | `(text, interactive_reply, num_candidates) -> int | None` | Parses 1-based choice to 0-based index | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:475-500] |
| `extract_birth_details` | function | `(*, text, interactive_reply, reference_date, defaults, existing_partial_dob=None) -> ExtractedBirthDetails` | Extracts birth details from flow response or text | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:503-549] |
| `format_readback_summary` | function | `(profile: BirthProfile) -> str` | Builds read-back summary string | [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:803-814] |
| `LanguageTurnDecision` | class | `@dataclass(frozen=True)` | Outcome of language turn evaluation | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:171-180] |
| `detect_language` | function | `(text: str) -> str` | Returns `hindi`, `english`, or `hinglish` | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:183-204] |
| `detect_explicit_language_request` | function | `(text: str) -> str | None` | Matches `_EXPLICIT_SWITCH_PATTERNS` | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:207-212] |
| `evaluate_language_turn` | function | `(*, text, current_language="hinglish", language_locked=False, non_hinglish_streak=0, last_detected_non_hinglish=None, interactive_reply_id=None, auto_switch_streak=2) -> LanguageTurnDecision` | Evaluates switch/lock/streak rules | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:215-297] |
| `PaywallDecision` | class | `@dataclass(frozen=True)` | Outcome of paywall cadence check | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:77-85] |
| `is_simple_ack` | function | `(text: str) -> bool` | Returns `True` for empty text or `_SIMPLE_ACKS` | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:99-104] |
| `is_explicit_payment_request` | function | `(text: str) -> bool` | Matches `_EXPLICIT_PAYMENT_PATTERNS` | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:107-111] |
| `evaluate_paywall_pitch` | function | `(*, text, now, paywall_pitches_today, paywall_pitch_date_ist, last_paywall_pitch_at, non_ack_turns_since_pitch, paywall_daily_cap=3, paywall_min_gap_hours=6) -> PaywallDecision` | Evaluates paywall pitch eligibility | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:114-189] |
| `extract_utr` | function | `(text: str) -> str | None` | Extracts 12-22 char alphanumeric UTR | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:192-204] |
| `is_cancel_utr` | function | `(text: str) -> bool` | Checks `_UTR_CANCEL_TERMS` | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:207-210] |
| `ProbingDecision` | class | `@dataclass(frozen=True)` | Outcome of probing turn | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:147-155] |
| `GoalGuidedProbingDecision` | class | `@dataclass(frozen=True)` | Outcome of goal_guided probing cap and trigger check | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:158-166] |
| `detect_topic` | function | `(text: str) -> str` | Returns matched topic or `general` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:169-175] |
| `is_hurried_or_irritated` | function | `(text: str) -> bool` | Checks `_GOAL_GUIDED_HURRIED_RE` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:178-180] |
| `is_detailed_worry` | function | `(text: str) -> bool` | True when `>= 15` words or `>= 100` chars | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:183-187] |
| `is_hurried_or_detailed` | function | `(text: str) -> bool` | Checks `_LEGACY_HURRIED_MARKERS` or `is_detailed_worry` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:190-194] |
| `is_short_affirmative` | function | `(text: str) -> bool` | Checks normalized text against `_SHORT_AFFIRMATIVES` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:197-200] |
| `evaluate_goal_guided_probing_turn` | function | `(probing_state, *, text, max_free_probes=2) -> GoalGuidedProbingDecision` | Checks hard probing cap and reading triggers without incrementing count | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:216-272] |
| `evaluate_probing_turn` | function | `(probing_state, *, text, max_free_probes=2) -> ProbingDecision` | Advances probing state and picks next question or stops | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:275-342] |
| `is_repeat_last_reading_request` | function | `(text: str) -> bool` | Checks `_REPEAT_MARKERS` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:345-348] |
| `build_interactive_buttons` | function | `(body_text, buttons) -> dict[str, Any]` | Wraps interactive buttons via `wrap_interactive_buttons` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:351-356] |
| `precautionary_buttons` | function | `(body_text: str) -> dict[str, Any]` | Builds Confirm/Cancel button payload using `precautionary_button_items` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:359-361] |
| `parse_precautionary_choice` | function | `(text, interactive_reply) -> str | None` | Returns `confirm`, `cancel`, or `None` | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:364-386] |
| `AgentTrialDecision` | class | `@dataclass(frozen=True)` | Outcome of Agent Trial resolution | [services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py:9-17] |
| `resolve_agent_trial_outcome` | function | `(*, trial_mode, live_reply_text, candidate_reply_text, candidate_actions=(), guardrail_flags=(), judge_passed=True, llm_failed=False, mind_pass_fallback_text=None, reasoning_summary=None) -> AgentTrialDecision` | Picks live, trial, or fallback reply | [services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py:20-77] |
| `ConvV2VerificationResult` | class | `@dataclass(frozen=True)` | Holds `verified_fields` and `discarded_fields` | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:12-15] |
| `ConvV2StopDecision` | class | `@dataclass(frozen=True)` | Holds `should_stop` and `reason` | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:18-21] |
| `is_conv_v2_eligible` | function | `(*, consent_accepted, has_received_free_overview) -> bool` | True only post-consent and pre-free-overview | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:24-30] |
| `verify_extracted_fields` | function | `(*, user_text, extracted, existing_fields=None) -> ConvV2VerificationResult` | Grounds extracted fields against `user_text` | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:60-94] |
| `should_skip_readback_on_estimate` | function | `(*, estimate_applied: bool) -> bool` | Returns `bool(estimate_applied)` | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:97-99] |
| `evaluate_conv_v2_stop_condition` | function | `(*, probe_count, latest_answer_word_count, is_hurried_or_irritated, exchange_count) -> ConvV2StopDecision` | Checks Conv v2 stop thresholds | [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:102-118] |
| `TurnBrief` | class | `@dataclass(frozen=True)` | Context payload with `to_payload()` for the Goal-Guided Responder | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:62-94] |
| `GoalGuidedOutput` | class | `@dataclass(frozen=True)` | Structured output returned by `goal_guided_responder` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:97-105] |
| `will_guided_readback_fire` | function | `(*, profile, verified_slots, location_match_type) -> bool` | True when verified slots plus profile satisfy guided read-back | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:122-160] |
| `is_goal_guided_eligible` | function | `(*, consent_status, state) -> bool` | Checks consent, payment/precautionary exclusions, and `_ELIGIBLE_STAGES` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:169-185] |
| `resolve_current_goal` | function | `(*, state, profile) -> str` | Maps stage/confirmation status to `confirm_birth_details`, `collect_birth_details`, `probe_worry`, or `post_overview_chat` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:188-204] |
| `collect_known_slots` | function | `(*, profile, state) -> dict[str, Any]` | Extracts persisted birth fields and `probing_state_json` `worry`/`topic` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:216-241] |
| `compute_missing_slots` | function | `(*, current_goal, collected_slots) -> tuple[str, ...]` | Returns missing `_REQUIRED_BIRTH_SLOTS` or `("worry",)` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:278-290] |
| `derive_user_mood` | function | `(*, text, memory) -> str` | Derives mood from `memory.current_mood`, `_MOOD_KEYWORDS`, or `"neutral"` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:293-305] |
| `allowed_buttons_for_goal` | function | `(current_goal: str) -> tuple[str, ...]` | Returns `("birth_confirm", "birth_fix")` for `confirm_birth_details`, else `()` | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:308-312] |
| `build_turn_brief` | function | `(*, state, profile, memory, language, text, compacted_summary="", recent_turns=()) -> TurnBrief` | Assembles typed `TurnBrief` without LLM calls | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:315-356] |
| `parse_goal_guided_output` | function | `(raw: Any) -> GoalGuidedOutput | None` | Strictly validates structured JSON output | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:359-388] |
| `validate_goal_guided_slots` | function | `(*, user_text, extracted_slots) -> ConvV2VerificationResult` | Calls `verify_extracted_fields` for slot grounding | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:391-397] |
| `validate_selected_buttons` | function | `(*, selected_buttons, allowed_buttons) -> bool` | Checks all selected button IDs are allowed | [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:400-409] |
| `LegacyPrecheckResult` | class | `@dataclass(frozen=True)` | Precheck result `kind` and `reply_text` | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:86-91] |
| `SideTalkResult` | class | `@dataclass(frozen=True)` | Side-talk match result and `needs_llm_companion` | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:94-99] |
| `MindPassDecision` | class | `@dataclass(frozen=True)` | Mind Pass skip flag, prefix, merged facts, anger alert | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:102-108] |
| `evaluate_legacy_prechecks` | function | `(text, *, has_confirmed_profile, has_received_free_overview, has_paid_credits, has_pending_payment_link=False) -> LegacyPrecheckResult` | Runs Legacy deterministic prechecks | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:111-147] |
| `evaluate_side_talk` | function | `(text, *, stage, language="hinglish") -> SideTalkResult` | Matches static side-talk rules or flags LLM companion | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:150-176] |
| `should_skip_mind_pass` | function | `(*, turn_kind: str) -> bool` | Checks `_SKIP_MIND_PASS_KINDS` | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:179-181] |
| `merge_memory_facts` | function | `(existing_facts, new_facts, *, max_facts=14) -> tuple[str, ...]` | Deduplicates and keeps newest `max_facts` | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:184-204] |
| `evaluate_mind_pass` | function | `(*, text, turn_kind, now, last_angry_alert_at=None, existing_facts=(), extracted_facts=(), angry_cooldown_hours=ANGRY_ALERT_COOLDOWN_HOURS, max_facts=MAX_LONG_TERM_MEMORY_FACTS, context_empathy_json=None) -> MindPassDecision` | Computes empathy prefix, merged facts, and anger alert | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:207-259] |
| `apply_mind_pass_to_reply` | function | `(reply_text: str, decision: MindPassDecision) -> str` | Prepends `empathy_prefix` unless skipped or already prefixed | [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:262-274] |

## 4. Data and state
- `BirthUncertaintyDefaults` defaults: `morning` `09:00`, `afternoon` `14:00`, `evening` `19:00`, `night` `22:00`, `unknown` `12:00`, `month_only_day = 15`, `year_only_month = 7`, `year_only_day = 1`. [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:194-201]
- `_BUTTON_TO_LANG` maps `lang_switch_english`, `lang_switch_hindi`, and `lang_switch_hinglish` to `english`, `hindi`, and `hinglish`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:164-168]
- `evaluate_probing_turn` stores durable keys `probe_count`, `asked_questions`, `answers`, `topic`, and `worry`. [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:309-315] [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:329-335]
- `VALID_GOAL_SIGNALS` is `continue`, `ready_for_confirm`, and `escalate_deterministic`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:24-30]
- `_ELIGIBLE_STAGES` is `FlowStage.BIRTH_COLLECTION`, `FlowStage.PROBING`, and `FlowStage.POST_OVERVIEW`; `_REQUIRED_BIRTH_SLOTS` is `display_name`, `birth_date`, `birth_time`, and `birthplace`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:32-38] [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:59-59]

## 5. Key flows
### Paywall pitch cadence
1. Compute `ist_today` and reset `pitches_today` if `paywall_pitch_date_ist != ist_today`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:126-127]
2. Allow immediately with `reason="explicit_request"` if `is_explicit_payment_request(text)` matches. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:129-136]
3. Suppress with `reason="simple_ack"` without incrementing `non_ack_turns_since_pitch` if `is_simple_ack(text)` is true. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:138-145]
4. Block if `pitches_today >= paywall_daily_cap`, `min_gap_not_elapsed`, or `new_non_ack < 3`; otherwise allow with `reason="allowed"`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:147-189]

### Language auto-switch
1. Interactive switch button ID or explicit switch pattern immediately returns `language_locked=True`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:227-249]
2. When already locked, return `current_language` unchanged with no buttons. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:252-260]
3. On consecutive non-Hinglish turns matching `last_detected_non_hinglish`, increment streak and emit switch buttons at `auto_switch_streak`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:263-297]

## 6. Dependencies
- Internal: legacy_flow.py imports `MAX_LONG_TERM_MEMORY_FACTS` from `compaction_rules`, `MessageKey` and `render_reply` from `copy`, and `ANGRY_ALERT_COOLDOWN_HOURS` from `priority_gates`. [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:10-12]
- Internal: goal_guided_flow.py imports `BirthProfile`, `ConversationState`, `UserLongTermMemory` from `entities`, `ConvV2VerificationResult` and `verify_extracted_fields` from `conv_v2_flow`, and `ConsentStatus`, `FlowStage`, `ProfileConfirmStatus` from `state_machine`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:8-21]
- External: Python standard library only (`dataclasses`, `datetime`, `re`, `typing`). [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:5-8]

## 7. Configuration
- `BirthUncertaintyDefaults.from_config` reads `morning`, `afternoon`, `evening`, `night`, `unknown`, `month_only_day`, and `year_only_month_day` (`"07-01"` default) from `raw` dict. [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:205-223]
- `evaluate_paywall_pitch` defaults: `paywall_daily_cap = 3`, `paywall_min_gap_hours = 6`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:122-123]
- `evaluate_language_turn` default: `auto_switch_streak = 2`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:223-223]
- `evaluate_probing_turn` and `evaluate_goal_guided_probing_turn` default: `max_free_probes = 2`. [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:220-220] [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:279-279]
- NOT_IN_CODE: no environment variables are read directly in these files. searched: `grep "os\.environ|getenv|Settings" --path services/conversation-brain/src/conversation_brain/domain` (0 matches).

## 8. Errors and edge cases handled
- `resolve_agent_trial_outcome` coerces unknown `trial_mode` values to `"off"`. [services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py:33-35]
- `parse_city_choice` returns `None` when `num_candidates <= 0` or parsed index is out of bounds. [services/conversation-brain/src/conversation_brain/domain/birth_rules.py:475-500]
- `evaluate_mind_pass` ignores `context_empathy_json` (`del context_empathy_json`); `evaluate_side_talk` ignores `stage` (`del stage`). [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:157-157] [services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py:220-220]
- `verify_extracted_fields` ignores `existing_fields` (`del existing_fields`) and skips `None` or empty strings. [services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py:67-77]
- `derive_user_mood` returns lowercased non-blank `memory.current_mood`, else the first matching mood in `_MOOD_KEYWORDS` (`anxious`, `sad`, `frustrated`, `hopeful`), else `"neutral"`. [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:40-57] [services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py:293-305]

## 9. Tests
- `test_3_1b_10_age_guard_rules_and_child_safe_filter`. [services/conversation-brain/tests/unit/test_priority_gates_and_admin_unit.py:480-480]
- `test_3_2a_8_smart_language_switching_and_locking`. [services/conversation-brain/tests/unit/test_language_chart_compaction_unit.py:132-132]
- `test_3_2c_06_paywall_daily_cap_6h_gap_and_ist_reset`, `test_3_2c_07_paywall_simple_ack_cadence_and_explicit_bypass`. [services/conversation-brain/tests/unit/test_paywall_and_utr_unit.py:214-277]
- `test_3_2b_1_durable_probing_zero_hold_and_hurried_stop`, `test_3_2b_3_precautionary_confirm_cancel_and_overview_skip`. [services/conversation-brain/tests/unit/test_probing_followup_and_precautionary_unit.py:164-164] [services/conversation-brain/tests/unit/test_probing_followup_and_precautionary_unit.py:434-434]
- `test_3_3_02_legacy_prechecks`, `test_3_3_03_legacy_static_side_talk_preserves_birth_stage`, `test_3_3_05_mind_pass_skipped_on_structured_probe_and_full_reading`, `test_3_3_08_conv_v2_entry_check_consented_pre_overview_only`, `test_3_3_09_conv_v2_anti_hallucination_verifier`, `test_3_3_10_conv_v2_estimate_and_stop_conditions`, `test_3_3_15_agent_trial_live_pass_and_fallback`, `test_3_3_16_agent_trial_lead_pass_and_safety_fallback`. [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:201-201] [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:233-233] [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:284-284] [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:363-398] [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:576-616]
- `test_c2_3b_fix1_8_ready_for_reading_removed_from_schema_and_signals`. [services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py:486-502]

## 10. Unknowns and gaps
- UNKNOWN: Internal date/time/place regex helper bodies in `birth_rules.py:552-793` (`_extract_from_flow_response`, `_parse_exact_date`, `_extract_date_with_stitch`, `_extract_time`, `_extract_birthplace`, `_is_plausible_place`) were not read line by line.
- UNKNOWN: Full keyword tuples in `_SIDE_TALK_RULES` (`legacy_flow.py:21-71`), `_HINGLISH_MARKERS`/`_ENGLISH_COMMON_WORDS` (`language_rules.py:13-138`), and `_TOPIC_KEYWORDS`/`_PROBE_QUESTIONS_BY_TOPIC` (`probing_rules.py:81-144`) were not enumerated individually.
