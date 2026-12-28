---
doc: modules/voice-speech-domain
title: Voice-Speech Domain & Ports
kind: module
covers:
  - services/voice-speech/src/*/domain/**
  - services/voice-speech/src/*/ports/**
verified: true
---

# Voice-Speech Domain & Ports

## 1. Purpose
The pure domain layer for voice-speech holds entities, budget/cost rules, errors, meaning preservation guard, script preparation, provider health state machine, and transcript quality rules. [services/voice-speech/src/voice_speech/domain/__init__.py:1-1]

The ports layer defines protocols, typed DTOs, and port-level errors for external clients, clock, speech providers, audio processing, and repositories/unit of work. [services/voice-speech/src/voice_speech/ports/__init__.py:1-1]

## 2. Responsibilities and behaviour
- Budget rules compute free-priority TTS character caps by clamping `paid_reserve_pct` to `[0, 100]` and returning integer floor of `daily_cap * (100 - clamped_reserve) // 100`, or `0` when `daily_cap <= 0`. [services/voice-speech/src/voice_speech/domain/budget_rules.py:8-13]
- TTS reservation allows `priority == "paid"` up to `daily_cap`, and any other priority up to `free_tts_char_cap(daily_cap, paid_reserve_pct)`. [services/voice-speech/src/voice_speech/domain/budget_rules.py:16-30]
- STT budget check returns `True` when `daily_cap_minutes > 0` and `seconds_used < float(daily_cap_minutes * 60)`. [services/voice-speech/src/voice_speech/domain/budget_rules.py:33-37]
- Provider cost estimation looks up `{provider_id}_per_min` for `operation == "stt"` and `{provider_id}_per_1k_chars` otherwise, returning `(0, False)` when missing or invalid and `(round(...), True)` when non-negative numeric pricing is present. [services/voice-speech/src/voice_speech/domain/budget_rules.py:40-68]
- `VoiceStatus` defines a 6-value `StrEnum`: `SUCCESS`, `NEEDS_CLARIFICATION`, `INVALID_INPUT`, `BUDGET_EXCEEDED`, `SERVICE_DISABLED`, and `PROVIDER_FAILED`. [services/voice-speech/src/voice_speech/domain/state_machine.py:13-21]
- Provider health transitions reset `state` to `HEALTHY` and clear failures/cooldown/error on success; increment `consecutive_failures` and set `state` to `UNHEALTHY` with `cooldown_until` when already unhealthy or threshold is reached. [services/voice-speech/src/voice_speech/domain/state_machine.py:32-56]
- `is_provider_available` returns `False` if `is_manually_bypassed` is `True` or `health.state == ProviderHealthState.MANUALLY_BYPASSED`, `True` if `health is None`, and `health.cooldown_until is not None and now >= health.cooldown_until` when `UNHEALTHY`. [services/voice-speech/src/voice_speech/domain/state_machine.py:59-74]
- `set_provider_manual_bypass` sets `MANUALLY_BYPASSED` and clears `cooldown_until` when `bypassed` is `True`, and resets to `HEALTHY` only when leaving `MANUALLY_BYPASSED`. [services/voice-speech/src/voice_speech/domain/state_machine.py:77-86]
- `normalize_transcript` collapses whitespace runs via `" ".join(raw_transcript.split())`. [services/voice-speech/src/voice_speech/domain/transcript_rules.py:10-12]
- `is_needs_clarification` returns `True` if normalized transcript length `< 2`, has no word tokens matching `_NON_WORD_RE`, or repeats a single token 4+ times (`len(tokens) >= 4 and len(set(tokens)) == 1`). [services/voice-speech/src/voice_speech/domain/transcript_rules.py:15-26]
- `verify` compares exact digit multisets, checks negation and uncertainty marker counts do not decrease, verifies `protected_terms` present in `source` remain in `rewritten`, and checks `?` intent is not lost. [services/voice-speech/src/voice_speech/domain/meaning_guard.py:63-107]
- `needs_script_rewrite` returns `False` for `"english"`, `True` for `"hinglish"`, checks `_COMMON_HINGLISH_MARKERS` on Roman words for `"hindi"`, and returns `False` for any other language. [services/voice-speech/src/voice_speech/domain/script_prep.py:125-135]
- `clean_script` strips system notes, URLs, emojis, markdown bullets/symbols, rewrites parentheticals (1–120 chars without nested parens) to `, yaani {inner}, `, and normalizes whitespace while preserving paragraph breaks. [services/voice-speech/src/voice_speech/domain/script_prep.py:138-157]
- `verbalize_script` converts rupee amounts (`_CURRENCY_RUPEE_RE`), dates (`_DATE_RE`), times (`_TIME_RE`), percentages (`_PERCENT_RE`), ordinals (`_ORDINAL_RE`), and `_ASTRO_TERMS` acronyms; for `"hinglish"` it replaces `rupees` with `rupaye`. [services/voice-speech/src/voice_speech/domain/script_prep.py:195-210]
- `apply_pronunciation` performs case-insensitive word-boundary substitutions from `pronunciation_dict`, skipping blank keys. [services/voice-speech/src/voice_speech/domain/script_prep.py:213-222]
- `split_into_sentences` splits on `_SENTENCE_SPLIT_RE` (whitespace after terminal punctuation). [services/voice-speech/src/voice_speech/domain/script_prep.py:225-231]
- `split_paragraph_chunks` splits on blank lines and greedily packs sentences (falling back to word boundaries for single sentences exceeding `max_chars`). [services/voice-speech/src/voice_speech/domain/script_prep.py:234-276]
- `segment_with_pauses` splits text into `(segment_text, trailing_pause_sec)` tuples using `persona.pause_timings_json`, protecting `...` and decimal numbers, applying `para_pause` at non-final paragraph ends, and splitting comma-separated bodies of length `>= 35` with `comma_pause`. [services/voice-speech/src/voice_speech/domain/script_prep.py:279-348]

## 3. Public interface

| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `free_tts_char_cap` | function | `(daily_cap: int, paid_reserve_pct: int) -> int` | Max TTS chars usable by free-priority traffic | [services/voice-speech/src/voice_speech/domain/budget_rules.py:8-13] |
| `can_reserve_tts` | function | `(*, priority: str, used_total: int, reserved_chars: int, daily_cap: int, paid_reserve_pct: int) -> bool` | Checks priority-aware daily TTS cap | [services/voice-speech/src/voice_speech/domain/budget_rules.py:16-30] |
| `can_run_stt` | function | `(*, seconds_used: float, daily_cap_minutes: int) -> bool` | Checks remaining daily STT seconds | [services/voice-speech/src/voice_speech/domain/budget_rules.py:33-37] |
| `calculate_provider_cost_usd_micros` | function | `(pricing_map: dict[str, Any] | None, *, provider_id: str, operation: str, duration_sec: float = 0.0, chars: int = 0) -> tuple[int, bool]` | Estimates vendor cost in micro-USD and returns `(cost, is_priced)` | [services/voice-speech/src/voice_speech/domain/budget_rules.py:40-68] |
| `PersonaProfile` | dataclass | frozen | Separable TTS persona configuration | [services/voice-speech/src/voice_speech/domain/entities.py:13-27] |
| `SttCacheEntry` | dataclass | frozen | Cached STT transcript keyed by `audio_media_id` | [services/voice-speech/src/voice_speech/domain/entities.py:30-41] |
| `DailyVoiceCounter` | dataclass | mutable | Daily STT/TTS usage counters keyed by `ist_date` | [services/voice-speech/src/voice_speech/domain/entities.py:44-55] |
| `VoiceUsageLog` | dataclass | frozen | Privacy-safe usage log entry (no raw transcript/script) | [services/voice-speech/src/voice_speech/domain/entities.py:58-78] |
| `VoiceProviderHealth` | dataclass | mutable | Provider health row for circuit breaking | [services/voice-speech/src/voice_speech/domain/entities.py:81-90] |
| `DEFAULT_PANDIT_JI_PERSONA` | const | `PersonaProfile` | Default `pandit_ji_v1` persona config | [services/voice-speech/src/voice_speech/domain/entities.py:93-117] |
| `DEFAULT_VOICE_CONFIG` | const | `dict[str, Any]` | Default runtime voice config map | [services/voice-speech/src/voice_speech/domain/entities.py:119-152] |
| `UnknownProviderError` | class | `(provider_id: str)` | `DomainError` HTTP `422`, code `UNKNOWN_PROVIDER` | [services/voice-speech/src/voice_speech/domain/errors.py:12-21] |
| `InvalidVoiceInputError` | class | `(message: str, *, code: str = "INVALID_VOICE_INPUT", details: dict[str, Any] | None = None)` | `DomainError` HTTP `422`, status `INVALID_INPUT` | [services/voice-speech/src/voice_speech/domain/errors.py:24-40] |
| `VoiceBudgetExceededError` | class | `(message: str, *, code: str = "BUDGET_EXCEEDED", details: dict[str, Any] | None = None)` | `DomainError` HTTP `429`, status `BUDGET_EXCEEDED` | [services/voice-speech/src/voice_speech/domain/errors.py:43-59] |
| `VoiceServiceDisabledError` | class | `(message: str, *, code: str = "SERVICE_DISABLED", details: dict[str, Any] | None = None)` | `DomainError` HTTP `503`, status `SERVICE_DISABLED` | [services/voice-speech/src/voice_speech/domain/errors.py:62-78] |
| `VoiceProviderFailedError` | class | `(message: str, *, code: str = "PROVIDER_FAILED", details: dict[str, Any] | None = None)` | `DomainError` HTTP `503`, status `PROVIDER_FAILED` | [services/voice-speech/src/voice_speech/domain/errors.py:81-97] |
| `MeaningGuardResult` | dataclass | frozen | `passed: bool`, `reasons: list[str]` | [services/voice-speech/src/voice_speech/domain/meaning_guard.py:50-55] |
| `verify` | function | `(source: str, rewritten: str, protected_terms: list[str] | None = None) -> MeaningGuardResult` | Meaning preservation check between source and rewritten chunk | [services/voice-speech/src/voice_speech/domain/meaning_guard.py:63-107] |
| `needs_script_rewrite` | function | `(text: str, language: str) -> bool` | Checks if Hinglish->Devanagari rewrite is required | [services/voice-speech/src/voice_speech/domain/script_prep.py:125-135] |
| `clean_script` | function | `(text: str) -> str` | Strips URLs, emojis, markdown, system notes; normalizes parens | [services/voice-speech/src/voice_speech/domain/script_prep.py:138-157] |
| `verbalize_script` | function | `(text: str, language: str = "hinglish") -> str` | Verbalizes currency, dates, times, `%`, ordinals, acronyms | [services/voice-speech/src/voice_speech/domain/script_prep.py:195-210] |
| `apply_pronunciation` | function | `(text: str, pronunciation_dict: dict[str, str]) -> str` | Applies pronunciation dictionary substitutions | [services/voice-speech/src/voice_speech/domain/script_prep.py:213-222] |
| `split_into_sentences` | function | `(text: str) -> list[str]` | Splits text into sentences keeping terminal punctuation | [services/voice-speech/src/voice_speech/domain/script_prep.py:225-231] |
| `split_paragraph_chunks` | function | `(text: str, *, max_chars: int = 1200) -> list[str]` | Splits text into chunks up to `max_chars` | [services/voice-speech/src/voice_speech/domain/script_prep.py:234-276] |
| `segment_with_pauses` | function | `(text: str, persona: PersonaProfile) -> list[tuple[str, float]]` | Splits script into `(text, pause_sec)` tuples | [services/voice-speech/src/voice_speech/domain/script_prep.py:279-348] |
| `VoiceStatus` | class | `StrEnum` | 6-value voice status vocabulary | [services/voice-speech/src/voice_speech/domain/state_machine.py:13-21] |
| `ProviderHealthState` | class | `StrEnum` | `HEALTHY`, `UNHEALTHY`, `MANUALLY_BYPASSED` | [services/voice-speech/src/voice_speech/domain/state_machine.py:24-29] |
| `record_provider_success` | function | `(health: VoiceProviderHealth) -> None` | Resets health to `HEALTHY` | [services/voice-speech/src/voice_speech/domain/state_machine.py:32-37] |
| `record_provider_failure` | function | `(health: VoiceProviderHealth, *, threshold: int, cooldown_sec: int, now: datetime, error_code: str | None = None) -> None` | Records failure and opens cooldown | [services/voice-speech/src/voice_speech/domain/state_machine.py:40-56] |
| `is_provider_available` | function | `(health: VoiceProviderHealth | None, *, now: datetime, is_manually_bypassed: bool) -> bool` | Checks if provider can be attempted | [services/voice-speech/src/voice_speech/domain/state_machine.py:59-74] |
| `set_provider_manual_bypass` | function | `(health: VoiceProviderHealth, bypassed: bool) -> None` | Toggles `MANUALLY_BYPASSED` state | [services/voice-speech/src/voice_speech/domain/state_machine.py:77-86] |
| `normalize_transcript` | function | `(raw_transcript: str) -> str` | Collapses whitespace runs and strips | [services/voice-speech/src/voice_speech/domain/transcript_rules.py:10-12] |
| `is_needs_clarification` | function | `(transcript: str) -> bool` | Flags empty, `<2` char, punctuation-only, or repetitive text | [services/voice-speech/src/voice_speech/domain/transcript_rules.py:15-26] |
| `TempLinkInfo` | dataclass | frozen | `temp_url`, `file_type` from `media-storage` | [services/voice-speech/src/voice_speech/ports/clients.py:9-14] |
| `MediaUploadResult` | dataclass | frozen | `media_id`, `file_type`, `size_bytes` | [services/voice-speech/src/voice_speech/ports/clients.py:17-23] |
| `LlmRewriteResult` | dataclass | frozen | `status`, `text`, `error_message` | [services/voice-speech/src/voice_speech/ports/clients.py:26-32] |
| `MediaStorageError` | class | `(status: str, message: str = "")` | Typed error raised by `MediaStorageClient` | [services/voice-speech/src/voice_speech/ports/clients.py:35-41] |
| `MediaStorageClient` | class | `Protocol` | `get_temp_link`, `download_bytes`, `store_media` | [services/voice-speech/src/voice_speech/ports/clients.py:44-71] |
| `LlmClient` | class | `Protocol` | `rewrite_script` for `script_rewrite` | [services/voice-speech/src/voice_speech/ports/clients.py:74-86] |
| `Clock` | class | `Protocol` | `now_utc`, `today_ist`, `monotonic` | [services/voice-speech/src/voice_speech/ports/clock.py:9-16] |
| `ProviderSttOutput` | dataclass | frozen | `transcript`, `detected_language`, `audio_duration_sec`, `estimated_cost_usd_micros` | [services/voice-speech/src/voice_speech/ports/providers.py:9-16] |
| `ProviderTtsOutput` | dataclass | frozen | `audio_bytes`, `mime_type`, `audio_duration_sec`, `estimated_cost_usd_micros` | [services/voice-speech/src/voice_speech/ports/providers.py:19-26] |
| `ConcatAudioResult` | dataclass | frozen | `audio_bytes`, `mime_type`, `audio_duration_sec` | [services/voice-speech/src/voice_speech/ports/providers.py:29-35] |
| `SttProviderError` | class | `(code: str, message: str = "")` | Error from an STT provider | [services/voice-speech/src/voice_speech/ports/providers.py:38-44] |
| `TtsProviderError` | class | `(code: str, message: str = "")` | Error from a TTS provider | [services/voice-speech/src/voice_speech/ports/providers.py:47-53] |
| `SttProvider` | class | `Protocol` | `provider_id`, async `transcribe` | [services/voice-speech/src/voice_speech/ports/providers.py:56-68] |
| `TtsProvider` | class | `Protocol` | `provider_id`, async `synthesize` | [services/voice-speech/src/voice_speech/ports/providers.py:71-84] |
| `AudioProcessor` | class | `Protocol` | `probe_duration_sec`, `concat_with_pauses` | [services/voice-speech/src/voice_speech/ports/providers.py:87-99] |
| `SttProviderRegistry` | class | `Protocol` | `get_stt`, `list_stt_ids` | [services/voice-speech/src/voice_speech/ports/providers.py:102-107] |
| `TtsProviderRegistry` | class | `Protocol` | `get_tts`, `list_tts_ids` | [services/voice-speech/src/voice_speech/ports/providers.py:110-115] |
| `PersonaRepo` | class | `Protocol` | `get_default`, `get_by_id`, `list_all`, `upsert` | [services/voice-speech/src/voice_speech/ports/repositories.py:19-23] |
| `SttCacheRepo` | class | `Protocol` | `get_unexpired`, `upsert_if_absent`, `acquire_lease`, `release_lease` | [services/voice-speech/src/voice_speech/ports/repositories.py:26-50] |
| `BudgetCounterRepo` | class | `Protocol` | `get_for_date`, `reserve_tts_chars`, `refund_tts_chars`, `reconcile_tts_commit`, `record_stt_usage`, `record_failed_cost` | [services/voice-speech/src/voice_speech/ports/repositories.py:53-98] |
| `UsageLogRepo` | class | `Protocol` | `insert`, `get_stt_cache_hit_rate` | [services/voice-speech/src/voice_speech/ports/repositories.py:101-109] |
| `ProviderHealthRepo` | class | `Protocol` | `get_all`, `get`, `upsert` | [services/voice-speech/src/voice_speech/ports/repositories.py:112-117] |
| `VoiceUnitOfWork` | class | `Protocol` | Exposes the 5 repos plus async context manager, `commit`, `rollback` | [services/voice-speech/src/voice_speech/ports/repositories.py:120-146] |

## 4. Data and state
- `PersonaProfile` stores `persona_id`, `display_name`, `is_default`, `is_active`, `tone_description`, `speaking_pace: Decimal`, `pronunciation_dict_json`, `pause_timings_json`, `language_rules_json`, `provider_voice_map_json`, and `updated_by` (default `"system"`). [services/voice-speech/src/voice_speech/domain/entities.py:13-27]
- `DEFAULT_PANDIT_JI_PERSONA` sets `speaking_pace=Decimal("0.85")`, 5 pronunciation mappings (`dharm`, `karm`, `vivah`, `samay`, `janm`), and 5 pause timings (`paragraph_sec`: 1.3, `question_sec`: 1.0, `sentence_sec`: 0.8, `ellipsis_sec`: 0.65, `comma_sec`: 0.28). [services/voice-speech/src/voice_speech/domain/entities.py:93-117]
- `SttCacheEntry` stores `audio_media_id`, `status: VoiceStatus`, `transcript`, `detected_language`, `audio_duration_sec`, `provider_id`, `expires_at`, and `created_at`. [services/voice-speech/src/voice_speech/domain/entities.py:30-41]
- `DailyVoiceCounter` is mutable and tracks `ist_date`, `tts_chars_used_total`, `tts_chars_used_paid`, `tts_chars_used_free`, `stt_seconds_used`, `tts_requests_count`, `stt_requests_count`, and `estimated_cost_usd_micros`. [services/voice-speech/src/voice_speech/domain/entities.py:44-55]
- `VoiceUsageLog` records `log_id`, `operation`, `status`, `provider_id`, `priority`, `language`, `persona_id`, `chars_billed`, `audio_duration_sec`, `estimated_cost_usd_micros`, `latency_ms`, `attempts_count`, `from_cache`, `trace_id`, `turn_id`, `part_index`, and `created_at`. [services/voice-speech/src/voice_speech/domain/entities.py:58-78]
- `VoiceProviderHealth` is mutable with `provider_id`, `operation`, `state` (default `ProviderHealthState.HEALTHY`), `consecutive_failures` (`0`), `cooldown_until` (`None`), and `last_error_code` (`None`). [services/voice-speech/src/voice_speech/domain/entities.py:81-90]
- `DEFAULT_VOICE_CONFIG` defines default switches, retry windows (`180`s), circuit-breaker threshold (`3`) and cooldown (`60`s), provider orders (`["navana_stt", "bolna_stt"]`, `["navana_tts", "bolna_tts"]`), `supported_languages` (`["hindi", "hinglish", "english"]`), size/duration/char limits, daily caps (`120000` TTS chars, `30`% paid reserve, `1000` STT minutes), `provider_models_json`, and `provider_pricing_usd_micros`. [services/voice-speech/src/voice_speech/domain/entities.py:119-152]

## 5. Key flows

### Script preparation pipeline (pure domain functions)
1. `needs_script_rewrite(text, language)` determines whether LLM `script_rewrite` is required. [services/voice-speech/src/voice_speech/domain/script_prep.py:125-135]
2. `split_paragraph_chunks` splits input into paragraph/sentence/word chunks up to `max_chars` (default `1200`). [services/voice-speech/src/voice_speech/domain/script_prep.py:234-276]
3. `verify(source, rewritten, protected_terms)` checks digits, negation markers, uncertainty markers, protected terms, and `?` preservation. [services/voice-speech/src/voice_speech/domain/meaning_guard.py:63-107]
4. `clean_script(text)` removes system notes, URLs, emojis, markdown, and normalizes parentheticals. [services/voice-speech/src/voice_speech/domain/script_prep.py:138-157]
5. `verbalize_script(text, language)` expands currency, dates, times, percentages, ordinals, and acronyms. [services/voice-speech/src/voice_speech/domain/script_prep.py:195-210]
6. `apply_pronunciation(text, pronunciation_dict)` applies persona pronunciation overrides. [services/voice-speech/src/voice_speech/domain/script_prep.py:213-222]
7. `segment_with_pauses(text, persona)` emits `(segment_text, trailing_pause_sec)` tuples for synthesis and concatenation. [services/voice-speech/src/voice_speech/domain/script_prep.py:279-348]

### Provider health circuit-breaker transitions
1. Before calling a provider, `is_provider_available` rejects manually bypassed providers and waits until `now >= health.cooldown_until` for `UNHEALTHY` providers. [services/voice-speech/src/voice_speech/domain/state_machine.py:59-74]
2. On success, `record_provider_success` resets state to `HEALTHY` and zeroes `consecutive_failures`. [services/voice-speech/src/voice_speech/domain/state_machine.py:32-37]
3. On failure, `record_provider_failure` increments `consecutive_failures` and opens/extends cooldown if already `UNHEALTHY` or `consecutive_failures >= max(1, threshold)`. [services/voice-speech/src/voice_speech/domain/state_machine.py:40-56]

## 6. Dependencies
- Internal: `shared.errors.DomainError` is imported by errors.py. [services/voice-speech/src/voice_speech/domain/errors.py:7-7]
- Internal: `voice_speech.domain.state_machine` is imported by entities.py, and `voice_speech.domain.entities` is imported by script_prep.py and repositories.py. [services/voice-speech/src/voice_speech/domain/entities.py:10-10] [services/voice-speech/src/voice_speech/domain/script_prep.py:7-7] [services/voice-speech/src/voice_speech/ports/repositories.py:10-16]
- NOT_IN_CODE: no third-party package imports in domain/ or ports/; only Python stdlib modules (`collections`, `dataclasses`, `datetime`, `decimal`, `enum`, `re`, `types`, `typing`) are imported. searched: deps.py --out on services/voice-speech/src/voice_speech/domain and services/voice-speech/src/voice_speech/ports

## 7. Configuration
- `DEFAULT_VOICE_CONFIG` holds default configuration dictionary values in code (no env var reads). [services/voice-speech/src/voice_speech/domain/entities.py:119-152]
- NOT_IN_CODE: no environment variable reads in domain/ or ports/. searched: grep.py "os\.environ|getenv|settings|env" --path services/voice-speech/src/voice_speech/domain and services/voice-speech/src/voice_speech/ports

## 8. Errors and edge cases handled
- All domain errors inherit from `DomainError` and bind HTTP statuses and `VoiceStatus` values: `UnknownProviderError` (`422`), `InvalidVoiceInputError` (`422`), `VoiceBudgetExceededError` (`429`), `VoiceServiceDisabledError` (`503`), `VoiceProviderFailedError` (`503`). [services/voice-speech/src/voice_speech/domain/errors.py:12-97]
- Port errors `MediaStorageError`, `SttProviderError`, and `TtsProviderError` extend `Exception` and store a typed `status` or `code` plus `message`. [services/voice-speech/src/voice_speech/ports/clients.py:35-41] [services/voice-speech/src/voice_speech/ports/providers.py:38-53]
- `_replace_date` returns the original match unchanged if `month_name is None` or day is not in `1 <= day <= 31`. [services/voice-speech/src/voice_speech/domain/script_prep.py:160-166]
- `segment_with_pauses` protects `...` and decimal numbers (`(?<!\d)\.(?!\d)`) from being split as sentence boundaries. [services/voice-speech/src/voice_speech/domain/script_prep.py:296-304]
- `calculate_provider_cost_usd_micros` clamps negative `duration_sec` and `chars` to `0` and returns `(0, False)` for non-dict `pricing_map`, missing keys, or negative/non-numeric rates. [services/voice-speech/src/voice_speech/domain/budget_rules.py:52-68]

## 9. Tests
- Unit tests in test_script_prep_and_guard.py: `test_2_3b_3_script_prep_cleanup_verbalization_pronunciation_and_pauses` and `test_2_3b_5_meaning_guard_catches_single_element_mutations`. [services/voice-speech/tests/unit/test_script_prep_and_guard.py:10-10] [services/voice-speech/tests/unit/test_script_prep_and_guard.py:90-90]
- Unit tests in test_stt_core.py: `test_2_3a_6_needs_clarification_rules_and_endpoint` (imports `SttCacheEntry`, `VoiceStatus`, `MediaStorageError`, `ProviderSttOutput`). [services/voice-speech/tests/unit/test_stt_core.py:278-278] [services/voice-speech/tests/unit/test_stt_core.py:14-22]
- Unit tests in test_failover_budgets_admin.py: imports `entities`, `state_machine`, `clients`, and `providers` symbols to exercise failover, budget, and admin flows. [services/voice-speech/tests/unit/test_failover_budgets_admin.py:30-41]
- Unit tests in test_registry_and_media_client.py: imports `UnknownProviderError` and `MediaStorageError`. [services/voice-speech/tests/unit/test_registry_and_media_client.py:15-16]
- Unit tests in test_tts_core.py: imports `entities`, `VoiceStatus`, and `ports.clients`. [services/voice-speech/tests/unit/test_tts_core.py:15-21]

## 10. Unknowns and gaps
- UNKNOWN: Concrete implementations of `MediaStorageClient`, `LlmClient`, `Clock`, `SttProvider`, `TtsProvider`, `AudioProcessor`, registries, and `VoiceUnitOfWork` live outside this shard in adapters/.
- UNKNOWN: How `DEFAULT_VOICE_CONFIG` values are overridden at runtime (database/admin config layer is outside this shard).
