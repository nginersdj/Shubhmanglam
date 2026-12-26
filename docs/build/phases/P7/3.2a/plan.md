# Task 3.2a — Implementation Plan (`conversation-brain` Birth Collection, Family Profiles, Language, Chart Reuse & Compaction)

**Phase:** P7 (`conversation-brain` Part 2: Birth, Probing, Readings & Hold Orchestrator)
**Task:** `3.2a`
**Requirements:** `REQ-CONV-010`, `REQ-CONV-011`, `REQ-CONV-012`, `REQ-CONV-014`, `REQ-CONV-022`, `REQ-CONV-025`
**Acceptance Tests:** `conversation-brain#7`, `conversation-brain#8`, `conversation-brain#12`, `conversation-brain#14`, `conversation-brain#16`
**Decisions:** `D-006`, `D-008`, `D-009`, `D-011`, `D-012`, `D-019`, `D-022`, `D-023`, `D-025`, `D-044`

---

## 1. Files to Create or Change (by Layer)

### Domain Layer (`services/conversation-brain/src/conversation_brain/domain/` — pure Python, zero I/O)
- **`entities.py`** *(edit)*: Add `CompactedSummary` dataclass (matching `compacted_summaries` table with `csum_*` ID and `compacted_through_message_id`).
- **`birth_rules.py`** *(edit)*: Extend existing age-guard module with pure birth-collection and uncertainty rules:
  - Configurable `BirthUncertaintyDefaults` dataclass (parsed from `service_config.birth_uncertainty_defaults` per `D-023`).
  - Partial DOB extraction & multi-turn stitching (`partial_dob_json`), daypart/unknown time midpoint mapping (`time_accuracy="Approximate"`), month+year (`day=15`) and year-only (`07-01`) estimates (`birth_date_is_estimated=True`).
  - WhatsApp in-chat interactive form (`interactive_reply`) birth payload parsing and DOB bounds validation (`>= 1900-01-01`, not in the future).
  - Read-back summary formatter (never exposing `boundary_caution`), Fix/Confirm detection, and auto-confirm check (`readback_count >= auto_confirm_readback_count`).
  - Family relationship detection (`spouse`, `daughter`, `son`, `child`, `parent`, `sibling`, `partner`, `other`) and post-confirm edit intent detection.
- **`language_rules.py`** *(new)*: Pure language detection (`hinglish`, `english`, `hindi` Devanagari), explicit language-switch request detection, interactive switch-button reply detection, and `evaluate_language_turn(...)` implementing the 2-consecutive non-Hinglish streak + lock rules (`REQ-CONV-022`).
- **`compaction_rules.py`** *(new)*: Pure token estimation, `>= 60%` context-window trigger check (`context_compaction_threshold_pct`), recency-weighted split selection (preserving recent turns uncompacted while selecting oldest messages for summarization), and `merge_long_term_memory(...)` capping `facts_json` strictly at `<= 14` deduplicated facts (`REQ-CONV-014`).
- **`errors.py`** *(edit if needed)*: Add any typed downstream dependency error subclasses (e.g., `DownstreamServiceError`) if not already present.

### Ports Layer (`services/conversation-brain/src/conversation_brain/ports/`)
- **`repositories.py`** *(edit)*:
  - Add `BirthProfileRepository` protocol (`get_by_id`, `list_for_user`, `create`, `save`).
  - Add `CompactedSummaryRepository` protocol (`create`, `list_for_user`).
  - Extend `ChatMessageRepository` with `list_uncompacted_for_user(user_id)` and `mark_compacted(message_ids)`.
  - Extend `UserMemoryRepository` with `save(memory)`.
  - Expose `profiles` and `compacted_summaries` properties on `BrainUnitOfWork`.
- **`clients.py`** *(edit)*:
  - Add typed result dataclasses (`LocationCandidate`, `LocationResolveResult`, `KundliResult`, `ChartImageResult`, `MediaInfoResult`, `EntitlementCheckResult`, `SpendCreditsResult`, `ReserveHoldResult`).
  - Add `AstrologyClient` protocol (`resolve_location`, `get_or_create_chart`, `get_chart`, `get_transits`, `generate_or_get_chart_image`).
  - Extend `MediaClient` protocol with `check_media_info(media_id, *, trace_id=None) -> MediaInfoResult`.
  - Extend `OrdersClient` protocol with `check_entitlement(...)`, `spend_credits(...)`, and `reserve_hold(...)`.

### Application Layer (`services/conversation-brain/src/conversation_brain/application/`)
- **`birth_collection_service.py`** *(new)*: Cohesive helper/use-case orchestrating:
  - Birth-detail collection, partial DOB stitching, WhatsApp in-chat form parsing, and `<18` / `<12` age-guard integration.
  - India birthplace disambiguation via `AstrologyClient.resolve_location` (max `2` attempts → top match; `422` asks for Indian city/district with 0 credits).
  - Read-back & auto-confirm (`readback_count >= 2`) → `POST /v1/kundlis` + best-effort `POST /v1/kundlis/{id}/chart-image` → save `kundli_id`, `chart_media_id`, `boundary_caution` (logged internally only) → advance to `probing`.
  - Post-confirm birth edit flow (`D-022`): `entitlements/check(post_confirm_edit)` → precautionary notice if `credits_required > 0` → on Confirm, call `POST /v1/kundlis` **first**, then `POST /v1/credits/spend` (`X-Idempotency-Key: spend:edit:<turn_id>`) and update `birth_profiles`; never spend credits if `POST /v1/kundlis` fails.
  - Multi-person family profile creation (0 credits during collection, `active_profile_id` switch) and inline atomic `profile_unlock_and_reading` hold check/reservation (`profile_already_unlocked=True` routes to `deep_question`).
- **`chart_reuse_service.py`** *(new)*: Handles chart image requests (`REQ-CONV-025`): calls `MediaClient.check_media_info(chart_media_id)`; reuses active `med_*` directly, or regenerates once via `AstrologyClient.generate_or_get_chart_image(kundli_id, force_regenerate=True)` when `404`/`410`, persists new `chart_media_id`, and degrades gracefully on `502`/`503` with Ops alert.
- **`compaction_service.py`** *(new)*: Runs `compaction_rules.py` on uncompacted `chat_messages`; at `>= 60%` calls `LlmClient.generate(task_type="context_empathy", expected_output_format="plain_text")`, persists `compacted_summaries` (`csum_*`) and marks oldest messages `is_compacted=True`; gracefully degrades on LLM failure without crashing the turn. Also updates `user_long_term_memories` (`<= 14` facts).
- **`process_turn_use_case.py`** *(edit)*: Wire `astrology_client`, `orders_client`, `media_client` (optional/injected with defaults) into `ProcessTurnUseCase`; after priority gates & consent pass:
  1. Run smart language detection (`language_rules.py`) and attach switch button when `non_hinglish_streak >= language_auto_switch_streak`.
  2. Handle active side-flows in `3.2a` scope: pending precautionary confirmation for post-confirm edit, chart image resend request, and context compaction check.
  3. Delegate `birth_collection`, `city_disambiguation`, post-confirm edit, and family-profile collection/unlock-reading handoff to `BirthCollectionService`.
  4. Persist inbound/outbound `chat_messages` and emit PII-safe `structlog` `INFO` logs (`trace_id`, `turn_id`, `user_id`, `stage`, `status` — never raw `channel_user_id`, `display_name`, or message text).

### Adapters & Composition Root (`services/conversation-brain/src/conversation_brain/adapters/`, `bootstrap.py`)
- **`adapters/db/repositories.py`** *(edit)*: Implement `SqlAlchemyBirthProfileRepository`, `SqlAlchemyCompactedSummaryRepository`, `list_uncompacted_for_user` / `mark_compacted` on `SqlAlchemyChatMessageRepository`, and `save` on `SqlAlchemyUserMemoryRepository`.
- **`adapters/db/uow.py`** *(edit)*: Wire `profiles` and `compacted_summaries` repositories into `SqlAlchemyBrainUnitOfWork`.
- **`adapters/clients/astrology_client.py`** *(new)*: `HttpAstrologyClient` calling `POST /v1/locations/resolve`, `POST /v1/kundlis`, `GET /v1/kundlis/{id}`, `GET /v1/kundlis/{id}/transits`, `POST /v1/kundlis/{id}/chart-image` via `SharedHttpClient` (strictly zero PII in request payloads).
- **`adapters/clients/media_client.py`** *(edit)*: Implement `check_media_info(media_id, *, trace_id=None)` calling `GET /v1/media/{media_id}` and handling `200`, `404`, `410`, `503`.
- **`adapters/clients/orders_client.py`** *(edit)*: Implement `check_entitlement(...)`, `spend_credits(...)`, and `reserve_hold(...)` calling `POST /v1/entitlements/check`, `POST /v1/credits/spend`, and `POST /v1/holds`.
- **`adapters/clients/llm_client.py`** *(new)*: `HttpLlmClient` implementing `LlmClient.generate(...)` for `POST /v1/generate` (wired in `bootstrap.py` so `ProcessTurnUseCase` has a real HTTP adapter when running standalone).
- **`adapters/clients/fakes.py`** *(edit)*: Add `FakeAstrologyClient`, `FakeLlmClient`, and extend `FakeMediaClient` (`check_media_info`) and `FakeOrdersClient` (`check_entitlement`, `spend_credits`, `reserve_hold`) for deterministic unit/integration tests.
- **`bootstrap.py`** *(edit)*: Instantiate and inject `HttpAstrologyClient`, `HttpLlmClient`, `orders_client`, and `media_client` into `ProcessTurnUseCase` and `BrainContainer`.

---

## 2. Contracts, Tables & Migrations Involved

- **External/Peer OpenAPI Contracts Consumed:**
  - `docs/tech/contracts/api/astrology-kundli.yaml` (`POST /v1/locations/resolve`, `POST /v1/kundlis`, `POST /v1/kundlis/{id}/chart-image`)
  - `docs/tech/contracts/api/media-storage.yaml` (`GET /v1/media/{media_id}`)
  - `docs/tech/contracts/api/orders-payments.yaml` (`POST /v1/entitlements/check`, `POST /v1/credits/spend`, `POST /v1/holds`)
  - `docs/tech/contracts/api/llm.yaml` (`POST /v1/generate` with `task_type="context_empathy"`)
- **Database Tables (`db_brain`):** `user_accounts`, `birth_profiles`, `conversation_states`, `chat_messages`, `compacted_summaries`, `user_long_term_memories`, `service_config`.
- **Migrations:** **None required.** All tables, indexes, and widened `VARCHAR(48)` columns (`D-044`) already exist in `0001_initial_brain_schema.py`.

---

## 3. Order of Work

1. **Domain rules (pure):** Extend `entities.py`, `birth_rules.py`, and create `language_rules.py` and `compaction_rules.py`.
2. **Ports:** Extend `ports/repositories.py` and `ports/clients.py` with the new repository and client protocols/DTOs.
3. **DB & HTTP Adapters:** Implement `BirthProfileRepository`, `CompactedSummaryRepository`, `ChatMessageRepository`/`UserMemoryRepository` additions, `HttpAstrologyClient`, `HttpLlmClient`, `HttpMediaClient.check_media_info`, `HttpOrdersClient` entitlement/spend/hold methods, and update `fakes.py`.
4. **Application Services & Turn Pipeline:** Implement `BirthCollectionService`, `ChartReuseService`, `CompactionService`, and wire them into `ProcessTurnUseCase` and `bootstrap.py`.
5. **Verification:** Run locked unit, contract, and Postgres integration tests via `test-runner`, plus `make lint` (`ruff`, `mypy --strict`, `import-linter`) and `>=80%` coverage check.

---

## 4. Open Questions

None — all requirements, defaults, and cross-service contracts are settled by `D-001`–`D-049`.

---

## 5. Deliberately Not Being Done in `3.2a`

- Full probing loop, `ReadingOrchestrator` (60s hold heartbeat, 8-part paid reading + `SAAR`, in-context follow-up classifier, `ScriptureKnowledgePort` / `LlmScriptureAdapter`, grief/body/minor overrides) → **Task `3.2b`**.
- Voice script splitter (`<=4,000` chars), parallel TTS & text fallback, paywall anti-spam cadence (`3/day`, `6h` gap) + UTR side-flow, `/v1/callbacks/*` endpoints, and `delayed_flow_jobs` (`90s`/`120s`) worker → **Task `3.2c`**.
- Conversational v2, Agent Trial (`Shadow`/`Live`/`Lead`), and Legacy Stage 6 Mind Pass → **Task `3.3` (P8)**.
- No new dependencies, no changes outside `services/conversation-brain/`, and no new Alembic migrations.
