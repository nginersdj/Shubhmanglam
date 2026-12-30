---
doc: modules/conversation-brain-domain-2
title: Conversation Brain — Domain Rules, State Machine & Ports
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/domain/reading_rules.py
  - services/conversation-brain/src/conversation_brain/domain/script_splitter.py
  - services/conversation-brain/src/conversation_brain/domain/state_machine.py
  - services/conversation-brain/src/conversation_brain/ports/__init__.py
  - services/conversation-brain/src/conversation_brain/ports/clients.py
  - services/conversation-brain/src/conversation_brain/ports/providers.py
  - services/conversation-brain/src/conversation_brain/ports/repositories.py
verified: true
---

# Conversation Brain — Domain Rules, State Machine & Ports

## 1. Purpose
This shard defines pure domain rules for astrology reading prompts, safety/tone overrides, caching, and part splitting [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:1-1]; self-contained voice script and text chunk splitting [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:1-1]; explicit status enums and retry backoff calculation for state machines [services/conversation-brain/src/conversation_brain/domain/state_machine.py:1-1] [services/conversation-brain/src/conversation_brain/domain/state_machine.py:86-94]; and Python Protocol port definitions (plus frozen result dataclasses) for internal HTTP clients, pluggable providers, and persistence repositories [services/conversation-brain/src/conversation_brain/ports/__init__.py:1-1].

## 2. Responsibilities and behaviour
- `detect_reading_overrides` lowercases `question` and `topic` together and checks substring matches against `_GRIEF_KEYWORDS` and `_BODY_WEIGHT_KEYWORDS`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:59-61]
- When `is_under_12` is true, `detect_reading_overrides` appends a `CHILD-SAFE OVERRIDE` clause [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:64-69] and sets `include_marriage_windows` to `not is_under_12` [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:83-88].
- When `is_grief` is true, `detect_reading_overrides` appends a `GRIEF / BEREAVEMENT OVERRIDE` instruction clause. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:70-75]
- When `is_body_weight` is true, `detect_reading_overrides` appends a `BODY / WEIGHT SENSITIVE OVERRIDE` instruction clause. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:76-81]
- `build_followup_classifier_prompt` calls `render_prompt(PromptKey.FOLLOWUP_CLASSIFIER)` and returns `(spec, inputs)` using `chart_context.get('topic', 'general')` and `chart_context.get('reading_summary', '')`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:92-106]
- `build_followup_chat_prompt` calls `render_prompt(PromptKey.FOLLOWUP_CHAT, language=language)` and returns `(spec, inputs)` using `chart_facts_summary`, `reading_summary`, and `question`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:109-127]
- `build_reading_prompt` selects `PromptKey.FREE_READING` when `action_type == "initial_overview"`, and `PromptKey.PAID_READING` otherwise. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:144-148]
- `build_reading_prompt` joins `overrides.instruction_clauses` into `override_clauses` for `render_prompt`, serializes `chart_data` and `transits_data` with `json.dumps(..., sort_keys=True)`, conditionally adds `scripture` (`remedies` and `scripture_notes`) and `summaries`, and prepends `history_messages` if provided. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:149-180]
- `build_saar_prompt` calls `render_prompt(PromptKey.READING_SAAR, language=language)` for a bulleted `SAAR` summary with `reading_text` as the single user input. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:183-191]
- `split_reading_parts` strips whitespace, returns `[""]` for empty text, clamps `limit = max(100, int(max_part_chars))`, splits on `"\n\n"`, and chunks oversized paragraphs via `_chunk_long_text`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:194-215]
- `_chunk_long_text` splits on the last space within `limit`, or performs a hard cut at `limit` when no space is found. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:218-229]
- `build_fetched_chart_context` truncates serialized `chart_data` (or falls back to `kundli_id`) and `reading_summary` to 600 characters and resets `free_followups_used` to `0`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:232-249]
- `build_last_reading_cache` returns a dict with a copied `parts` list and `saar`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:252-261]
- `compute_backoff_seconds` computes capped exponential retry backoff as `int(min(max_seconds, base_seconds * (2**exponent)))` where `exponent = max(0, attempts - 1)`. [services/conversation-brain/src/conversation_brain/domain/state_machine.py:86-94]
- `_split_by_limit` raises `ValueError("max_chars must be positive")` when `max_chars <= 0`, returns `[]` for empty `text`, and returns `[text]` when `len(text) <= max_chars`. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:18-24]
- `_find_split_index` scans `segment[:max_chars]` in priority order `("\n\n", "\n", "। ", ". ", "! ", "? ", " ")` via `rfind`, returning `idx + len(delim)` if `idx > 0`, otherwise `max_chars`. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:5-15]
- On natural breaks or trailing-space cuts, `_split_by_limit` calls `rstrip()` on the chunk and `lstrip()` on the tail; on hard mid-word cuts it preserves exact slices. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:38-46]
- `services/conversation-brain/src/conversation_brain/ports/__init__.py` contains only a package docstring with no re-exports. [services/conversation-brain/src/conversation_brain/ports/__init__.py:1-1]

## 3. Public interface

### Domain rules (`reading_rules.py`, `script_splitter.py`)
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `ReadingOverrides` | dataclass | `(is_child_under_12, is_grief, is_body_weight, include_marriage_windows, instruction_clauses)` | Frozen override flags and prompt instruction clauses | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:41-49] |
| `detect_reading_overrides` | function | `(*, is_under_12: bool, question: str, topic: str) -> ReadingOverrides` | Detects child-safe, grief, and body/weight overrides from input text and age flag | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:52-89] |
| `build_followup_classifier_prompt` | function | `(*, question: str, chart_context: dict[str, Any]) -> tuple[PromptSpec, list[dict[str, str]]]` | Builds `PromptSpec` and user message for follow-up classification | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:92-106] |
| `build_followup_chat_prompt` | function | `(*, question: str, chart_context: dict[str, Any], language: str) -> tuple[PromptSpec, list[dict[str, str]]]` | Builds `PromptSpec` and input for free in-context follow-up chat | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:109-127] |
| `build_reading_prompt` | function | `(*, action_type, question, topic, language, chart_data, transits_data, scripture, overrides, history_messages=None, summaries=None) -> tuple[PromptSpec, list[dict[str, str]]]` | Builds `PromptSpec` and messages for free or paid reading generation | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:130-180] |
| `build_saar_prompt` | function | `(*, reading_text: str, language: str) -> tuple[PromptSpec, list[dict[str, str]]]` | Builds `PromptSpec` and input for bulleted SAAR summary | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:183-191] |
| `split_reading_parts` | function | `(text: str, *, max_part_chars: int = 4000) -> list[str]` | Splits reading by blank lines, clamping limit >= 100 and space-chunking long paragraphs | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:194-215] |
| `build_fetched_chart_context` | function | `(*, kundli_id, topic, chart_data, reading_summary) -> dict[str, Any]` | Builds chart context dict resetting `free_followups_used` to `0` | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:232-249] |
| `build_last_reading_cache` | function | `(*, parts: list[str], saar: str \| None = None) -> dict[str, Any]` | Builds cache dict with copied `parts` and optional `saar` | [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:252-261] |
| `split_voice_script` | function | `(text: str, *, max_chars: int = 4000) -> list[str]` | Splits voice reading script into segments `<= max_chars` via `_split_by_limit` | [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:50-52] |
| `split_text_chunks` | function | `(text: str, *, max_chars: int = 4096) -> list[str]` | Splits text message into chunks `<= max_chars` via `_split_by_limit` | [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:55-57] |

Internal helpers skipped from public table: `_GRIEF_KEYWORDS`, `_BODY_WEIGHT_KEYWORDS`, `_chunk_long_text`, `_BOUNDARY_DELIMITERS`, `_find_split_index`, `_split_by_limit`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:12-38] [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:218-218] [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:5-47]

### State machine enums (`state_machine.py`)
| Symbol | Kind | Values | Source |
|---|---|---|---|
| `ConsentStatus` | `StrEnum` | `PENDING="pending"`, `ACCEPTED="accepted"`, `DECLINED="declined"` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:8-11] |
| `ProfileConfirmStatus` | `StrEnum` | `COLLECTING="collecting"`, `PENDING_CONFIRM="pending_confirm"`, `CONFIRMED="confirmed"` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:14-17] |
| `FlowStage` | `StrEnum` | `ONBOARDING`, `BIRTH_COLLECTION`, `CITY_DISAMBIGUATION`, `PROBING`, `GENERATING_READING`, `POST_OVERVIEW`, `AWAITING_PRECAUTIONARY_CONFIRM`, `PAID_PROBING` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:20-28] |
| `TurnStatus` | `StrEnum` | `QUEUED`, `PROCESSING`, `COMPLETED`, `FAILED`, `CRISIS_BYPASSED` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:31-36] |
| `TurnDisposition` | `StrEnum` | `PROCESSED`, `QUEUED`, `CRISIS_BYPASSED`, `DEDUPLICATED` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:39-43] |
| `CrisisCategory` | `StrEnum` | `NONE`, `SELF_HARM`, `DOMESTIC_VIOLENCE` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:46-49] |
| `CrisisJobStatus` | `StrEnum` | `PENDING`, `PROCESSING`, `SENT`, `SKIPPED_UNREACHABLE`, `FAILED` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:52-57] |
| `DelayedJobStatus` | `StrEnum` | `PENDING`, `PROCESSING`, `COMPLETED`, `CANCELLED`, `SKIPPED_UNREACHABLE` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:60-65] |
| `OutboxAction` | `StrEnum` | `COMMIT="commit"`, `RELEASE="release"` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:68-70] |
| `OutboxStatus` | `StrEnum` | `PENDING="pending"`, `DELIVERED="delivered"`, `DEAD_LETTER="dead_letter"` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:73-76] |
| `OutboundNotificationStatus` | `StrEnum` | `PENDING="pending"`, `DELIVERED="delivered"`, `SKIPPED_UNREACHABLE="skipped_unreachable"`, `DEAD_LETTER="dead_letter"` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:79-83] |
| `compute_backoff_seconds` | function | `(attempts: int, *, base_seconds: int = 5, max_seconds: int = 300) -> int` | [services/conversation-brain/src/conversation_brain/domain/state_machine.py:86-94] |

### Client protocols (`ports/clients.py`)
| Protocol | Methods | Source |
|---|---|---|
| `MediaClient` | `check_media_info`, `batch_delete` | [services/conversation-brain/src/conversation_brain/ports/clients.py:131-145] |
| `AstrologyClient` | `resolve_location`, `get_or_create_chart`, `generate_or_get_chart_image`, `get_chart`, `get_transits` | [services/conversation-brain/src/conversation_brain/ports/clients.py:148-199] |
| `MessagingGatewayClient` | `send_message`, `show_typing`, `check_reachability` | [services/conversation-brain/src/conversation_brain/ports/clients.py:202-230] |
| `OrdersClient` | `check_entitlement`, `get_balance_history`, `spend_credits`, `reserve_hold`, `release_hold`, `commit_hold`, `heartbeat_hold`, `get_catalog_offers`, `start_payment`, `submit_manual_claim` | [services/conversation-brain/src/conversation_brain/ports/clients.py:233-324] |
| `LlmClient` | `generate` | [services/conversation-brain/src/conversation_brain/ports/clients.py:327-338] |
| `VoiceSpeechClient` | `generate_tts` | [services/conversation-brain/src/conversation_brain/ports/clients.py:341-351] |

### Provider protocol (`ports/providers.py`)
| Symbol | Kind | Methods / Fields | Source |
|---|---|---|---|
| `ScriptureEnrichment` | dataclass | `remedies: tuple[str, ...] = ()`, `scripture_notes: tuple[str, ...] = ()`, `raw_json: dict[str, Any] \| None = None` | [services/conversation-brain/src/conversation_brain/ports/providers.py:9-15] |
| `ScriptureKnowledgePort` | `Protocol` | `enrich_remedies(*, topic, chart_summary, language, constraints=None, trace_id=None, turn_id=None) -> ScriptureEnrichment \| None` | [services/conversation-brain/src/conversation_brain/ports/providers.py:18-30] |

### Repository & UnitOfWork protocols (`ports/repositories.py`)
| Protocol | Methods / Properties | Source |
|---|---|---|
| `UserAccountRepository` | `get_by_id`, `get_by_channel_user`, `create`, `save`, `delete` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-37] |
| `ConversationStateRepository` | `get`, `get_for_update`, `create`, `save` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:40-47] |
| `UserMemoryRepository` | `get`, `create`, `save` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:50-55] |
| `BirthProfileRepository` | `get_by_id`, `list_for_user`, `get_self_profile`, `create`, `save` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:58-67] |
| `CompactedSummaryRepository` | `create`, `list_for_user` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:70-73] |
| `TurnQueueRepository` | `get`, `insert_if_absent`, `claim_next_due`, `save`, `renew_lease`, `release_lease`, `count_by_status` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:76-99] |
| `ChatMessageRepository` | `create`, `get_by_gateway_message_id`, `save`, `list_for_user`, `list_uncompacted_for_user`, `mark_compacted`, `list_private_audio_media_ids` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:102-118] |
| `CrisisCheckInJobRepository` | `create`, `claim_due_jobs`, `save`, `list_for_user`, `count_by_status` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:121-136] |
| `DelayedFlowJobRepository` | `create`, `claim_due_jobs`, `save`, `cancel_pending_for_user`, `list_for_user` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:139-154] |
| `HoldSettlementOutboxRepository` | `enqueue`, `claim_due_items`, `save`, `list_all` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:157-176] |
| `NotifiedReleasedHoldRepository` | `record`, `exists` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:179-182] |
| `ProcessedEventRepository` | `exists`, `record` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:185-188] |
| `OutboundNotificationRepository` | `enqueue`, `claim_due`, `save`, `list_all` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:191-210] |
| `ShadowTrialLogRepository` | `create`, `list_for_user`, `count_by_mode` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:213-218] |
| `TurnChatMessageRepository` | `create`, `list_for_user`, `list_uncompacted_for_user`, `mark_compacted` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:221-230] |
| `TurnWorkRepos` | Properties `profiles`, `memories`, `compacted_summaries`, `chat_messages` (narrow turn-orchestration surface without open lock) | [services/conversation-brain/src/conversation_brain/ports/repositories.py:233-246] |
| `BrainUnitOfWork` | Properties for all 14 repositories above (`outbound_notifications` included), plus `__aenter__`, `__aexit__`, `commit`, `rollback` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303] |

## 4. Data and state
### Client result dataclasses (`ports/clients.py`)
All dataclasses below are decorated with `@dataclass(frozen=True)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:10-128]
- `SendMessageResult(status, message_id=None, failure_reason=None, error_code=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:10-15]
- `ReachabilityResult(reachable, reason, window_expires_at=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:18-22]
- `HoldSettlementResult(status, hold_id, credits_affected=0)` and `HoldHeartbeatResult(status, hold_id, expires_at=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:25-36]
- `TransitsResult(kundli_id, status="Success", raw_data=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:39-43]
- `BatchDeleteResult(deleted_count, results=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:46-49]
- `MediaInfoResult(media_id, status, file_type=None, size_bytes=None)` where inline comment lists `"active" | "not_found" | "expired"`. [services/conversation-brain/src/conversation_brain/ports/clients.py:52-57]
- `LocationCandidate(city, district, state, latitude, longitude, timezone="Asia/Kolkata")` and `LocationResolveResult(match_type, resolved=None, candidates=())`. [services/conversation-brain/src/conversation_brain/ports/clients.py:60-74]
- `KundliResult(kundli_id, cache_hit=False, approximate_time=False, boundary_caution=False, chart_image_media_id=None, raw_data=None)` and `ChartImageResult(kundli_id, media_id, reused=False)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:77-91]
- `EntitlementCheckResult(eligible, credits_required, available_credits, held_credits, shortfall_credits, resolved_action_type, is_free_allowance=False, welcome_just_granted=False, profile_already_unlocked=False)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:94-104]
- `BalanceHistoryResult(available_credits, held_credits, welcome_granted)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:107-111]
- `SpendCreditsResult(status, credits_spent, available_credits=0, service_order_id=None, ledger_entry_id=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:114-120]
- `ReserveHoldResult(status, hold_id, credits_held=0, expires_at=None)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:123-128]

## 5. Key flows
### Reading prompt assembly and part splitting
1. Caller invokes `detect_reading_overrides` with age flag, question, and topic to produce a `ReadingOverrides` instance. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:52-89]
2. Caller passes `overrides`, `chart_data`, `transits_data`, and optional `scripture`, `history_messages`, `summaries` to `build_reading_prompt`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:130-180]
3. Output text is split via `split_reading_parts` (paragraph-aware, default `max_part_chars=4000`, minimum `100`) or `split_voice_script` / `split_text_chunks`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:194-215] [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:50-57]
4. For follow-up caching and 0-credit repeats, callers build dicts with `build_fetched_chart_context` and `build_last_reading_cache`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:232-261]

## 6. Dependencies
- Internal: reading_rules.py imports `PromptKey`, `PromptSpec`, `render_prompt` from `conversation_brain.domain.prompts` and `ScriptureEnrichment` from `conversation_brain.ports.providers`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:9-10]
- Internal: repositories.py imports 12 entity types from `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]
- External: standard library only (`dataclasses`, `datetime`, `enum`, `json`, `typing`). [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:5-7] [services/conversation-brain/src/conversation_brain/domain/state_machine.py:5-5] [services/conversation-brain/src/conversation_brain/ports/clients.py:5-7]

## 7. Configuration
NOT_IN_CODE: no environment variables or settings objects are read in this shard. searched: grep "os\.environ|getenv|settings|config" --path each file/dir in covers.

## 8. Errors and edge cases handled
- `_split_by_limit` raises `ValueError("max_chars must be positive")` if `max_chars <= 0`. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:19-20]
- `_split_by_limit` falls back to slicing `remaining[:max_chars]` when `chunk.strip()` is empty. [services/conversation-brain/src/conversation_brain/domain/script_splitter.py:35-46]
- `split_reading_parts` returns `[""]` when stripped input is empty and clamps `max_part_chars` to at least `100`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:200-204]
- `_chunk_long_text` falls back to a hard cut at `limit` when no space appears before `limit + 1`. [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:222-224]

## 9. Tests
- `test_3_2c_02_script_splitter_and_text_chunks_boundaries` exercises `split_voice_script` and `split_text_chunks` boundaries (short, exact limit, combined, unbroken text). [services/conversation-brain/tests/unit/test_script_splitter_and_tts_fallback_unit.py:282-310]
- `state_machine` enums are imported across unit, integration, and contract suites under services/conversation-brain/tests/ (for example test_crisis_gate_unit.py, test_receive_turn_and_queue_unit.py, and test_3_3_multi_flow_contract.py). [services/conversation-brain/tests/unit/test_crisis_gate_unit.py:7-7]

## 10. Unknowns and gaps
- UNKNOWN: concrete transition guards for `state_machine.py` enums are not defined in this shard; enums only declare string values. [services/conversation-brain/src/conversation_brain/domain/state_machine.py:8-83]
- UNKNOWN: `OrdersClient.get_catalog_offers`, `start_payment`, `submit_manual_claim`, `LlmClient.generate`, and `VoiceSpeechClient.generate_tts` return untyped `dict[str, Any]` / `list[dict[str, Any]]`; exact payload keys are defined in adapter/client implementations outside this shard. [services/conversation-brain/src/conversation_brain/ports/clients.py:301-351]
- NOT_IN_CODE: no dedicated unit test file importing reading_rules was found. searched: grep "reading_rules|detect_reading_overrides|split_reading_parts" --kind test
