# Implementation Plan — Task `3.3-fix2` (`conversation-brain` P8 `time_accuracy` Canonicalization, Deferred Runtime Wiring, Container Rebuild & LOW Cleanups)

*Decisions: `D-059`, `D-060`. Cases: `docs/build/phases/P8/3.3-fix2/cases.md`.*

## Files to Change (by Layer)

### Contracts (`docs/tech/contracts/`)
- `docs/tech/contracts/api/conversation-brain.yaml`:
  - Change `/v1/admin/metrics` `X-Operator-Id` parameter ref from `OperatorIdHeader` (`required: false`) to `OperatorIdHeaderRequired` (`required: true`), matching `shared.auth.verify_admin_api_key` (`403` when missing).

### Application (`services/conversation-brain/src/conversation_brain/application/`)
- `process_turn_use_case.py`:
  1. **`_apply_verified_conv_v2_fields`:** Canonicalize `time_accuracy` via a strict map (`"exact"` → `"Exact"`, `"approximate"` / `"approx"` → `"Approximate"`; ignore unrecognized values without mutating `profile.time_accuracy`), matching `astrology-kundli.yaml:62`.
  2. **`_maybe_handle_conv_v2` (`skip_readback` / `stop_reason` consumers):**
     - When `should_skip_readback_on_estimate(...)` is `True` and a birth profile exists with `birth_date`, `birth_time`, and `raw_birthplace` populated, transition `profile.confirmation_status = ProfileConfirmStatus.CONFIRMED.value` directly (saving via `uow.profiles.save(profile)`), per `conversation-brain.md` §6.6 / §7.2.
     - When `stop_decision.should_stop` (or `merged_sheet.get("should_stop")`) is `True` and `state.stage == FlowStage.BIRTH_COLLECTION` with a confirmed profile, advance `state.stage = FlowStage.PROBING`, per `conversation-brain.md` §7.3.
  3. **`_PendingShadowTrial` & `ShadowTrialRunner.run(...)` forwarding (`D-059` #1):**
     - Add optional fields `recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`, and `mind_pass_fallback_text` to `_PendingShadowTrial`.
     - Populate them from recent outbound `chat_messages`, active profile/chart context (`fetched_chart_context_json`), catalog offers (when `orders_client` is available & needed, best-effort with zero failure propagation), numeric tokens allowed from user/chart/prices, and the Mind Pass fallback reply (`apply_mind_pass_to_reply(...)` when available or `reply.text`).
     - Forward all 5 into `self._shadow_trial_runner.run(...)`.
  4. **Outbound `chat_messages` / `interactive.body.text` update on `live`/`lead` replacement (`D-059` #2):**
     - Track the created outbound `ChatMessage` ID (`outbound_cmsg_id`) in `_PendingShadowTrial` (or return it from `_continue_after_gates`).
     - When `downstream_reply` text is replaced by `ShadowTrialRunner` (`trial_res.final_reply_text != downstream_reply.text`):
       - Update `interactive` dict copy so `interactive["body"]["text"] = trial_res.final_reply_text` when `isinstance(downstream_reply.interactive, dict)` and `isinstance(downstream_reply.interactive.get("body"), dict)`.
       - Inside `shadow_uow`, update the persisted `chat_messages` row (`content_text = trial_res.final_reply_text`, `token_estimate = estimate_message_tokens(...)`).
  5. **Legacy pre-checks ordering, `has_paid_credits`, and `resend_payment_link` (`D-059` #5):**
     - Run `_maybe_handle_legacy_side_talk_and_mind_pass` **before** `evaluate_legacy_prechecks`, so angry/human-help turns never bypass Mind Pass alert/empathy handling.
     - Query `self._orders_client` (best-effort) when available to determine real `has_paid_credits` (`balance > 0`) instead of hardcoding `False`.
     - When `precheck.kind == "resend_payment_link"`, attempt to fetch/start a payment link via `self._orders_client` (using `start_payment` or active offers/order context if available). If a `payment_url` is returned, include it in the reply; if unavailable or errored, send an honest Pandit ji message asking the user to confirm they'd like a fresh link — never falsely claiming a link was resent.

### Tests (`services/conversation-brain/tests/`)
- Under `D-060`, unlock, update, and re-lock `services/conversation-brain/tests/integration/test_3_3_fix1_integration.py`:
  - `test_3_3_fix1_05`: `"exact"` → `"Exact"`.
  - `test_3_3_fix1_14`: `"stl_test_001"` → `"shd_test_001"`.
- New tests (written in Step 2 of `test-design` after approval, locked via `tests_lock.py`):
  - `services/conversation-brain/tests/unit/test_3_3_fix2_unit.py` (`3.3-fix2#01`)
  - `services/conversation-brain/tests/contract/test_3_3_fix2_contract.py` (`3.3-fix2#02`, `#12`)
  - `services/conversation-brain/tests/integration/test_3_3_fix2_integration.py` (`3.3-fix2#04`..`#11`, `#14`)

### Containers
- Rebuild and restart `conversation-brain` (`:8004`) via `docker compose build conversation-brain && docker compose up -d --no-build conversation-brain`, and verify `/healthz`, `/readyz`, and `/v1/admin/metrics` includes `shadow_trial_logs`.

## Contracts, Tables & Migrations
- **Tables / migrations:** None (no schema changes; `shadow_trial_logs` and `chat_messages` already exist).
- **Contracts:** `docs/tech/contracts/api/conversation-brain.yaml` (`/v1/admin/metrics` `OperatorIdHeaderRequired`).

## Order of Work
1. Obtain single approval for `cases.md` + `plan.md`.
2. In Step 2 (`approved` → `tests_written`): unlock & update `test_3_3_fix1_integration.py` (`#03`, `#13`), write and run failing tests for `3.3-fix2#01`, `#02`, `#04`..`#12`, `#14`, and lock them via `tests_lock.py`.
3. Implement `process_turn_use_case.py` and `conversation-brain.yaml` changes (`tests_written` → `testing`).
4. Rebuild & restart `conversation-brain` Docker container (`:8004`).
5. Run `test-runner` (up to 3 rounds), `quality-reviewer`, update `report.md`, and hand off for commit.

## Deliberately Not Doing
- Not removing `not profile_is_confirmed and state.stage == FlowStage.PROBING` at `process_turn_use_case.py:1443` (previous report confirmed removing it breaks 12 P7 tests).
- Not implementing `city_pick`, `update_live_sheet`, or `set_language` safe actions in `ShadowTrialRunner` (logged as `shadow_trial_action_not_applied`).
- Not touching `P0`–`P7` services or `messaging-gateway` (`P9`).

## Open Questions
None (all scope settled by `D-060`).
