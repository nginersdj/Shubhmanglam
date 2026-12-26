# Implementation Plan — Task 3.3 (`P8`): `conversation-brain` Multi-Flow Engines (Legacy, Conv v2, Agent Trial / Shadow)

## Files to Create or Change (by Layer)

### Domain Layer (`services/conversation-brain/src/conversation_brain/domain/` — pure Python, zero I/O)
- **Create** `domain/persona_guardrails.py`
  - `evaluate_draft(draft_text, *, recent_bot_replies, allowed_prices, known_numbers) -> list[str]` checking: excessive apologies, invented astrology facts, unlisted prices, raw URLs, fear/guarantee claims, claiming to be human/AI inappropriately, repeated recent bot phrasing, invented numbers, `>70` words, and `>1` question.
  - `is_clean_draft(flags: list[str]) -> bool`.
- **Create** `domain/flows/__init__.py`
  - Exports flow routing helper `resolve_effective_flow(user_flow_override, tester_group, tester_flow_overrides, default_flow) -> str` enforcing strict precedence `user.flow_override > tester_flow_overrides[tester_group] > default_flow`.
- **Create** `domain/flows/legacy_flow.py`
  - Turn pre-checks: paid-question holding acknowledgement check, payment-link resend shortcut, 3-digit birth-year typo catch (`DD/MM/YYY`).
  - Stage 5 rule-based side-talk matcher & Pandit ji responses (`privacy`, `refund`, `bargaining`, `guarantees`, `are you AI?`, `referral`, `not now`, `human request`) preserving active `FlowStage`.
  - Stage 6 Mind Pass pure helpers: `should_skip_mind_pass(turn_kind)`, `detect_emotion(text)` (`worried`, `sad`, `confused`, `annoyed`, `angry`, `hurried`, `calm`), `prepend_empathy(reply, emotion)`, `is_angry_alert_due(last_angry_alert_at, now, cooldown_hours=6)`, `merge_memory_facts(existing, new_facts, limit=14)`.
- **Create** `domain/flows/conv_v2_flow.py`
  - `is_conv_v2_eligible(consent_status, has_received_free_overview, routed_flow) -> bool` (strictly post-consent & pre-overview).
  - `verify_extracted_fields(extracted, user_text) -> dict[str, Any]` anti-hallucination verifier ensuring extracted DOB, time, and city are grounded in the user's text.
  - `should_stop_listening(probe_count, user_text, emotion, exchange_count) -> bool` (2 probes, 1 detailed `>=40`-word answer, hurried/irritated tone, or `>=3`–`4` exchanges).
  - `apply_conv_v2_update(state, profile, verified_fields, estimate_applied)` updating `live_sheet_json` and transitioning `confirmation_status` directly to `confirmed` when an estimate is applied (skipping extra read-back).
- **Create** `domain/flows/agent_trial_flow.py`
  - Trial decision dataclasses (`TrialAction`, `TrialDecision`, `TrialMode`).
  - Structured output parser/validator for `live_agent` responses (`reply_text`, `actions` 0–5 items, `reasoning_summary`, `language`, `mood`).
  - Mode resolution helpers for `off` / `shadow` / `live` / `lead` and safe action filtering.

### Application Layer (`services/conversation-brain/src/conversation_brain/application/`)
- **Create** `application/shadow_trial_runner.py`
  - `ShadowTrialRunner`: invokes `llm_client.generate(task_type="live_agent", expected_output_format="structured_json")`, validates via `domain/flows/agent_trial_flow.py` and `domain/persona_guardrails.py`, optionally invokes `quality_judge` (`structured_json`), and persists `shadow_trial_logs` via `BrainUnitOfWork`.
  - `shadow` mode: never mutates or blocks the live reply; exceptions emit warning log/alert and return safely.
  - `live` mode: adopts `live_agent` reply only when `persona_guardrails` and `quality_judge` pass; otherwise falls back to Legacy + Mind Pass.
  - `lead` mode: allows loop-break / city-pick / free-reading decisions when guardrails pass; falls back to Mind Pass safety reply on error/violation.
- **Edit** `application/process_turn_use_case.py`
  - Wire `resolve_effective_flow(...)` using `user.flow_override`, `user.tester_group`, `config["tester_flow_overrides"]`, and `config["default_flow"]`, persisting `state.active_flow`.
  - Wire `conv_v2` path for consented pre-overview turns with `verify_extracted_fields(...)`, `live_sheet_json` updates, and automatic `try/except` fallback to `legacy` preserving collected `birth_profiles` fields.
  - Wire Legacy pre-checks (3-digit year typo, payment-link resend shortcut, paid-question hold ack), Stage 5 side-talk (rule-based + `llm` `task_type="chat"` fallback preserving stage), and Stage 6 Mind Pass (skipped on probes/readings; empathy prepend, memory fact extraction capped at 14, 6h-cooldown angry alert updating `state.last_angry_alert_at`).
  - Wire `ShadowTrialRunner` hook according to `config["agent_trial_mode"]` (`off` / `shadow` / `live` / `lead`).
  - Ensure `structlog` logs include `trace_id`, `turn_id`, `user_id`, `flow`, `stage`, `status` with zero raw phone numbers or full transcripts at `INFO`.

### Infrastructure / Compose (`docker-compose.yml`)
- **Edit** `docker-compose.yml`
  - Add `conversation-brain` service (builds `services/conversation-brain/Dockerfile`, port `127.0.0.1:${CONVERSATION_BRAIN_PORT:-8004}:8004`, `db_brain` `DATABASE_URL`, internal service URLs, `depends_on: postgres (service_healthy)`, healthcheck on `http://127.0.0.1:8004/readyz`, network `shubhmanglam_net`).

### Tests (written after approval in Step 2)
- `services/conversation-brain/tests/unit/test_multi_flow_engines_unit.py` (`3.3#01`–`3.3#16`)
- `services/conversation-brain/tests/contract/test_routing_and_logging_3_3_contract.py` (`3.3#17`–`3.3#18`)
- `services/conversation-brain/tests/integration/test_multi_flow_and_container_integration.py` (`3.3#19`–`3.3#22`)

## Contracts, Tables & Migrations
- **Database migrations:** None required (`live_sheet_json`, `last_angry_alert_at`, `active_flow`, `tester_group`, `flow_override`, `user_long_term_memories`, and `shadow_trial_logs` already exist in `0001_initial_brain_schema.py`).
- **APIs / OpenAPI:** No new endpoints; uses existing `PATCH /v1/admin/users/{user_id}/routing`, `POST /v1/turns`, `/healthz`, `/readyz`.
- **Dependencies:** Zero new packages.

## Order of Work
1. Domain layer: `persona_guardrails.py`, `flows/__init__.py`, `flows/legacy_flow.py`, `flows/conv_v2_flow.py`, `flows/agent_trial_flow.py`.
2. Application layer: `shadow_trial_runner.py`, then minimal wiring in `process_turn_use_case.py`.
3. Compose wiring: add `conversation-brain` service to `docker-compose.yml`.
4. Run full `conversation-brain` unit/contract/integration suite (`#1`–`#25`), `ruff`, `mypy --strict`, `import-linter`, and coverage check (`>=80%` on `domain/` and `application/`).

## Deliberately Not Doing
- No changes to locked `P6` (`3.1a`, `3.1b`) or `P7` (`3.2a`–`3.2c-fix2`) tests or unrelated reading/hold/safety logic.
- No `messaging-gateway` container wiring in `docker-compose.yml` (belongs to `P9`).
- No full-stack cross-service E2E tests (belongs to `P10`).
- No schema migrations or new dependencies.

## Open Questions
None. All behavior is specified in `docs/tech/services/conversation-brain.md`, `prds/04-conversation-and-pandit-brain-service.md`, and `DECISIONS.md` (`D-001`–`D-025`).
