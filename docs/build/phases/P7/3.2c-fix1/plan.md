# Task `3.2c-fix1` — Implementation Plan (`conversation-brain` P7 Verification Fixes)

*Covers all findings in `docs/build/phases/P7/verify.md` (`#1`–`#6`) per `D-050` and `docs/build/phases/P7/3.2c-fix1/cases.md`.*

## Files to Create or Change (by layer)

### `domain/` (pure Python, zero I/O)
- `src/conversation_brain/domain/probing_rules.py`
  - Update `precautionary_buttons(body_text: str)` (or add `build_interactive_buttons(body_text, buttons)` helper in `domain/probing_rules.py` or `domain/interactive.py`) to return `{"subtype": "buttons", "body_text": body_text, "buttons": [...]}` conforming to `messaging-gateway.yaml` `InteractiveButtonsPayload`.

### `application/` (use cases & orchestration)
- `src/conversation_brain/application/birth_collection_service.py`
  - Update `_readback_buttons(body_text: str)` to return `{"subtype": "buttons", "body_text": body_text, "buttons": [...]}` and set `TurnReply.message_type = "interactive"` whenever `interactive` is attached.
  - Keep `handle_family_profile_reading_hold` only as a deprecated/removed path (no orphaned hold creation).
- `src/conversation_brain/application/process_turn_use_case.py`
  - Update language-switch button emission (`process_turn_use_case.py:553-556`) to emit `{"subtype": "buttons", "body_text": text, "buttons": [...]}` and ensure outbound `gateway_client.send_message(...)` uses `message_type="interactive"` whenever `reply.interactive is not None` (`process_turn_use_case.py:423`).
  - Route confirmed non-`self` family-profile turns through the same durable probing / `ReadingOrchestrator` path as `self` profiles (passing `profile_unlock_and_reading` when `not ent.profile_already_unlocked` and `deep_question` when unlocked, with precautionary notice, heartbeat, reading delivery, and commit/release).
- `src/conversation_brain/application/reading_orchestrator.py`
  - Update `precautionary_buttons(...)` call sites to pass `body_text` and set `message_type="interactive"`.
  - Support `pre_payment_confirmed: bool = False` in `start_post_payment_reading(...)`:
    - When `False`, send precautionary notice (`AWAITING_PRECAUTIONARY_CONFIRM`, `0` hold reserved, persist `pending_precautionary_json`) instead of calling `execute_reading(...)`.
    - When `True`, call `execute_reading(...)` directly.
  - Support family profile unlock action resolution when `profile.relationship != "self"` (check entitlement and choose `profile_unlock_and_reading` vs `deep_question`).
  - Record `await uow.notified_released_holds.record(hold_id)` *before* `_settle_hold_with_outbox(..., RELEASE, reason="caller_release")` on every in-turn apology release path (`_release_and_apologize`, LLM refusal, and heartbeat 15m ceiling abort), matching Part 1 `Failed`.
- `src/conversation_brain/application/delayed_flow_use_case.py`
  - Read `pre_payment_confirmed = bool(job.payload_json.get("pre_payment_confirmed", False))` and pass it into `start_post_payment_reading(...)` (and preserve it when scheduling `paid_probe_timeout`).
  - Update `PostPaymentReadingStarter` Protocol signature to include `pre_payment_confirmed: bool = False`.
- `src/conversation_brain/application/compaction_service.py`
  - Change `pass_correlation=False` → `pass_correlation=True` in `maybe_compact(...)` so `trace_id` and `turn_id` flow to `llm_client.generate`.

### `adapters/` (HTTP clients)
- `src/conversation_brain/adapters/clients/orders_client.py`
  - In `spend_credits(...)`, read `data_dict.get("service_order_id")` (matching `DirectSpendData` in `orders-payments.yaml`) instead of `ledger_entry_id` (update `SpendCreditsResult` field/alias cleanly while keeping minimal blast radius).
- `src/conversation_brain/adapters/clients/gateway_client.py`
  - In `send_message(...)`, populate `failure_reason` from `payload["error"]["message"]` (when `error` is a dict with `message`), falling back to `data_dict.get("failure_reason")` only if absent.
- `src/conversation_brain/adapters/clients/llm_client.py` (optional minimal touch if per-call timeout override is supported by `SharedHttpClient`; otherwise keep `130.0s` default on `llm_http` in `bootstrap.py`).

### `api/` & `bootstrap.py`
- `src/conversation_brain/api/router.py`
  - On `POST /v1/callbacks/delivery-status`, enforce `caller_service == "messaging-gateway"` (raise `403` otherwise), matching `conversation-brain.md` §5.
- `src/conversation_brain/bootstrap.py`
  - Change `astro_http` `timeout_seconds` from `15.0` → `25.0` (`conversation-brain.md` §9).
  - Change `llm_http` `timeout_seconds` from `30.0` → `130.0` (`conversation-brain.md` §9; above `llm`'s `45s`/`120s` ceilings).

### Tests (in `tests/`, new files only unless user approves unlocking)
- `tests/contract/test_3_2c_fix1_contract.py` (`3.2c-fix1#01`, `#07`, `#09`)
- `tests/unit/test_3_2c_fix1_unit.py` (`3.2c-fix1#02`, `#04`, `#08`, `#10`)
- `tests/integration/test_3_2c_fix1_integration.py` (`3.2c-fix1#03`, `#05`, `#06`)

## Contracts, Tables & Migrations
- **Database migrations:** None. Reuses existing `delayed_flow_jobs.payload_json`, `conversation_states.pending_precautionary_json`, and `notified_released_holds`.
- **OpenAPI / cross-service contracts:** Aligns `conversation-brain` callers to existing `messaging-gateway.yaml` (`InteractiveButtonsPayload`, `SendMessageEnvelope`), `orders-payments.yaml` (`DirectSpendData`), and `conversation-brain.md` §5/§9. No YAML changes.

## Order of Work
1. Interactive button payload helper + `message_type="interactive"` (`#1`).
2. `bootstrap.py` HTTP timeouts (`#2`).
3. Family-profile routing through `ReadingOrchestrator` (`#3`).
4. `pre_payment_confirmed` gating in `DelayedFlowUseCase` + `start_post_payment_reading` (`#4`).
5. `notified_released_holds.record(hold_id)` before `release_hold` on all in-turn apology paths (`#5`).
6. LOW cleanups: `orders_client`, `gateway_client`, `compaction_service`, `/v1/callbacks/delivery-status` caller check (`#6`).
7. Update `services/conversation-brain/README.md` only if any documented behavior/default changed.

## Potential Locked-Test Impact (Question for Approval)
Existing locked tests in `services/conversation-brain/tests/` may assert the old `{"type": "buttons", ...}` payload or `message_type="text"`, or `test_3_2a_7` calling `handle_family_profile_reading_hold` directly, or `SpendCreditsResult.ledger_entry_id`. During Step 2 (`test-design` writing tests), if any existing locked test fails *solely* because it asserted the old buggy shape/path, we will stop and show the exact locked-test diff for approval (and log a `D-` entry) rather than working around it in production code.

## Deliberately Not Done
- No changes outside `services/conversation-brain/` (zero edits to `messaging-gateway`, `orders-payments`, `libs/shared`, `pyproject.toml`, `uv.lock`, or `docker-compose.yml`).
- No `docker-compose.yml` wiring for `conversation-brain` (scheduled for `P8` task `3.3`).
- No virtualenv rebuild by the agent (user human check `3.2c-fix1#11`: `rm -rf .venv && uv sync`).
