# Implementation Plan — Task `3.2c-fix2`

**Task:** `conversation-brain` Family Profile Probing Entitlement, Post-Pay Unlocked Check & LOW Cleanups
**Phase:** `P7`
**Scope (from `dag.json`):** `services/conversation-brain/`
**Test cases:** [`cases.md`](cases.md) (`3.2c-fix2#01`–`#13`)

---

## Files to Change (by Architecture Layer)

### `application/`
1. [`services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py`](../../../../services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py)
   - Extract the entitlement check + paywall/anti-spam + `pending_precautionary_json` / `AWAITING_PRECAUTIONARY_CONFIRM` prompt logic from `handle_post_overview_turn` into a reusable private helper `_check_entitlement_and_prompt(...)`.
   - In `handle_probing_turn`: when `decision.should_stop` is `True` and `profile.relationship != "self"`, call `_check_entitlement_and_prompt(...)` (passing `text=decision.worry or text` and `topic=decision.topic`) and return `(reply, None)` instead of emitting `ReadingExecutionRequest(action_type="initial_overview")`. Keep `profile.relationship == "self"` on the existing `initial_overview` path unchanged.
   - In `start_post_payment_reading`:
     - Always call `orders_client.check_entitlement(...)` (when `self._orders_client is not None`) for both `pre_payment_confirmed=False` and `pre_payment_confirmed=True`.
     - If `check_entitlement` raises `OrdersConflictError | OrdersTransientError | OrdersPermanentError`: emit `AlertSink` (`severity="error"`, `category="orders_entitlement_failed"`), send a safe warm retry message via `gateway_client.send_message`, do **not** persist `pending_precautionary_json` or reserve a hold, and return. (Fixes LOW silently-swallowed `credits_required=1` fallback.)
     - On `pre_payment_confirmed=True`: if `not ent.eligible`, send a warm insufficient-credits reply without calling `reserve_hold`; otherwise pass `action_type=_resolve_entitled_action(ent, requested_action)` into `execute_reading(...)` so already-unlocked family profiles use `"deep_question"` instead of `"profile_unlock_and_reading"`.
   - In `execute_reading` heartbeat abort handling: when `abort_state["reason"] == "hold_expired"`, reset stage via `_reset_stage_after_abort(req.user.user_id)` and skip sending the in-turn apology (deferring the single warm expiry notice to `CreditsReleasedUseCase` on `credits.released(timeout_auto_release)`).

### `domain/`, `api/`, `ports/`, `adapters/`, `worker/`
- No changes required. Existing `domain/probing_rules.py`, `application/birth_collection_service.py`, `application/process_turn_use_case.py`, and `application/credits_released_use_case.py` already implement the required contracts and routing once `reading_orchestrator.py` is fixed.

---

## Contracts, Tables & Migrations Involved

- **No schema or migration changes.** Uses existing `db_brain` tables (`conversation_states`, `birth_profiles`, `notified_released_holds`, `processed_events`).
- **No OpenAPI contract changes.** Aligns runtime behavior with:
  - `docs/tech/contracts/api/orders-payments.yaml` (`POST /v1/entitlements/check`, `POST /v1/holds` returning `400` on `profile_unlock_and_reading` for already-unlocked profiles).
  - `docs/tech/contracts/api/conversation-brain.yaml` (`credits.released` `timeout_auto_release`).
  - `docs/tech/services/conversation-brain.md` §6.3, §6.4.

---

## Order of Work

1. Extract `_check_entitlement_and_prompt(...)` from `handle_post_overview_turn` (no behavior change for `POST_OVERVIEW`).
2. Update `handle_probing_turn` to route non-`self` family profiles through `_check_entitlement_and_prompt(...)` (`#01`–`#06`, `#12`).
3. Update `start_post_payment_reading` to run `check_entitlement` on both `pre_payment_confirmed=False` and `True`, resolve `action_type` via `_resolve_entitled_action`, and handle entitlement failures safely without defaulting `credits_required=1` (`#07`–`#09`, `#11`, `#13`).
4. Suppress the duplicate in-turn apology when `abort_state["reason"] == "hold_expired"` (`#10`).
5. Run `test-runner` on `3.2c-fix2` tests plus `conversation-brain` regression suite and `make lint`.

---

## Deliberately Not Doing

- No changes outside `services/conversation-brain/` (and `docs/build/` artifacts).
- No edits to locked test `services/conversation-brain/tests/contract/test_3_2c_fix1_contract.py` (`3.2c-fix1#07(a)` `"profile_edit"` literal) unless separately approved with a `DECISIONS.md` entry.
- No per-call `50.0s` override on `llm_http` in `libs/shared/http_client.py` (`llm` already enforces `45s` server-side `request_ceiling_sec`).
- No `turn_id` added to post-payment precautionary `send_message` (nullable per `messaging-gateway.yaml`).
- No changes to `CreditsReleasedUseCase` (already sends 1 warm notice on `timeout_auto_release`).

---

## Approved Decisions

1. **Durable probing before precautionary notice (new family profiles):** Approved — keep durable probing (0 credit hold) before the precautionary notice for new family profiles, consistent with `D-014` (`cases.md` `#01`–`#05`, `#12`).
2. **Duplicate notice on `hold_expired`:** Approved — suppress the in-turn apology when `abort_state["reason"] == "hold_expired"`, letting `orders-payments`'s `credits.released(timeout_auto_release)` callback deliver the single warm notice (`#10`).
