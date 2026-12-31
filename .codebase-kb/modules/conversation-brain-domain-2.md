---
doc: modules/conversation-brain-domain-2
title: Conversation Brain Domain (Flow Nodes, Transitions, Rules, Prompts & Ports)
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/compaction.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/conv_v2.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/goal_guided.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/language.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/precautionary.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/priority_gates.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/probing.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/reading.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/repeat_reading.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/side_talk.py
  - services/conversation-brain/src/conversation_brain/domain/flows/nodes/utr_side_flow.py
  - services/conversation-brain/src/conversation_brain/domain/flows/transitions.py
  - services/conversation-brain/src/conversation_brain/domain/language_rules.py
  - services/conversation-brain/src/conversation_brain/domain/paywall_rules.py
  - services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py
  - services/conversation-brain/src/conversation_brain/domain/priority_gates.py
  - services/conversation-brain/src/conversation_brain/domain/probing_rules.py
  - services/conversation-brain/src/conversation_brain/domain/prompts/__init__.py
  - services/conversation-brain/src/conversation_brain/domain/prompts/registry.py
  - services/conversation-brain/src/conversation_brain/domain/prompts/schemas.py
  - services/conversation-brain/src/conversation_brain/domain/reading_rules.py
  - services/conversation-brain/src/conversation_brain/domain/script_splitter.py
  - services/conversation-brain/src/conversation_brain/domain/state_machine.py
  - services/conversation-brain/src/conversation_brain/ports/__init__.py
  - services/conversation-brain/src/conversation_brain/ports/clients.py
  - services/conversation-brain/src/conversation_brain/ports/providers.py
  - services/conversation-brain/src/conversation_brain/ports/repositories.py
verified: true
---

# Conversation Brain Domain (Flow Nodes, Transitions, Rules, Prompts & Ports)

## 1. Purpose
This area holds pure domain logic for `conversation-brain`: flow node descriptors, the centralized `FlowStage` transition guard, status `StrEnum` state machines, priority gates, language detection and switching, paywall cadence and UTR parsing, persona guardrails, probing rules, reading prompt builders and overrides, voice/text splitting, the versioned Markdown prompt registry with JSON schemas, and `Protocol` ports for clients, providers, and repositories. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:1-22] [services/conversation-brain/src/conversation_brain/domain/state_machine.py:1-6] [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:1-35] [services/conversation-brain/src/conversation_brain/ports/__init__.py:1-1]

## 2. Responsibilities and behaviour
- Eleven `HandlerFlowNode` subclasses (`CompactionNode`, `ConvV2Node`, `GoalGuidedNode`, `LanguageNode`, `PrecautionaryNode`, `PriorityGatesNode`, `ProbingNode`, `ReadingNode`, `RepeatReadingNode`, `SideTalkNode`, `UtrSideFlowNode`) register flow node names and display labels without embedding handler bodies. [services/conversation-brain/src/conversation_brain/domain/flows/nodes/compaction.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/conv_v2.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/goal_guided.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/language.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/precautionary.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/priority_gates.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/probing.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/reading.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/repeat_reading.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/side_talk.py:8-15] [services/conversation-brain/src/conversation_brain/domain/flows/nodes/utr_side_flow.py:8-15]
- `ALLOWED_STAGE_TRANSITIONS` defines the directed graph of valid `FlowStage` moves; `StageTransitionGuard.is_allowed` always allows self-transitions where `source == target`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:24-68] [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:106-109]
- On a disallowed transition, `StageTransitionGuard.transition` raises `InvalidStageTransitionError` when `strict` is `True`; when `strict` is `False`, it logs `stage_transition_invalid`, calls `_emit_alert`, and applies `state.stage = target` (comment notes D-083: so live users are never stranded). [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:128-156]
- `evaluate_priority_gates` evaluates non-crisis gates in fixed order: `abuse_paused_drop`, `polite_human_request` (6h cooldown alert), `opt_out` (with same-turn auto-resume for subsequent turns), `reply_mode_command`, window-based abuse strike/pause, `sexual_advance_refusal`, `hard_refusal` rules, consent gate (`consent_accepted`, `consent_declined`, `consent_prompt` holding the first pending message), `underage_blocked`, then `pass`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:239-247] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:266-304] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:307-428]
- `resolve_effective_flow` chooses `user_flow_override` first, then `tester_flow_overrides[tester_group]`, then `default_flow`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:154-166]
- `detect_language` returns `hindi` if Devanagari characters match, `hinglish` if empty, no Latin words, or any `_HINGLISH_MARKERS` hit, `english` if `english_hits >= 2` or `(len(words) >= 3 and english_hits >= 1)`, else `hinglish`. [services/conversation-brain/src/conversation_brain/domain/language_rules.py:183-204]
- `evaluate_language_turn` locks immediately on an interactive switch button (`_BUTTON_TO_LANG`) or explicit switch regex, skips auto-switch once `language_locked` is `True`, and offers `interactive_buttons` when consecutive non-Hinglish turns reach `auto_switch_streak` (default `2`). [services/conversation-brain/src/conversation_brain/domain/language_rules.py:215-297]
- `evaluate_paywall_pitch` resets daily counts on IST calendar date change, allows immediately on `explicit_request`, suppresses on `simple_ack`, `daily_cap_reached` (default `3`), `min_gap_not_elapsed` (default `6` hours), or `cadence_not_met` (`new_non_ack < 3`), and allows otherwise. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:114-189]
- `extract_utr` matches 12-22 uppercase alphanumeric characters (`_UTR_CANDIDATE_RE`) after stripping spaces/hyphens, or scans whitespace/punctuation-delimited tokens containing at least one digit; `is_cancel_utr` checks normalized text against `_UTR_CANCEL_TERMS`. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:59-74] [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:192-210]
- `evaluate_draft` checks a candidate reply for `excessive_apology` (>=2 matches), `raw_url`, `fear_guarantee`, `ai_human_claim`, `invented_astrology_fact`, `unlisted_price`, `invented_number` (only when `allowed_numbers` is non-empty), `repeated_phrasing` (exact match or Jaccard >= `0.85` against `recent_bot_replies`), `too_many_words` (`max_words=70`), and `too_many_questions` (`max_questions=1`). [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:47-124]
- `evaluate_probing_turn` accumulates `answers`, preserves a non-`general` topic, appends `worry` with `"; "`, caps `max_free_probes` to `[0, 3]`, stops if probe count reaches the cap or `is_hurried_or_detailed` is `True` (`_HURRIED_MARKERS`, `>= 15` words, or `>= 100` chars), otherwise renders the next topic-specific probe question. [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:128-216]
- `detect_reading_overrides` flags child-safe (`is_under_12`, setting `include_marriage_windows=not is_under_12`), grief/bereavement, and body/weight sensitive topics and attaches corresponding prompt instruction clauses. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:52-89]
- `split_reading_parts` splits on `\n\n` and chunks paragraphs exceeding `max(100, int(max_part_chars))`; `split_voice_script` (default `4000`) and `split_text_chunks` (default `4096`) split via `_BOUNDARY_DELIMITERS` without dropping content. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:194-229] [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:5-57]
- `render_prompt` loads cached Markdown templates from `_TEMPLATES_PACKAGE` (`templates/<key>.md`), validates YAML-like frontmatter (`task_type`, `version`, optional `schema` in `_SCHEMA_MAP`), enforces all format placeholders exist in `variables`, and deep-copies the JSON output schema. [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:31-31] [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:81-171]
- `compute_backoff_seconds` returns `int(min(max_seconds, base_seconds * (2**exponent)))` where `exponent = max(0, attempts - 1)` (defaults `base_seconds=5`, `max_seconds=300`). [services/conversation-brain/src/conversation_brain/domain/state_machine.py:86-94]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `CompactionNode` | class | `() -> None` | Registers `name="compaction"`, `label="Context Compaction (60%)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/compaction.py:8-15] |
| `ConvV2Node` | class | `() -> None` | Registers `name="conv_v2"`, `label="Conv v2 Flow (with Legacy Fallback)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/conv_v2.py:8-15] |
| `GoalGuidedNode` | class | `() -> None` | Registers `name="goal_guided"`, `label="Goal-Guided Responder (opt-in)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/goal_guided.py:8-15] |
| `LanguageNode` | class | `() -> None` | Registers `name="language"`, `label="Language Lock & Auto-Switch"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/language.py:8-15] |
| `PrecautionaryNode` | class | `() -> None` | Registers `name="precautionary"`, `label="Precautionary Confirmation"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/precautionary.py:8-15] |
| `PriorityGatesNode` | class | `() -> None` | Registers `name="priority_gates"`, `label="Priority Gates (Safety, Opt-Out, Consent)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/priority_gates.py:8-15] |
| `ProbingNode` | class | `() -> None` | Registers `name="probing"`, `label="Pre-Reading Probing (Free / Paid)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/probing.py:8-15] |
| `ReadingNode` | class | `() -> None` | Registers `name="reading"`, `label="Follow-Up, Entitlement & Reading"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/reading.py:8-15] |
| `RepeatReadingNode` | class | `() -> None` | Registers `name="repeat_reading"`, `label="Repeat Last Reading (Cached)"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/repeat_reading.py:8-15] |
| `SideTalkNode` | class | `() -> None` | Registers `name="side_talk"`, `label="Side-Talk & Mind Pass"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/side_talk.py:8-15] |
| `UtrSideFlowNode` | class | `() -> None` | Registers `name="utr_side_flow"`, `label="Manual UPI UTR Side-Flow"`. | [services/conversation-brain/src/conversation_brain/domain/flows/nodes/utr_side_flow.py:8-15] |
| `StageTransitionGuard` | class | `(*, strict: bool=False, alert_sink: _AlertSinkLike \| None=None)` | Validates `FlowStage` transitions via `is_allowed` and `transition`. | [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:90-156] |
| `ALLOWED_STAGE_TRANSITIONS` | const | `dict[FlowStage, frozenset[FlowStage]]` | Allowed outgoing edges per `FlowStage`. | [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:24-68] |
| `LanguageTurnDecision` | dataclass | frozen | Holds updated language, lock flag, streak, offer target, and buttons. | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:171-180] |
| `detect_language` | function | `(text: str) -> str` | Returns `hindi`, `english`, or `hinglish`. | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:183-204] |
| `detect_explicit_language_request` | function | `(text: str) -> str \| None` | Matches `_EXPLICIT_SWITCH_PATTERNS` for explicit switch requests. | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:207-212] |
| `evaluate_language_turn` | function | `(*, text, current_language="hinglish", ...)` | Applies button tap, explicit lock, and non-Hinglish streak logic. | [services/conversation-brain/src/conversation_brain/domain/language_rules.py:215-297] |
| `PaywallDecision` | dataclass | frozen | Holds `allow_pitch`, `reason`, and updated IST pitch counters. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:77-85] |
| `is_simple_ack` | function | `(text: str) -> bool` | Returns `True` for empty text or normalized match in `_SIMPLE_ACKS`. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:99-104] |
| `is_explicit_payment_request` | function | `(text: str) -> bool` | Returns `True` if `_EXPLICIT_PAYMENT_PATTERNS` matches. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:107-111] |
| `evaluate_paywall_pitch` | function | `(*, text, now, paywall_pitches_today, ...)` | Evaluates IST daily cap, 6h gap, and 3 non-ack turn cadence. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:114-189] |
| `extract_utr` | function | `(text: str) -> str \| None` | Extracts 12-22 char alphanumeric UTR reference or `None`. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:192-204] |
| `is_cancel_utr` | function | `(text: str) -> bool` | Returns `True` if normalized text is in `_UTR_CANCEL_TERMS`. | [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:207-210] |
| `GuardrailResult` | dataclass | frozen | Holds `passed: bool` and `flags: tuple[str, ...]`. | [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:37-40] |
| `evaluate_draft` | function | `(draft_text, *, recent_bot_replies=(), ...)` | Runs persona and safety checks on draft replies. | [services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py:47-124] |
| `GateDecision` | dataclass | frozen | Outcome of running deterministic priority gates on one turn. | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:128-151] |
| `resolve_effective_flow` | function | `(*, user_flow_override, tester_group, ...)` | Resolves active flow name by override precedence. | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:154-166] |
| `evaluate_priority_gates` | function | `(*, user, state, text, now, ...)` | Runs non-crisis priority gates in deterministic order. | [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:307-428] |
| `ProbingDecision` | dataclass | frozen | Holds `should_stop`, `updated_state`, `question_to_ask`, `topic`, `worry`. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:108-116] |
| `detect_topic` | function | `(text: str) -> str` | Keyword-classifies reading topic, defaulting to `general`. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:119-125] |
| `is_hurried_or_detailed` | function | `(text: str) -> bool` | Detects urgent markers, `>= 15` words, or `>= 100` chars. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:128-135] |
| `evaluate_probing_turn` | function | `(probing_state, *, text, max_free_probes=2)` | Advances durable probing state and returns next question or stop. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:138-216] |
| `is_repeat_last_reading_request` | function | `(text: str) -> bool` | Checks text against `_REPEAT_MARKERS`. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:219-222] |
| `build_interactive_buttons` | function | `(body_text, buttons) -> dict[str, Any]` | Wraps buttons via `wrap_interactive_buttons`. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:225-230] |
| `precautionary_buttons` | function | `(body_text: str) -> dict[str, Any]` | Returns Confirm/Cancel interactive button payload. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:233-235] |
| `parse_precautionary_choice` | function | `(text, interactive_reply) -> str \| None` | Returns `confirm`, `cancel`, or `None`. | [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:238-260] |
| `PromptKey` | StrEnum | 12 members | Canonical identifiers for versioned prompt templates. | [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:35-49] |
| `PromptSpec` | dataclass | frozen | Rendered prompt with `log_fields()` excluding instructions/PII. | [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:52-69] |
| `render_prompt` | function | `(key: PromptKey, **variables: str) -> PromptSpec` | Loads, validates, renders, and attaches deep-copied schema. | [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:133-171] |
| `ReadingOverrides` | dataclass | frozen | Child-safe, grief, and body/weight flags plus clauses. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:41-49] |
| `detect_reading_overrides` | function | `(*, is_under_12, question, topic)` | Computes `ReadingOverrides` and `include_marriage_windows`. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:52-89] |
| `build_followup_classifier_prompt` | function | `(*, question, chart_context)` | Renders `PromptKey.FOLLOWUP_CLASSIFIER` and message inputs. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:92-106] |
| `build_followup_chat_prompt` | function | `(*, question, chart_context, language)` | Renders `PromptKey.FOLLOWUP_CHAT` and message inputs. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:109-127] |
| `build_reading_prompt` | function | `(*, action_type, question, topic, ...)` | Renders `FREE_READING` (`initial_overview`) or `PAID_READING`. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:130-180] |
| `build_saar_prompt` | function | `(*, reading_text, language)` | Renders `PromptKey.READING_SAAR` takeaway summary prompt. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:183-191] |
| `split_reading_parts` | function | `(text: str, *, max_part_chars: int=4000)` | Splits reading text by paragraphs and word boundaries. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:194-215] |
| `build_fetched_chart_context` | function | `(*, kundli_id, topic, chart_data, reading_summary)` | Builds chart context dict resetting `free_followups_used` to `0`. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:232-249] |
| `build_last_reading_cache` | function | `(*, parts: list[str], saar: str \| None=None)` | Builds cache dict with `parts` and `saar`. | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:252-261] |
| `split_voice_script` | function | `(text: str, *, max_chars: int=4000)` | Splits voice script into segments `<= max_chars`. | [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:50-52] |
| `split_text_chunks` | function | `(text: str, *, max_chars: int=4096)` | Splits text into ordered chunks `<= max_chars`. | [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:55-57] |
| `compute_backoff_seconds` | function | `(attempts, *, base_seconds=5, max_seconds=300)` | Computes capped exponential retry backoff in seconds. | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:86-94] |
| `ScriptureEnrichment` | dataclass | frozen | Holds `remedies`, `scripture_notes`, and optional `raw_json`. | [services/conversation-brain/src/conversation_brain/ports/providers.py:9-15] |
| `ScriptureKnowledgePort` | Protocol | `async enrich_remedies(...)` | Port for scripture and remedy enrichment. | [services/conversation-brain/src/conversation_brain/ports/providers.py:18-30] |
| `MediaClient` | Protocol | `check_media_info`, `batch_delete` | Internal media service HTTP client protocol. | [services/conversation-brain/src/conversation_brain/ports/clients.py:131-145] |
| `AstrologyClient` | Protocol | 5 async methods | Internal astrology client (`resolve_location`, chart, image, transits). | [services/conversation-brain/src/conversation_brain/ports/clients.py:148-199] |
| `MessagingGatewayClient` | Protocol | `send_message`, `show_typing`, `check_reachability` | Internal messaging gateway client protocol. | [services/conversation-brain/src/conversation_brain/ports/clients.py:202-230] |
| `OrdersClient` | Protocol | 10 async methods | Entitlement, balance, credit spend, holds, catalog, payment, manual claim. | [services/conversation-brain/src/conversation_brain/ports/clients.py:233-324] |
| `LlmClient` | Protocol | `async generate(...)` | Internal LLM generation client protocol. | [services/conversation-brain/src/conversation_brain/ports/clients.py:327-338] |
| `VoiceSpeechClient` | Protocol | `async generate_tts(...)` | Internal voice-speech TTS client protocol. | [services/conversation-brain/src/conversation_brain/ports/clients.py:341-351] |
| `BrainUnitOfWork` | Protocol | 14 repo properties + async context manager | Coordinates transactional access across repositories. | [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303] |
| `TurnWorkRepos` | Protocol | 4 repo properties | Narrow repository surface without open lock. | [services/conversation-brain/src/conversation_brain/ports/repositories.py:233-246] |

## 4. Data and state
- State machine module defines 11 `StrEnum` types: `ConsentStatus`, `ProfileConfirmStatus`, `FlowStage`, `TurnStatus`, `TurnDisposition`, `CrisisCategory`, `CrisisJobStatus`, `DelayedJobStatus`, `OutboxAction`, `OutboxStatus`, and `OutboundNotificationStatus`. [services/conversation-brain/src/conversation_brain/domain/state_machine.py:8-83]
- Prompt schemas module defines 6 JSON Schema dicts (`CONV_V2_OUTPUT_SCHEMA`, `LIVE_AGENT_OUTPUT_SCHEMA`, `QUALITY_JUDGE_OUTPUT_SCHEMA`, `FOLLOWUP_CLASSIFIER_SCHEMA`, `SCRIPTURE_ENRICHMENT_SCHEMA`, `GOAL_GUIDED_OUTPUT_SCHEMA`) and short aliases (`CONV_V2`, `LIVE_AGENT`, `QUALITY_JUDGE`, `FOLLOWUP_CLASSIFIER`, `SCRIPTURE`, `GOAL_GUIDED`). [services/conversation-brain/src/conversation_brain/domain/prompts/schemas.py:7-104]
- Prompts package init re-exports `PromptKey`, `PromptSpec`, `render_prompt`, and all schemas except GOAL_GUIDED / GOAL_GUIDED_OUTPUT_SCHEMA. [services/conversation-brain/src/conversation_brain/domain/prompts/__init__.py:3-35]
- Client ports module declares 15 frozen response dataclasses (`SendMessageResult`, `ReachabilityResult`, `HoldSettlementResult`, `HoldHeartbeatResult`, `TransitsResult`, `BatchDeleteResult`, `MediaInfoResult`, `LocationCandidate`, `LocationResolveResult`, `KundliResult`, `ChartImageResult`, `EntitlementCheckResult`, `BalanceHistoryResult`, `SpendCreditsResult`, `ReserveHoldResult`). [services/conversation-brain/src/conversation_brain/ports/clients.py:10-128]
- Repository ports module declares 15 repository `Protocol` interfaces (`UserAccountRepository` through `TurnChatMessageRepository`) plus `TurnWorkRepos` and `BrainUnitOfWork`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-47] [services/conversation-brain/src/conversation_brain/ports/repositories.py:221-251]

## 5. Key flows
### Stage transition validation
1. Caller invokes `StageTransitionGuard.transition(state, target, ...)`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:111-120]
2. If `source == target`, returns `target` without mutation. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:121-122]
3. If `is_allowed(source, target)` is `True`, sets `state.stage = target` and returns `target`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:124-126]
4. If `self._strict` is `True`, raises `InvalidStageTransitionError`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:128-134]
5. Otherwise logs `stage_transition_invalid`, calls `_emit_alert` (supporting sync or async `emit` via `asyncio.run` or `loop.create_task`), sets `state.stage = target`, and returns `target`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:136-156] [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:184-196]

### Priority gate evaluation
1. Immediately returns `abuse_paused_drop` if `user.abuse_paused` is `True`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:318-320]
2. Matches `_POLITE_HUMAN_RE`; emits alert only if `ANGRY_ALERT_COOLDOWN_HOURS` (`6`) elapsed since `last_angry_alert_at`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:14-14] [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:325-339]
3. Matches `_OPT_OUT_RE` to set `new_is_opted_out=True`; otherwise clears opt-out if `user.is_opted_out` was `True`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:341-351]
4. Checks `_match_reply_mode`, `_evaluate_abuse_gate`, `_SEXUAL_ADVANCE_RE`, `_evaluate_hard_refusals`, `_evaluate_consent_gate` (when `consent_status != ConsentStatus.ACCEPTED`), and `user.is_underage_blocked` in order before returning `pass`. [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:354-428]

## 6. Dependencies
- Internal: `conversation_brain.domain.flows.engine.HandlerFlowNode` (all 11 flow nodes). [services/conversation-brain/src/conversation_brain/domain/flows/nodes/compaction.py:5-5]
- Internal: `shared.alerts.AlertPayload`, `shared.logging.get_logger`, `conversation_brain.domain.errors.InvalidStageTransitionError`, `conversation_brain.domain.state_machine.FlowStage`. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:10-14]
- Internal: `conversation_brain.domain.copy` (`MessageKey`, `render_reply`, `language_switch_buttons`, `precautionary_button_items`, `wrap_interactive_buttons`). [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:10-10] [services/conversation-brain/src/conversation_brain/domain/language_rules.py:8-8] [services/conversation-brain/src/conversation_brain/domain/probing_rules.py:8-13]
- Internal: `conversation_brain.domain.entities` (`ConversationState`, `UserAccount`, and 12 entities in repository ports). [services/conversation-brain/src/conversation_brain/domain/priority_gates.py:11-11] [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]
- Internal: `conversation_brain.domain.prompts` and `conversation_brain.ports.providers.ScriptureEnrichment`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:9-10]
- External: Python standard library only (`asyncio`, `copy`, `dataclasses`, `datetime`, `enum`, `functools`, `importlib.resources`, `inspect`, `json`, `re`, `string`, `typing`). [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:5-8] [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:5-11] [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:5-7] [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:5-7] [services/conversation-brain/src/conversation_brain/domain/state_machine.py:5-5]

## 7. Configuration
NOT_IN_CODE: no environment variables or settings objects are read directly in these modules; thresholds are passed as function arguments with defaults (e.g., `strict=False`, `auto_switch_streak=2`, `paywall_daily_cap=3`, `paywall_min_gap_hours=6`, `abuse_handover_strikes=2`, `abuse_window_hours=24`, `max_free_probes=2`, `max_words=70`, `max_questions=1`, `max_chars=4000`/`4096`). searched: `grep "os\.getenv|os\.environ|settings|Settings|BaseSettings" --path services/conversation-brain/src/conversation_brain/{domain/flows/transitions.py,domain/priority_gates.py,domain/prompts/,ports/}`

## 8. Errors and edge cases handled
- `StageTransitionGuard.transition` raises `InvalidStageTransitionError` in strict mode; `_await_alert` and `_emit_alert` catch broad `Exception` and log warnings so alert failures never block transitions. [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:83-87] [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:128-134] [services/conversation-brain/src/conversation_brain/domain/flows/transitions.py:195-196]
- `_parse_frontmatter` and `_load_template` raise `ValueError` for missing/unclosed frontmatter, malformed lines, missing `task_type`/`version`, empty body, or unknown `schema`. [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:81-122]
- `render_prompt` raises `KeyError` for unknown `PromptKey` or any missing template placeholder variable. [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:135-151]
- `_split_by_limit` raises `ValueError("max_chars must be positive")` when `max_chars <= 0`, returns `[]` for empty input, and performs hard mid-word cuts when no delimiter matches without dropping text. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:18-47]
- `evaluate_paywall_pitch` normalizes timezone-naive datetimes to `UTC` before IST date conversion and gap subtraction. [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:88-91] [services/conversation-brain/src/conversation_brain/domain/paywall_rules.py:158-165]

## 9. Tests
- `services/conversation-brain/tests/unit/test_flow_graph_and_transitions_unit.py`: `test_c2_3a_04_allowed_stage_transitions_and_self_transitions`, `test_c2_3a_05_disallowed_transition_strict_raises_and_preserves_stage`, `test_c2_3a_06_disallowed_transition_non_strict_logs_alerts_and_applies`. [services/conversation-brain/tests/unit/test_flow_graph_and_transitions_unit.py:206-275]
- `services/conversation-brain/tests/unit/test_paywall_and_utr_unit.py`: `test_3_2c_06_paywall_daily_cap_6h_gap_and_ist_reset`, `test_3_2c_07_paywall_simple_ack_cadence_and_explicit_bypass`. [services/conversation-brain/tests/unit/test_paywall_and_utr_unit.py:214-277]
- `services/conversation-brain/tests/unit/test_prompt_registry_unit.py`: `test_c2_1_1_prompt_key_resolves_to_valid_prompt_spec`, `test_c2_1_2_templates_and_schemas_are_centralized_and_valid`, `test_c2_1_3_render_prompt_fails_fast_on_invalid_key_or_missing_var`. [services/conversation-brain/tests/unit/test_prompt_registry_unit.py:153-220]
- `services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py`: `test_3_3_12_persona_guardrails_evaluate_draft`. [services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py:486-486]
- `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py`: `test_c2_3b_fix1_6_evaluate_draft_blocks_unlisted_price_and_number`. [services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py:392-392]
- `services/conversation-brain/tests/unit/test_script_splitter_and_tts_fallback_unit.py` imports `split_voice_script`. [services/conversation-brain/tests/unit/test_script_splitter_and_tts_fallback_unit.py:38-38]

## 10. Unknowns and gaps
- UNKNOWN: Runtime values of template contents under `conversation_brain.domain.prompts/templates/*.md` are outside this shard's `covers` list and were not analysed.
- UNKNOWN: Concrete implementations of `MediaClient`, `AstrologyClient`, `MessagingGatewayClient`, `OrdersClient`, `LlmClient`, `VoiceSpeechClient`, `ScriptureKnowledgePort`, and `BrainUnitOfWork` live in adapter shards outside `covers`.
- NOT_IN_CODE: `GOAL_GUIDED` and `GOAL_GUIDED_OUTPUT_SCHEMA` are defined in the schemas module and mapped in the registry module, but omitted from the prompts package `__all__`. searched: `grep "GOAL_GUIDED" --path services/conversation-brain/src/conversation_brain/domain/prompts/__init__.py` [services/conversation-brain/src/conversation_brain/domain/prompts/schemas.py:60-104] [services/conversation-brain/src/conversation_brain/domain/prompts/registry.py:22-29] [services/conversation-brain/src/conversation_brain/domain/prompts/__init__.py:21-35]
- UNKNOWN: Handler functions wired to the 11 `HandlerFlowNode` subclasses live outside this shard.
