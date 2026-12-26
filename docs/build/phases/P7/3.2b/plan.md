# Task 3.2b — Implementation Plan (`conversation-brain` Probing, Reading & Hold Lifecycle Orchestrator)

**Phase:** P7 (`conversation-brain` Part 2: Birth, Probing, Readings & Hold Orchestrator)
**Requirements:** `REQ-CONV-016`, `REQ-CONV-017`, `REQ-CONV-019`
**Acceptance Tests:** `conversation-brain#9`, `conversation-brain#10`, `conversation-brain#18`
**Depends on:** `3.2a`

---

## 1. Files to Create or Change (by Layer)

### Domain Layer (`services/conversation-brain/src/conversation_brain/domain/` — pure Python, zero I/O)
- **Create `probing_rules.py`**:
  - Pure probing state parser/updater (`ProbingState`, probe count, asked questions, worry, topic).
  - Stop-condition evaluator: stops when `probe_count >= max_free_probes` (default 2, max 3), or when user message is hurried/already detailed; selects next focused probing question otherwise.
  - Repeat-last-reading intent detector and precautionary confirmation parser (Confirm vs Cancel from button `interactive_reply` or text).
- **Create `reading_rules.py`**:
  - Special content override rules (`detect_reading_overrides`):
    - `is_under_12=True` → child-safe override stripping marriage/career/money topics and enforcing `include_marriage_windows=False`.
    - Grief/bereavement keyword/topic detector → compassionate grief tone override.
    - Body/weight concern detector → sensitive body/weight focus override.
  - Reading prompt builders for `free_reading`, `paid_reading` (8-part structure), `SAAR` bulleted summary, `context_empathy` follow-up classifier (`output_schema`), and `chat` 0-credit follow-up answer.
  - `fetched_chart_context_json` builder/updater (`kundli_id`, `topic`, `chart_facts_summary`, `reading_summary`, `free_followups_used`) and `last_reading_cache_json` builder.
  - Multi-part reading splitter for text parts (8 parts / overview 2–3 messages, preserving Part 1 + Part 2+ + `SAAR` ordering; note: voice `<=4,000` char `script_splitter.py` & TTS-to-text fallback remain in `3.2c`).
- **Update `errors.py`**:
  - Add `LlmError(BrainError)` carrying `http_status` and `domain_status` for all 7 `llm.yaml` statuses (`Invalid Input / Limit Exceeded`, `Refused / Blocked by Provider`, `Budget Exceeded`, `Formatting Error`, `Service Disabled`, `All Providers Failed`).
  - Add `AstrologyNotFoundError(AstrologyError)` (404) so `ReadingOrchestrator` cleanly distinguishes `404 Not Found` (silent re-create) from `429`/`503` (release hold + apologize).

### Ports Layer (`services/conversation-brain/src/conversation_brain/ports/`)
- **Create `providers.py`**:
  - `ScriptureEnrichment` dataclass (`remedies`, `scripture_notes`, `raw_json`) and `ScriptureKnowledgePort` Protocol (`enrich_remedies(topic, chart_summary, language, constraints) -> ScriptureEnrichment | None`).
- **Update `clients.py`**:
  - Add `TransitsResult` dataclass and `get_chart(kundli_id, ...)` + `get_transits(kundli_id, include_marriage_windows=True, ...)` to `AstrologyClient`.
  - Add `HeartbeatHoldResult` dataclass and `heartbeat_hold(hold_id, ...)` to `OrdersClient`.
  - Update `LlmClient.generate` typing to accept `inputs: list[dict[str, str]] | dict[str, Any]` (preserving backwards compatibility with 3.2a `CompactionService` locked tests) and optional `trace_id`, `turn_id`, `allow_response_caching`, `source_tag`.
- **Update `repositories.py`**:
  - Add `NotifiedReleasedHoldRepository` Protocol (`insert_if_absent(hold_id, notified_at)`, `exists(hold_id)`) and expose `notified_released_holds` on `BrainUnitOfWork`.
  - Add `renew_lease(turn_id, locked_until)` on `TurnQueueRepository` for 60s heartbeat lease extension (`120s` lease).

### Adapters Layer (`services/conversation-brain/src/conversation_brain/adapters/`)
- **Create `providers/__init__.py`, `providers/llm_scripture_adapter.py`, `providers/fake_scripture_adapter.py`**:
  - `LlmScriptureAdapter` implementing `ScriptureKnowledgePort` via `LlmClient.generate(task_type="scripture_remedy_enrichment", expected_output_format="structured_json")`, returning `None` on any error without raising.
  - `FakeScriptureAdapter` deterministic test double (configurable result or failure).
- **Update `clients/orders_client.py`**:
  - Implement `heartbeat_hold(hold_id, ...)` calling `POST /v1/holds/{hold_id}/heartbeat`, mapping `404` → `OrdersPermanentError("Hold Expired / Not Found")`, `503` → `OrdersTransientError`.
- **Update `clients/astrology_client.py`**:
  - Implement `get_chart(kundli_id, ...)` (`GET /v1/kundlis/{kundli_id}`) and `get_transits(kundli_id, include_marriage_windows=True, ...)` (`GET /v1/kundlis/{kundli_id}/transits?include_marriage_windows=...`), mapping `404` → `AstrologyNotFoundError`, `429`/`503` → `AstrologyError`.
- **Update `clients/llm_client.py`**:
  - Align `HttpLlmClient.generate` with `llm.yaml`: normalize `inputs` into `[{role, content}]` array, send `X-Trace-Id` / `X-Turn-Id` headers, parse `data.result_text` / `data.result_json` (with fallback to `text`/`structured_output` keys for compatibility), and raise typed `LlmError` for `422`, `429`, `502`, `503`.
- **Update `clients/fakes.py`**:
  - Extend `FakeOrdersClient` (`heartbeat_hold`, configurable failure/expiry sequences), `FakeAstrologyClient` (`get_chart`, `get_transits`, `Not Found` simulation), and `FakeLlmClient` (task-type/sequence responses, error injection, call recording).
- **Update `db/repositories.py` & `db/uow.py`**:
  - Implement `SqlAlchemyNotifiedReleasedHoldRepository` (using existing `NotifiedReleasedHoldModel` table) and wire `notified_released_holds` on `SqlAlchemyBrainUnitOfWork`.
  - Implement `TurnQueueRepository.renew_lease` (updates `turn_queue_items.locked_until` and `conversation_states.active_turn_locked_until`).

### Application Layer (`services/conversation-brain/src/conversation_brain/application/`)
- **Create `reading_orchestrator.py`**:
  - `ReadingOrchestrator`:
    1. **In-context follow-up classifier (`D-022`)**: checks `free_followups_used < max_free_followups_per_reading` (0 = unlimited), calls `llm(context_empathy, structured_json)`, answers free via `llm(chat)` and increments `free_followups_used` when `is_in_context_followup=True`.
    2. **Entitlement check & precautionary notice (`D-014`)**: calls `orders.check_entitlement`; handles `eligible=False` cleanly without holding/generating; for non-`initial_overview` unconfirmed requests, persists `pending_precautionary_json`, transitions to `awaiting_precautionary_confirm`, sends Confirm/Cancel prompt, returns with 0 hold.
    3. **Reserve hold & 60s heartbeat (`D-014`, `D-025`)**: calls `orders.reserve_hold(idempotency_key=f"hold:{turn_id}")`; handles `409 Insufficient Credits`, `409 Hold Already Active`, `503`/`400`; persists `active_hold_id` & `active_turn_is_paid`; spawns background heartbeat task every `hold_heartbeat_interval_sec` (default 60s) calling `heartbeat_hold` + extending `turn_queue_items.locked_until` (+120s), enforcing `hold_max_ceiling_sec` (900s) and aborting if heartbeat returns `404` or ceiling exceeded.
    4. **Chart, transits, scripture & LLM generation (`D-023`)**: `get_chart` (silent `POST /v1/kundlis` re-create on `404` + persist new `kundli_id`), `get_transits(include_marriage_windows=not is_under_12)`, `scripture_port.enrich_remedies` (non-fatal), content overrides (`is_under_12`, grief, body/weight), `llm(free_reading | paid_reading)` with 1 force-compaction retry on `422 Invalid Input / Limit Exceeded`, plus non-fatal `SAAR` generation for paid readings (`warning` alert on failure).
    5. **Verify `suppress_delivery` (`D-018`) & hold liveness**: re-reads `conversation_states.suppress_delivery` from DB before sending; if `True`, aborts all delivery cleanly with 0 outbound messages and 0 `commit_hold`.
    6. **Delivery & Commit/Release (`D-023`, `D-025`)**:
       - `initial_overview`: best-effort chart image first (`msg:<turn_id>:chart:a1`); failure logs warning and still sends Part 1.
       - Part 1 (`msg:<turn_id>:p1:a1`):
         - `Accepted` → commit (`commit:<turn_id>`, 2 immediate retries then `hold_settlement_outbox`), update `has_received_free_overview`, cache `last_reading_cache_json`, reset `fetched_chart_context_json` (`free_followups_used=0`), deliver Part 2+ & `SAAR` (up to 2 retries on `Failed` with `msg:<turn_id>:p<part>:a<attempt>`, then text fallback + Ops alert if text fails).
         - `Uncertain` → optimistic commit (outbox-backed) + Ops alert (`category="uncertain_delivery_committed"`), never resend Part 1, deliver Part 2+ & `SAAR` best-effort.
         - `Failed` → insert `hold_id` into `notified_released_holds` **before** `release_hold(release:<turn_id>, reason="caller_release")` (outbox-backed), send warm apology.
         - `Window Closed` → `release_hold(release:<turn_id>, reason="caller_release")` (outbox-backed), **no** `notified_released_holds` insert, no apology.
       - Pre-send failure (`llm`/`astrology` error) → `release_hold` (outbox-backed), warm apology, Ops alert.
    7. **Cleanup (`finally`)**: cancel heartbeat task, clear `active_hold_id`, `active_turn_is_paid`.
- **Update `process_turn_use_case.py`**:
  - Wire `ReadingOrchestrator`, durable `probing` stage handling (0 credits held, probe count & stop conditions), repeat-last-reading shortcut (0 credits), `awaiting_precautionary_confirm` Confirm/Cancel handling, and `post_overview` routing into `ReadingOrchestrator`.
- **Update `bootstrap.py`**:
  - Wire `LlmScriptureAdapter` (and optional `scripture_port` injection parameter in `build_container`) and pass `scripture_port` / `ReadingOrchestrator` into `ProcessTurnUseCase`.

---

## 2. Contracts, Tables & Migrations Involved

- **External Contracts Consumed:**
  - `docs/tech/contracts/api/orders-payments.yaml`: `POST /v1/entitlements/check`, `POST /v1/holds`, `POST /v1/holds/{hold_id}/heartbeat`, `POST /v1/holds/{hold_id}/commit`, `POST /v1/holds/{hold_id}/release`.
  - `docs/tech/contracts/api/astrology-kundli.yaml`: `GET /v1/kundlis/{kundli_id}`, `POST /v1/kundlis` (silent re-create on 404), `GET /v1/kundlis/{kundli_id}/transits`.
  - `docs/tech/contracts/api/llm.yaml`: `POST /v1/generate` (`chat`, `context_empathy`, `free_reading`, `paid_reading`, `scripture_remedy_enrichment`).
  - `docs/tech/contracts/api/messaging-gateway.yaml`: `POST /v1/messages`.
- **Database Tables (`db_brain`):**
  - Existing tables only (`conversation_states`, `birth_profiles`, `turn_queue_items`, `chat_messages`, `hold_settlement_outbox`, `notified_released_holds`, `service_config`). **No new Alembic migration required** — all columns and `notified_released_holds` were created in `0001_initial_brain_schema.py`.

---

## 3. Order of Work

1. Domain rules & errors (`probing_rules.py`, `reading_rules.py`, `errors.py`).
2. Ports & providers (`ports/providers.py`, `ports/clients.py`, `ports/repositories.py`, `adapters/providers/*`).
3. HTTP clients & DB repositories (`orders_client.py`, `astrology_client.py`, `llm_client.py`, `fakes.py`, `db/repositories.py`, `db/uow.py`).
4. `ReadingOrchestrator` + `ProcessTurnUseCase` + `bootstrap.py` wiring.
5. Verify all unit, contract, and Postgres integration tests (`3.2b#1`–`3.2b#16`) plus full `conversation-brain` regression suite and `make lint`.

---

## 4. Open Questions

None — all probing, follow-up cap, precautionary notice, hold heartbeat/ceiling, chart-first delivery, `suppress_delivery`, `notified_released_holds`, and outbox dead-lettering rules are settled in `D-014`, `D-018`, `D-022`, `D-023`, and `D-025`.

---

## 5. Deliberately Not Being Done in `3.2b`

- Voice script splitting (`domain/script_splitter.py`, `<=4,000` chars) and parallel `voice-speech` `POST /v1/tts` with 180s TTS-to-text fallback → **Task `3.2c`**.
- Paywall anti-spam cadence (`paywall_rules.py`, 3/day, 6h gap, `GET /v1/catalog/offers`, `POST /v1/payments/start`) and Manual UPI UTR side-flow → **Task `3.2c`**.
- Inbound callbacks (`/v1/callbacks/payment-confirmed`, `/v1/callbacks/credits-released`, `/v1/callbacks/delivery-status`) and `delayed_flow_jobs` worker (`90s`/`120s`) → **Task `3.2c`**.
- Multi-flow engines (Legacy Mind Pass, Conversational v2, Agent Trial `Shadow`/`Live`/`Lead`) → **Phase `P8` (`3.3`)**.
