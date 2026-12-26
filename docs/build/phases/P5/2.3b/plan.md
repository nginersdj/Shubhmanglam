# Implementation Plan — Task 2.3b (`voice-speech` Script Prep, Meaning Guard, Pause Stitching, Persona & TTS Core)

**Phase:** P5 (`voice-speech` Service)
**Requirements:** `REQ-VOICE-005`, `REQ-VOICE-007`, `REQ-VOICE-013`, `REQ-VOICE-014`, `REQ-VOICE-015`, `REQ-VOICE-016`, `REQ-VOICE-017`, `REQ-VOICE-018`, `REQ-VOICE-019`, `REQ-VOICE-020`, `REQ-VOICE-021`
**Acceptance Tests:** `voice-speech#2`, `voice-speech#7`, `voice-speech#8`, `voice-speech#9`, `voice-speech#10`, `voice-speech#11`

## 1. Files to Create or Change (by layer)

### Domain Layer (`services/voice-speech/src/voice_speech/domain/`) — pure Python, zero I/O
- **Create `script_prep.py`:**
  - `cleanup_non_spoken(text: str) -> str`: strip URLs, emojis, markdown bullets/symbols, internal system notes; rewrite short parenthetical remarks into natural spoken phrasing (`yaani ...`).
  - `needs_script_rewrite(text: str, language: str) -> bool`: return `True` for `language == "hinglish"` or `language == "hindi"` containing Romanized Hindi word tokens; `False` for pure English or pure Devanagari Hindi.
  - `split_into_paragraph_chunks(text: str, max_chars: int = 1200) -> list[str]`: split cleaned text on paragraph boundaries into chunks `<= max_chars` (falling back to sentence splits for an oversized single paragraph).
  - `split_into_sentences(text: str) -> list[str]`: split a chunk on `.`, `।`, `?`, `!`, keeping terminal punctuation.
  - `verbalize_and_apply_pronunciation(text: str, pronunciation_dict: dict[str, str]) -> str`: verbalize currency (`₹`/Rs), percentages (`%`), dates (`DD/MM/YYYY`), clock times (`HH:MM AM/PM` with morning/afternoon/evening/night phrasing), ordinals (`1st`, `2nd`, `5th`, ...), plain numbers/years, common acronyms/astrology terms, and apply word-boundary case-insensitive `pronunciation_dict` substitutions (`dharm→dharam`, `karm→karam`, `vivah→biyah`, `samay→samai`, `janm→janam`).
  - `segment_with_pauses(text: str, pause_timings: dict[str, float]) -> list[tuple[str, float]]`: emit ordered `(segment_text, trailing_pause_sec)` tuples using `paragraph_sec` (`1.3`), `question_sec` (`1.0`), `sentence_sec` (`0.8`), `ellipsis_sec` (`0.65`), `comma_sec` (`0.28`).
- **Create `meaning_guard.py`:**
  - `MeaningCheckResult(passed: bool, reasons: tuple[str, ...])` dataclass.
  - `verify(source: str, rewritten: str, protected_terms: tuple[str, ...] | list[str] = ()) -> MeaningCheckResult`: verify (1) exact digit/number tokens, (2) negation markers (`not`/`never`/`nahi`/`mat`/`नहीं`/`मत`), (3) uncertainty markers (`maybe`/`approx`/`approximately`/`lagbhag`/`shayad`/`लगभग`/`शायद`), (4) caller-supplied `protected_terms` (case-insensitive substring check), (5) question tone (`?` preserved when present in source).
- **Update `entities.py`** (only if needed): ensure `TtsUsage` / existing `VoiceUsageLog` supports `priority`, `persona_id`, `chars_billed`, `audio_duration_sec`, `estimated_cost_usd_micros`.

### Ports Layer (`services/voice-speech/src/voice_speech/ports/`)
- **Update `clients.py`:**
  - Add `StoredMediaResult(media_id: str)` dataclass.
  - Add `store_media(self, *, category: str, file_bytes: bytes, file_type: str, idempotency_key: str, trace_id: str, ttl_seconds: int | None = None) -> StoredMediaResult` to `MediaStorageClient`.
  - Add `LlmRewriteResult(status: str, result_text: str | None, error_message: str | None = None)` dataclass, `LlmClientError`, and `LlmClient(Protocol)` with `async def rewrite_script(self, *, instructions: str, input_text: str, max_output_length: int, custom_time_limit_sec: int, allow_response_caching: bool, source_tag: str, trace_id: str, turn_id: str | None = None) -> LlmRewriteResult`.
- **Update `providers.py`:**
  - Add `ProviderTtsOutput(audio_bytes: bytes, mime_type: str, duration_sec: float | None = None, estimated_cost_usd_micros: int = 0)` and `TtsProviderError`.
  - Add `TtsProvider(Protocol)` with `provider_id: str` and `async def synthesize(self, text: str, language: str, persona: PersonaProfile, timeout_sec: float) -> ProviderTtsOutput`.
  - Add `def concat_with_pauses(self, segments: list[tuple[bytes, float]]) -> tuple[bytes, str, float]` to `AudioProcessor`.
  - Add `get_tts(provider_id: str) -> TtsProvider` and `list_tts_ids() -> list[str]` to `ProviderRegistry` (keep `SttProviderRegistry` backwards-compatible or alias).
- **Update `repositories.py`:**
  - Add `record_tts_usage(self, ist_date: date, *, chars_used: int, priority: str, cost_usd_micros: int) -> DailyVoiceCounter` to `BudgetCounterRepo`.

### Application Layer (`services/voice-speech/src/voice_speech/application/`)
- **Update `dto.py`:**
  - Add `GenerateVoiceCommand` and `GenerateVoiceResult` dataclasses.
- **Create `generate_voice_use_case.py` (`GenerateVoiceUseCase`):**
  1. Check `tts_enabled` kill switch (return `Service Disabled` if `False`, keeping the hook simple for `2.3c` budget/failover expansion).
  2. Validate non-empty `text`, `language` in `supported_languages`, `priority` in `{"paid", "free"}`, length cap (`4,000` standard / `12,000` extended → `Invalid Input / Limit Exceeded`).
  3. Load `PersonaProfile` (`persona_profile_id` or default `pandit_ji_v1`); missing or `is_active=False` → `Invalid Input / Limit Exceeded`.
  4. Run `cleanup_non_spoken(text)`.
  5. If `needs_script_rewrite(cleaned, language)`:
     - Split into `<= 1,200`-char paragraph chunks; run concurrently with `asyncio.Semaphore(3)` preserving order.
     - Call `llm_client.rewrite_script` (`task_type="script_rewrite"`, `execution_mode="Live"`, `expected_output_format="plain_text"`, `max_output_length=2500`, `allow_response_caching=True`, `source_tag="voice-speech"`, `custom_time_limit_sec=min(45, remaining_budget)`).
     - Any non-`Success` status or timeout → emit `voice_script_rewrite_failed` ops alert, log usage, return `Provider Failed / Retry Exhausted` (no rule-only fallback).
     - Run `meaning_guard.verify`; on 1st failure retry chunk once with mismatch feedback; on 2nd failure split chunk into sentences and rewrite+verify each sentence; if any sentence still fails → emit `voice_script_rewrite_failed` alert, return `Provider Failed / Retry Exhausted`.
  6. Run `verbalize_and_apply_pronunciation(script, persona.pronunciation_dict_json)` and `segment_with_pauses(final_spoken_script, persona.pause_timings_json)`.
  7. Synthesize each segment via primary `TtsProvider` (from `tts_provider_order`, skipping bypassed/missing IDs; full 180s failover/health circuit breaker is `2.3c`) and stitch via `AudioProcessor.concat_with_pauses` to `audio/ogg; codecs=opus`.
  8. Mint `upload_idempotency_key = f"tts-upload:{uuidv7()}"` and call `MediaStorageClient.store_media(..., category="generated_voice_replies", file_type="audio/ogg; codecs=opus")` with 1 transient retry reusing the exact same key; clear `final_audio_bytes = b""` in `finally`; map `Invalid File / Limit Exceeded` → `422`, `Service Disabled` → `503` + alert, `Storage Unavailable`/network → `503` + alert.
  9. Persist `daily_voice_counters` (`record_tts_usage` with `chars_billed = len(final_spoken_script)`) and `voice_usage_logs` (`log_id = generate_id("vlg_")`, zero PII/raw script), log structured metadata, return `GenerateVoiceResult`.

### Adapters Layer (`services/voice-speech/src/voice_speech/adapters/`)
- **Update `clients/media_storage_client.py`:** implement `store_media` (multipart `POST /v1/media`, `30s` timeout, 1 immediate retry on transient network/5xx reusing `X-Idempotency-Key`, typed `MediaStorageError` mapping).
- **Create `clients/llm_client.py` (`HttpLlmClient`):** `httpx.AsyncClient` posting to `POST /v1/generate` with `X-Internal-Api-Key`, `X-Caller-Service="voice-speech"`, `X-Trace-Id`, `X-Turn-Id`, `task_type="script_rewrite"`, `execution_mode="Live"`, `expected_output_format="plain_text"`, `max_output_length=2500`, `allow_response_caching=True`, `source_tag="voice-speech"`, `custom_time_limit_sec=min(45, ...)`, HTTP client timeout `min(50, ...)`.
- **Create `providers/_http_tts.py`, `navana_tts.py`, `bolna_tts.py`, `local_tts.py`, `fake_tts.py`:** mirror the existing `_http_stt.py` / `*_stt.py` / `fake_stt.py` pattern.
- **Update `providers/registry.py`:** register `navana_tts`, `bolna_tts`, `local_tts` (with `fake_tts` mode toggles) and expose `get_tts` / `list_tts_ids`.
- **Update `providers/audio_processor.py`:** implement `concat_with_pauses` using `ffmpeg` to stitch audio segments with exact silence padding and transcode final output to WhatsApp-native `audio/ogg; codecs=opus` (mono, 16 kHz / 24 kbps), then probe total duration via `ffprobe`.
- **Update `db/repositories.py` and `db/fake_uow.py`:** implement `record_tts_usage` on `SqlAlchemyBudgetCounterRepo` and `FakeBudgetCounterRepo`.

### API & Wiring Layer (`services/voice-speech/src/voice_speech/`)
- **Update `api/schemas.py`:** add `TtsRequest` (`ConfigDict(extra="ignore")`, non-empty stripped `text`, `language="hinglish"`, `persona_profile_id=None`, `priority="free"`, `extended_mode=False`, `include_final_script=False`, `protected_terms: list[str] = []`, `turn_id=None`, `part_index=None`) and `TtsData`.
- **Update `api/router.py`:** add `POST /v1/tts` using shared `verify_internal_api_key` and uniform `ApiResponse` envelope (`SttEnvelope` / `TtsEnvelope` status mapping).
- **Update `bootstrap.py`:** wire `HttpLlmClient`, TTS providers in `ProviderRegistry`, and `GenerateVoiceUseCase` onto `app.state`.

## 2. Contracts, Tables & Migrations Involved
- **Contracts:** `docs/tech/contracts/api/voice-speech.yaml` (`POST /v1/tts`, `TtsEnvelope`, `VoiceStatus`), `docs/tech/contracts/api/llm.yaml` (`POST /v1/generate`), `docs/tech/contracts/api/media-storage.yaml` (`POST /v1/media`).
- **Tables:** Reuses existing `db_voice` tables from `2.3a` (`persona_profiles`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config`). **No new Alembic migrations required.**

## 3. Order of Work
1. Domain pure modules (`script_prep.py`, `meaning_guard.py`).
2. Ports updates (`clients.py`, `providers.py`, `repositories.py`) and DTOs (`application/dto.py`).
3. Adapters (`media_storage_client.py` upload, `llm_client.py`, `*_tts.py` + `fake_tts.py`, `registry.py`, `audio_processor.py` `concat_with_pauses`, `repositories.py` + `fake_uow.py`).
4. `GenerateVoiceUseCase` (`application/generate_voice_use_case.py`).
5. API (`schemas.py`, `router.py`) and wiring (`bootstrap.py`).
6. Run `test-runner` (pytest + ruff + mypy --strict + import-linter).

## 4. Open Questions
None — all design details are settled by `services/voice-speech.md`, `voice-speech.yaml`, `llm.yaml`, `media-storage.yaml`, `D-016`, `D-017`, and `D-025`.

## 5. Deliberately Not Being Done (Deferred to `2.3c`)
- Full 180s multi-provider TTS failover loop with circuit-breaker cooldown (`voice-speech#12`).
- Upfront TTS budget reservation (`SELECT FOR UPDATE`) and 30% Paid-Priority Reserve enforcement (`voice-speech#15`).
- Independent kill-switch admin toggling tests (`voice-speech#14`).
- `/v1/admin/config`, `/v1/admin/personas`, `/v1/admin/metrics` endpoints.
- `02:30 IST` cleanup worker (`worker/runner.py`, `worker/tasks.py`) and `Dockerfile` / `docker-compose.yml` wiring.
