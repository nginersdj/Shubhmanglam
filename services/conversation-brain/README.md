# `conversation-brain` Service

Channel-neutral central conversation orchestrator and sole user-facing speaker (`:8004`, `db_brain`) for Shubhmanglam v1 (`REQ-CONV-001`, `D-001`, `D-003`, `D-013`). Owns canonical `user_id` (`usr_*`) mapping, consent/opt-out/abuse state, user preferences, birth profiles, conversation state, per-user turn queue, long-term memory, chat history, compacted summaries, shadow logs, hold-settlement outbox, notified released holds, processed callback events, delayed flow jobs, and 30-minute self-harm care check-ins.

## Scope

### Implemented (`3.1a` + `3.1b` — Phase P6; `3.2a` + `3.2b` + `3.2c` + `3.2c-fix1` + `3.2c-fix2` — Phase P7; `3.3` + `3.3-fix1` + `3.3-fix2` + `3.3-fix3` — Phase P8; `C2.1` — Phase C2)
- **Alembic schema (`db_brain`, `0001_initial_brain_schema.py`):** creates all 14 tables upfront (`user_accounts`, `birth_profiles`, `conversation_states`, `turn_queue_items`, `user_long_term_memories`, `chat_messages`, `compacted_summaries`, `shadow_trial_logs`, `crisis_checkin_jobs`, `delayed_flow_jobs`, `processed_events`, `hold_settlement_outbox`, `notified_released_holds`, `service_config`), unique constraints (`uq_user_accounts_channel_user`, `uq_hold_settlement_outbox_idem`), FK `ON DELETE CASCADE` to `user_accounts`, and partial indexes on active queues/jobs. The 4 columns holding 5-char-prefix UUIDv7s (`cmsg_`, `csum_`, `djob_`, 41 chars) use `VARCHAR(48)`.
- **Centralized LLM prompt registry (`domain/prompts/`, `C2.1` / `REQ-CONV-027` / `D-082` / `D-083`):** pure-domain registry (`PromptKey`, `PromptSpec`, `render_prompt`) loading 11 versioned Markdown templates under `domain/prompts/templates/*.md` via `importlib.resources` (`conv_v2_agent`, `free_reading`, `paid_reading`, `reading_saar`, `followup_classifier`, `followup_chat`, `probing_companion`, `compaction`, `shadow_live_agent`, `shadow_quality_judge`, `scripture_remedy`) with centralized JSON output schemas in `domain/prompts/schemas.py` (`CONV_V2_OUTPUT_SCHEMA`, `LIVE_AGENT_OUTPUT_SCHEMA`, `QUALITY_JUDGE_OUTPUT_SCHEMA`, `FOLLOWUP_CLASSIFIER_SCHEMA`, `SCRIPTURE_ENRICHMENT_SCHEMA`). Every caller (`LlmScriptureAdapter`, `CompactionService`, `ProcessTurnUseCase`, `ReadingOrchestrator`, `ShadowTrialRunner`) emits structured `llm_prompt_invoked` logs via `PromptSpec.log_fields()` (`prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id`; no raw instructions or user PII).
- **Pure deterministic Crisis Gate (`domain/crisis_gate.py`):** zero-LLM, zero-I/O regex/keyword classifier with Unicode NFC, zero-width stripping, spaced-letter collapse, and leetspeak normalization covering English, Hinglish, and Devanagari self-harm (`14416`) and domestic violence (`112`/`181`) triggers using runtime `crisis_helplines` defaults.
- **Turn ingress & pre-queue bypass (`application/receive_turn_use_case.py`, `api/router.py`):**
  - Deduplicates by `turn_id` PK (`200 Duplicate Turn`, `disposition="deduplicated"`).
  - Lazily provisions `user_accounts` (`usr_*`), `conversation_states`, and `user_long_term_memories`.
  - Runs the pre-queue Crisis Gate overriding `is_opted_out`, `abuse_paused`, `is_underage_blocked`, and `consent_status` (`D-018`): enqueues `hold_settlement_outbox(action="release", idempotency_key="release:crisis:<turn_id>", reason="safety_turn")`, clears `active_hold_id`, sets `suppress_delivery=True`, inserts `turn_queue_items(status="crisis_bypassed")`, schedules a 30m `crisis_checkin_jobs` row for `self_harm`, logs inbound/outbound `chat_messages`, commits, sends helpline text via `messaging-gateway` (0 credits), and emits a `critical` alert.
  - On normal turns: inserts `turn_queue_items(status="queued")`, cancels pending `delayed_flow_jobs`, and sends at most one 5m rate-limited wait notice when `active_turn_id` is set with `active_turn_is_paid=True`.
- **Priority gates, consent & age-guard rules (`domain/priority_gates.py`, `domain/birth_rules.py`, `application/process_turn_use_case.py`):**
  - Strict §6.2 gate order: `abuse_paused` silent drop → polite human-help request (`angry_human_request`, 6h alert cooldown, no pause) → opt-out keywords & same-turn auto-resume → reply-mode commands (`text`/`voice`/`both`) → 2-strike abuse within 24h (no auto-decay on normal turns) → sexual advances → hard refusals (death prediction, pre-natal sex determination, black magic, gambling/crypto tips, medical advice, credential requests) → explicit consent gate (holds `held_first_message` without overwrite, replays on accept, re-prompts after decline) → underage block guard.
  - Pure `resolve_effective_flow` (`user.flow_override > tester_flow_overrides[tester_group] > default_flow`, `D-025`) and `domain/birth_rules.py` age-guard/child-safe topic helpers.
- **Birth collection, family profiles & post-confirm edits (`domain/birth_rules.py`, `application/birth_collection_service.py`):**
  - Extracts birth details from free text or WhatsApp in-chat interactive forms (`flow_response`), applies the 5 configurable uncertainty rules (`service_config.birth_uncertainty_defaults`: dayparts, unknown time, month+year, year-only, multi-turn partial DOB stitching in `partial_dob_json`), rejects DOB `< 1900-01-01` or future dates, and enforces 18+ / `<10` / `<12` age guards.
  - Resolves Indian birthplaces via `astrology-kundli` `POST /v1/locations/resolve`, handles `ambiguous` city disambiguation (`max_city_disambiguation_attempts=2`, auto-picks top candidate after max attempts), and handles `422` location errors with 0 credits charged.
  - Runs read-back confirmation (supports Fix/correction including birthplace re-resolution, auto-confirms after `auto_confirm_readback_count=2`), creates charts via `POST /v1/kundlis` (+ best-effort chart image), and keeps `boundary_caution` strictly internal.
  - Supports free vs paid `post_confirm_edit` (precautionary Confirm/Cancel prompt before spend; computes Kundli *before* `POST /v1/credits/spend` per `D-022`) and free creation of family `birth_profiles` (confirmed non-`self` family profiles stay in durable probing with 0 hold and route through entitlement check + precautionary confirmation on probing stop, selecting `profile_unlock_and_reading` until unlocked and `deep_question` thereafter per `D-050`; never `initial_overview`).
- **Interactive buttons (`domain/probing_rules.py`, `application/process_turn_use_case.py`):** read-back, precautionary Confirm/Cancel, and language-switch prompts emit `message_type="interactive"` with `InteractiveButtonsPayload` (`{subtype: "buttons", body_text, buttons}`) matching `messaging-gateway.yaml`.
- **Durable probing, follow-ups, reading orchestration & hold lifecycle (`domain/probing_rules.py`, `domain/reading_rules.py`, `ports/providers.py`, `adapters/providers/`, `application/reading_orchestrator.py`):**
  - **Probing (0 credits held):** tracks `probe_count`, `asked_questions`, `answers`, `topic`, and `worry` in `conversation_states.probing_state_json`, stopping at `max_free_probes` (default `2`, capped at `3`) or when the user message is hurried/detailed. `self` profiles proceed to `initial_overview`; non-`self` family profiles check entitlement and send a precautionary Confirm/Cancel prompt (or paywall reply if ineligible) with 0 holds.
  - **Repeat cache & in-context follow-ups (`D-022`):** serves repeat-last-reading requests from `last_reading_cache_json` (0 credits); classifies follow-ups via `llm` (`task_type="context_empathy"`, `structured_json`) under `max_free_followups_per_reading` (default `5`, `0` = unlimited) and answers free via `llm` (`task_type="chat"`).
  - **Entitlement & precautionary notice (`D-014`, `D-057`):** checks `orders-payments` `POST /v1/entitlements/check` (including on `start_post_payment_reading` with `trace_id` propagation for both `pre_payment_confirmed=False` and `True`; ineligible wallets return paywall text before staging precautionary confirm, and entitlement errors emit an ops alert and send a safe retry message rather than defaulting `credits_required=1`), persists `pending_precautionary_json`, transitions to `awaiting_precautionary_confirm`, and awaits Confirm/Cancel before reserving any paid reading hold.
  - **Hold reservation, heartbeat & lease renewal (`D-014`, `D-025`):** reserves `hold:<turn_id>`, runs an async heartbeat loop every `hold_heartbeat_interval_sec` (default `60s`) calling `POST /v1/holds/{hold_id}/heartbeat` and renewing `turn_queue_items.locked_until` (`+120s`), and enforces `hold_max_ceiling_sec` (default `900s`).
  - **Chart, transits, scripture & reading generation (`D-023`):** fetches chart via `GET /v1/kundlis/{id}` (silent `POST /v1/kundlis` re-create on `404`), fetches transits with `include_marriage_windows=not is_under_12`, applies child-safe (`<12`), grief/bereavement, and body/weight overrides, enriches remedies non-fatally via `ScriptureKnowledgePort` (`LlmScriptureAdapter`, `task_type="scripture_remedy_enrichment"`), generates `free_reading` / `paid_reading` (1 `force_compact` retry on `422 Invalid Input / Limit Exceeded`; refusal or blank output releases hold with 0 charge), and generates non-fatal `SAAR` summaries for paid readings.
  - **Voice splitting, parallel TTS & fallback (`domain/script_splitter.py`, `adapters/clients/voice_client.py`):** splits voice scripts into self-contained segments (`<= voice_part_max_chars`, default `4000`), calls `voice-speech` `POST /v1/tts` in parallel across parts (`185s` client timeout; disabled for English unless `english_voice_enabled=true`), falls back to text per part on non-`Success` / error (emitting ops alert on `Budget Exceeded` / `Service Disabled`), and supports `reply_mode="both"` by sending text alongside voice.
  - **Suppression, delivery & commit/release (`D-018`, `D-023`, `D-025`, `D-056`, `D-057`):** re-reads `suppress_delivery` before dispatch and again after TTS; sends best-effort chart image first on `initial_overview` (`msg:<turn_id>:chart:a1`); commits hold (`commit:<turn_id>`) on Part 1 `Accepted` or optimistic `Uncertain` (+ warning alert, no Part 1 resend), caches `last_reading_cache_json`, resets `fetched_chart_context_json` (`free_followups_used=0`), and sends Part 2+/`SAAR` with 2 retries + text fallback. On Part 1 `Failed`, LLM refusal, heartbeat ceiling abort, and `_release_and_apologize` paths, records `notified_released_holds` *before* calling `release_hold` (`release:<turn_id>`, `reason="caller_release"`) and sends an apology. On heartbeat `hold_expired`, atomically checks/records `notified_released_holds` and resets stage in one UoW without calling `release_hold`, skipping the apology if `timeout_auto_release` already notified (`D-056`, `D-057`). On `Window Closed`, releases without inserting `notified_released_holds` or apologizing. Immediate settlement retries fall back to `hold_settlement_outbox`.
- **Paywall anti-spam cadence & Manual UPI UTR side-flow (`domain/paywall_rules.py`, `application/reading_orchestrator.py`, `application/process_turn_use_case.py`):**
  - Enforces paywall anti-spam rules (`paywall_daily_cap=3` reset at `00:00 IST`, `paywall_min_gap_hours=6`, every 3rd non-ack turn, immediate bypass on explicit payment request, suppressed on simple acknowledgements), fetches catalog offers and starts payments via `orders-payments`, and records `pending_payment_question`.
  - Handles the Manual UPI UTR side-flow (`12-22` alphanumeric UTR extraction, `cancel` exit, `POST /v1/manual-claims` without logging raw UTR).
- **Async callbacks (`api/router.py`, `application/delivery_status_use_case.py`, `application/payment_confirmed_use_case.py`, `application/credits_released_use_case.py`):**
  - `delivery-status` (`messaging-gateway` only): deduplicates by `event_id` in `processed_events`, applies monotonic updates (`Pending -> Accepted -> Delivered -> Read`), records `Failed` even after `Accepted`/`Delivered`/`Read`, and emits a warning ops alert on post-`Accepted` failure.
  - `payment-confirmed` (`orders-payments` only): deduplicates by `event_id`, checks reachability & opt-out, sends payment confirmation, and atomically records `processed_events` with `delayed_flow_jobs(job_type="post_payment_settle", payload_json={..., "pre_payment_confirmed": False}, run_at=now + post_payment_settle_sec)`.
  - `credits-released` (`orders-payments` only): deduplicates by `event_id`, suppresses duplicate `caller_release` and `timeout_auto_release` notices found in `notified_released_holds`, records `hold_id` after sending a `timeout_auto_release` notice (`D-056`, `D-057`), checks reachability & opt-out, and sends a warm notice.
- **Smart language switching (`domain/language_rules.py`):** defaults to `hinglish`, tracks consecutive non-Hinglish (`english` or Devanagari `hindi`) streaks, resets on Hinglish turns, appends interactive switch buttons at `language_auto_switch_streak=2`, and immediately locks language on explicit switch request or switch-button tap.
- **Reusable Kundli chart image lifecycle (`application/chart_reuse_service.py`):** checks `chart_media_id` liveness via `media-storage` `GET /v1/media/{media_id}`; reuses active media directly, regenerates once with `force_regenerate=True` on `404`/`410` and updates `birth_profiles.chart_media_id`, or sends a warm apology and emits an ops alert on failure (0 credits).
- **Context compaction & 14-fact long-term memory (`domain/compaction_rules.py`, `application/compaction_service.py`):** estimates message tokens, triggers `maybe_compact` at `>= context_compaction_threshold_pct` (default `60%` of `DEFAULT_CONTEXT_WINDOW_TOKENS = 16_000`) and `force_compact` on LLM `422 Invalid Input / Limit Exceeded`, calls `llm` (`task_type="context_empathy"`, `plain_text`, forwarding `trace_id`/`turn_id`) to write `compacted_summaries` (`csum_*`) and mark older `chat_messages.is_compacted=True` while preserving recent turns, degrades gracefully on LLM failure, and deduplicates/caps `user_long_term_memories.facts_json` at `<= 14`.
- **Operator admin controls (`api/admin_router.py`, `application/admin_user_use_case.py`, `domain/config_rules.py`):**
  - `POST /v1/admin/users/{user_id}/resume`: clears `abuse_paused`, `abuse_strike_count=0`, and `is_underage_blocked`.
  - `PATCH /v1/admin/users/{user_id}/routing`: updates `tester_group` and/or `flow_override` (`legacy`, `conv_v2`, `agent_trial`, or `null`).
  - `DELETE /v1/admin/users/{user_id}`: deletes `db_brain` user row (cascading child tables) and calls `media-storage` `POST /v1/media/batch-delete` (`X-Idempotency-Key: del-user:<user_id>`) strictly for distinct user-private `audio_media_id`s (never shared `chart_media_id`s; skipped when empty; best-effort with ops alert on failure).
  - `GET/PATCH /v1/admin/config` (validates keys/types/enums and immediately invalidates the 30s cache) and `GET /v1/admin/metrics` (turn queue & crisis check-in job counts by status, plus `shadow_trial_logs` counts by `trial_mode`).
- **In-process background workers (`worker/runner.py`, `worker/tasks.py`):** started on lifespan when `ENABLE_WORKERS=true` (`BrainSettings.enable_workers` defaults to `False`):
  - **Turn queue (`1s` poll, `120s` lease, max `3` attempts):** `SELECT ... FOR UPDATE OF cs, t SKIP LOCKED` serializing at most one active turn per user while allowing different users concurrently, with stale-lease recovery and terminal error alerting (`ProcessTurnUseCase`).
  - **Hold-settlement outbox (`5s` poll, `60s` lease, max `20` attempts):** retries `commit`/`release` calls to `orders-payments` with exponential backoff (`5s * 2^(attempts-1)`, capped at `300s`); HTTP `404`/`400` (and other non-429 `4xx`) transitions immediately to `dead_letter` with a `critical` alert (`HoldSettlementOutboxUseCase`).
  - **Delayed flow jobs (`15s` poll, `120s` lease, max `3` attempts):** claims due `post_payment_settle` and `paid_probe_timeout` jobs (`SELECT ... FOR UPDATE SKIP LOCKED`), checks reachability/opt-out, optionally sends a paid probe and schedules `paid_probe_timeout` (`+paid_probe_timeout_sec`, preserving `pre_payment_confirmed`), and calls `start_post_payment_reading` (`DelayedFlowUseCase`).
  - **30m crisis check-in (`30s` poll, `60s` lease):** skips opted-out or unreachable users (`skipped_unreachable`), checks `messaging-gateway` reachability, and sends a warm care check-in message (0 credits) (`CrisisCheckInUseCase`).
- **HTTP clients, providers & fakes (`adapters/clients/`, `adapters/providers/`):** `HttpMessagingGatewayClient` (reads `error.message` with `data.failure_reason` fallback), `HttpVoiceSpeechClient`, `HttpOrdersClient` (including `GET /v1/users/{user_id}/balance-history`; parses `service_order_id` and legacy `ledger_entry_id` on direct spend), `HttpMediaClient`, `HttpAstrologyClient`, `HttpLlmClient` (normalizing `inputs` to `[{role, content}]`, sending `X-Trace-Id`/`X-Turn-Id`, mapping `result_text`/`result_json`, and raising `LlmError`), `LlmScriptureAdapter`, and deterministic fakes (`Fake*`, `FakeScriptureAdapter`, `InMemoryBrainUnitOfWork`, `InMemoryConfigRepository`).
- **Multi-flow engines & persona guardrails (`domain/flows/`, `domain/persona_guardrails.py`, `application/shadow_trial_runner.py`, `adapters/db/repositories.py`):**
  - **Flow routing (`ProcessTurnUseCase`):** resolves and persists `conversation_states.active_flow` on every turn using `default_flow`, `tester_flow_overrides`, and `user.flow_override` (`D-025`).
  - **Legacy pre-checks, side-talk & Mind Pass (`domain/flows/legacy_flow.py`):** runs static side-talk rules (`privacy`, `refund`, `bargaining`, `ai_identity`, `referral`, `not_now`) and Mind Pass *before* `evaluate_legacy_prechecks` so angry/human-help messages are never bypassed; prefetches `has_paid_credits` via `orders-payments` `GET /v1/users/{user_id}/balance-history` outside the turn UoW for eligible `legacy` turns (replacing invalid `"paid_probe"` per `D-063`); `llm` (`task_type="chat"`, `PromptKey.PROBING_COMPANION`) companion fallback for unmatched small talk in `probing` without a confirmed profile; Mind Pass empathy prefixing (including non-side-talk `BIRTH_COLLECTION` replies), inline fact extraction (`name`, `self_role`) persisted to `user_long_term_memories` (`<=14` facts), and 6h-cooldown `angry_human_request` warning alerts updating `last_angry_alert_at` (with warm acknowledgement regardless of `profile_is_confirmed`); `resend_payment_link` pre-check executes `orders-payments` catalog/payment calls *outside* the turn `FOR UPDATE` UoW, preserves `live_sheet_json["pending_payment_pack_id"]` when recorded by `ReadingOrchestrator`, carries language-switch `interactive_buttons`, and returns an actual link or an honest retry message.
  - **Conversational v2 (`domain/flows/conv_v2_flow.py`):** strictly post-consent and pre-`has_received_free_overview`; renders `PromptKey.CONV_V2_AGENT` from `domain/prompts/` (`task_type="live_agent"`, `structured_json`, `CONV_V2_OUTPUT_SCHEMA`), validates extracted fields via `verify_extracted_fields`, creates a `self` (or extracted-relationship) profile when `active_profile_id` is absent and persists all 6 verified birth fields (`display_name`, `relationship`, `birth_date`, `birth_time`, `raw_birthplace` clearing stale coordinates when changed, `time_accuracy` canonicalized to `"Exact"`/`"Approximate"` matching `astrology-kundli.yaml`), sets `skip_readback` (`should_skip_readback_on_estimate`), resolves missing coordinates via `astrology-kundli` `POST /v1/locations/resolve` and gates confirmation / `PROBING` transition on non-null `latitude`/`longitude` (`D-063`), sets `stop_reason` (`evaluate_conv_v2_stop_condition`, with defensive `_safe_int` coercion) and advances confirmed `BIRTH_COLLECTION` turns to `PROBING` in `live_sheet_json`, emits a `conv_v2_llm_error` warning alert on failure, and automatically falls back to `legacy` while preserving existing `birth_profiles`.
  - **Agent Trial / Shadow (`domain/flows/agent_trial_flow.py`, `domain/persona_guardrails.py`, `application/shadow_trial_runner.py`):** supports `agent_trial_mode` values `off` / `shadow` / `live` / `lead`. Runs *outside* the turn DB `UnitOfWork` (including `get_catalog_offers` price fetching, reusing any resend catalog fetch in the same turn), skipping `FlowStage.PROBING` turns and turns already handled by `conv_v2` (no double `live_agent` call). Forwards `recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`, and `mind_pass_fallback_text` into `ShadowTrialRunner.run(...)`; renders `PromptKey.SHADOW_LIVE_AGENT` and `PromptKey.SHADOW_QUALITY_JUDGE` from `domain/prompts/` (`task_type="live_agent"` + `quality_judge`, `structured_json`, `LIVE_AGENT_OUTPUT_SCHEMA` and `QUALITY_JUDGE_OUTPUT_SCHEMA`); records `estimated_cost_usd_micros`; evaluates `persona_guardrails.evaluate_draft`; resolves outcome via `resolve_agent_trial_outcome`; filters actions to `_SAFE_ACTION_TYPES` (logging warnings for unknown or unapplied actions; `ProcessTurnUseCase` persists `save_memory_fact` via `merge_memory_facts` with dedup + 14-fact cap); updates persisted `chat_messages.content_text`/`token_estimate` and `interactive["body_text"]` when `live`/`lead` replaces the reply; emits `shadow_trial_llm_error` warning alerts on LLM errors; and persists comparison rows into `shadow_trial_logs` (`shd_*`) in a separate short UoW via `SqlAlchemyShadowTrialLogRepository`.
- **Docker Compose wiring (`docker-compose.yml`):** defines `conversation-brain` (`:8004`, `db_brain`, `ENABLE_WORKERS=true`, matching `BrainSettings` env var names, `/readyz` healthcheck, `depends_on` Postgres and upstream services).
- **Probes, logging & architecture gates:** `/healthz`, `/readyz` (`SELECT 1` on `db_brain`), `structlog` JSON logs omitting raw phone numbers, display names, UTRs, and message text at `INFO`, and `import-linter` contracts protecting `conversation_brain.domain` and `conversation_brain.application`.

## Endpoints

- **Internal** `/v1/...` routes require `X-Internal-Api-Key` (`401` if missing/invalid) and `X-Caller-Service` (`403` if missing/blank). `delivery-status` additionally requires `X-Caller-Service: messaging-gateway` (`403` otherwise); `payment-confirmed` and `credits-released` additionally require `X-Caller-Service: orders-payments` (`403` otherwise).
- **Admin** `/v1/admin/...` routes use `shared.auth.verify_admin_api_key`, requiring `X-Admin-Api-Key` (`401` if missing/invalid) and `X-Operator-Id` (`403` if missing/blank). Keys are read directly from `os.environ` by `shared.auth`.
- `X-Trace-Id` is optional (generated when omitted on admin routes; overrides `signal.trace_id` on `/v1/turns` and `/v1/callbacks/*`). All responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`).

| Method & Path | Auth | Request / Notes |
| :--- | :--- | :--- |
| `POST /v1/turns` | Internal | `SignalEnvelope` (`TurnReceivedSignal`). Returns `200` with `status: "Success" \| "Duplicate Turn"` and `data: {turn_id, disposition: "queued" \| "crisis_bypassed" \| "deduplicated"}`. Returns `401`/`403` on auth failure and `422` (without raw input PII) on invalid payload. |
| `POST /v1/callbacks/delivery-status` | Internal (`messaging-gateway` only) | `SignalEnvelope` (`DeliveryUpdatedSignal`). Deduplicates by `event_id`; returns `200 {event_id, outcome}`, `401`/`403`, or `422`. |
| `POST /v1/callbacks/payment-confirmed` | Internal (`orders-payments` only) | `SignalEnvelope` (`PaymentConfirmedSignal`). Deduplicates by `event_id`, checks reachability, confirms payment, schedules `post_payment_settle`. Returns `200 {event_id, outcome}`, `401`/`403`, `404` (unknown user), or `422`. |
| `POST /v1/callbacks/credits-released` | Internal (`orders-payments` only) | `SignalEnvelope` (`CreditsReleasedSignal`). Deduplicates by `event_id`, suppresses duplicate `caller_release` and `timeout_auto_release` notices recorded in `notified_released_holds`, records `hold_id` on `timeout_auto_release` (`D-056`, `D-057`), checks reachability. Returns `200 {event_id, outcome}`, `401`/`403`, `404` (unknown user), or `422`. |
| `POST /v1/admin/users/{user_id}/resume` | Admin | Clears `abuse_paused`, `abuse_strike_count=0`, and `is_underage_blocked`. Returns `200 {user_id, abuse_paused, is_underage_blocked}` or `404`. |
| `PATCH /v1/admin/users/{user_id}/routing` | Admin | Body `{tester_group?, flow_override?}` (`legacy` \| `conv_v2` \| `agent_trial` \| `null`). Returns `200 {user_id, tester_group, flow_override}`, `404`, or `422`. |
| `DELETE /v1/admin/users/{user_id}` | Admin | Cascades `db_brain` user deletion + best-effort `media-storage` batch delete of user-private `audio_media_id`s only. Returns `200 {user_id, media_deleted_count}` or `404`. |
| `GET /v1/admin/config` | Admin | Returns active merged `service_config` values (defaults + DB overrides). |
| `PATCH /v1/admin/config` | Admin | Validates partial config patch (`422` on unknown key, invalid type/enum/bound), persists to `service_config`, and immediately invalidates the 30s cache. |
| `GET /v1/admin/metrics` | Admin | Returns `{turn_queue: {<status>: <count>}, crisis_checkin_jobs: {<status>: <count>}, shadow_trial_logs: {<trial_mode>: <count>}}`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_brain` (`200 {"status": "ready"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`BrainSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain` | Async Postgres DSN for `db_brain` (also read by `alembic/env.py`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*` endpoints (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `MESSAGING_GATEWAY_URL` | `http://messaging-gateway:8001` | Base URL for `HttpMessagingGatewayClient` |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Base URL for `HttpVoiceSpeechClient` (`POST /v1/tts`, `185s` timeout) |
| `LLM_SERVICE_URL` | `http://llm:8003` | Base URL for `HttpLlmClient` (`POST /v1/generate`, `130s` timeout: compaction, follow-up classifier/chat, `free_reading`, `paid_reading`, `SAAR`, `scripture_remedy_enrichment`, `live_agent`, `quality_judge`) |
| `ASTROLOGY_KUNDLI_URL` | `http://astrology-kundli:8005` | Base URL for `HttpAstrologyClient` (`25s` timeout: `/v1/locations/resolve`, `POST/GET /v1/kundlis`, `/v1/kundlis/{id}/transits`, `/v1/kundlis/{id}/chart-image`) |
| `ORDERS_PAYMENTS_URL` | `http://orders-payments:8006` | Base URL for `HttpOrdersClient` (`/v1/users/{user_id}/balance-history`, `/v1/entitlements/check`, `/v1/credits/spend`, `/v1/holds`, heartbeat/commit/release, `/v1/catalog/offers`, `/v1/payments/start`, `/v1/manual-claims`) |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Base URL for `HttpMediaClient` (`GET /v1/media/{id}`, `POST /v1/media/batch-delete`) |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Configured on `BrainSettings` |
| `ENABLE_WORKERS` | `false` | Set `ENABLE_WORKERS=true` when running the service so background loops start on boot |
| `BRAIN_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_brain_test_*` DB; refuses live `db_brain` unless `ALLOW_LIVE_DB_BRAIN_TESTS=1`) |

Runtime configuration defaults live in `settings.py` (`DEFAULT_RUNTIME_CONFIG`) and are seeded idempotently into `service_config` on startup via `RuntimeConfigStore` (30s in-memory cache).

## Migrate

Requires PostgreSQL 18 with `db_brain` created (e.g., `docker compose up -d postgres`).

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
  uv run --directory services/conversation-brain alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local `uvicorn` & Docker Image)

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
ENABLE_WORKERS=true \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
MESSAGING_GATEWAY_URL=http://localhost:8001 \
VOICE_SPEECH_URL=http://localhost:8002 \
LLM_SERVICE_URL=http://localhost:8003 \
ASTROLOGY_KUNDLI_URL=http://localhost:8005 \
ORDERS_PAYMENTS_URL=http://localhost:8006 \
MEDIA_STORAGE_URL=http://localhost:8007 \
  uv run uvicorn --factory conversation_brain.main:create_app --host 0.0.0.0 --port 8004
```

`services/conversation-brain/Dockerfile` runs `alembic upgrade head` before starting `uvicorn` on port `8004` (wired into `docker-compose.yml` with `ENABLE_WORKERS=true`; pass `-e ENABLE_WORKERS=true` when running the image standalone).

## Test & Lint

Run from the monorepo root:

```bash
# Unit & contract tests with >=80% coverage gate on domain/ and application/
uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v \
  --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80

# Postgres 18 integration tests (requires Postgres 18 reachable on port 5433; uses isolated db_brain_test_* DB)
uv run pytest services/conversation-brain/tests/integration -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
