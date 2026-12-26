# Test Cases — Task `3.2c-fix2` (`conversation-brain#fix2`)

**Task:** `conversation-brain` Family Profile Probing Entitlement, Post-Pay Unlocked Check & LOW Cleanups
**Phase:** `P7`
**Acceptance test ID:** `conversation-brain#fix2`
**Scope:** `services/conversation-brain/`

> Designed from specs (`conversation-brain.md`, `orders-payments.yaml`, `conversation-brain.yaml`, `DECISIONS.md` `D-014`/`D-025`/`D-050`) and `docs/build/phases/P7/verify.md`.

---

## Test Case Table

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `3.2c-fix2#01` | `P7/verify.md` Finding #1; `REQ-CONV-012`, `REQ-CONV-019`; `D-014`; `orders-payments.yaml` (`POST /v1/entitlements/check`, `POST /v1/holds`) | `unit` | Locked non-`self` family profile (`relationship="daughter"`, `profile_already_unlocked=False`, `resolved_action_type="profile_unlock_and_reading"`, `credits_required=2`) is in `FlowStage.PROBING` with durable probing active (0 holds) | Probing stop condition is met | Brain does **not** emit `action_type="initial_overview"`; calls `check_entitlement` for the family profile, persists `pending_precautionary_json` (`action_type="profile_unlock_and_reading"`, `credits_required=2`), transitions to `awaiting_precautionary_confirm`, sends precautionary Confirm/Cancel interactive buttons quoting `2` credits, and reserves **0 holds** |
| `3.2c-fix2#02` | `P7/verify.md` Finding #1; `REQ-CONV-012`, `REQ-CONV-019`; `D-014` | `unit` | State from `#01` (`awaiting_precautionary_confirm` with `pending_precautionary_json.action_type="profile_unlock_and_reading"`) | User taps Confirm button (or replies affirmative) | Reserves hold with `action_type="profile_unlock_and_reading"` (never `"initial_overview"`), generates/delivers reading, and commits hold on Part 1 `Accepted`/`Uncertain` |
| `3.2c-fix2#03` | `P7/verify.md` Finding #1; `REQ-CONV-012`, `REQ-CONV-019`; `D-014`; `orders-payments.yaml` | `unit` | Already-unlocked non-`self` family profile (`relationship="spouse"`, `profile_already_unlocked=True`, `resolved_action_type="deep_question"`, `credits_required=1`) is in `FlowStage.PROBING` | Probing stop condition is met, then user confirms precautionary notice | Sends precautionary notice with `action_type="deep_question"` and `1` credit (0 hold); on confirm, reserves hold with `action_type="deep_question"` (never `"initial_overview"` or `"profile_unlock_and_reading"`) |
| `3.2c-fix2#04` | `P7/verify.md` Finding #1; `REQ-CONV-012`, `REQ-CONV-020`; `orders-payments.yaml` | `unit` | Locked non-`self` family profile in `FlowStage.PROBING`, user has insufficient credits (`eligible=False`, `shortfall_credits=2`) | Probing stop condition is met | Routes cleanly to paywall (or anti-spam warm non-link reply if suppressed); never emits `initial_overview` and never calls `reserve_hold` |
| `3.2c-fix2#05` | `P7/verify.md` Finding #1; `REQ-CONV-012`; `D-014` | `unit` | State from `#01` (`awaiting_precautionary_confirm`) | User taps Cancel button (or replies cancel) | Clears `pending_precautionary_json`, returns stage to `post_overview`, reserves **0 holds**, and sends polite cancellation reply |
| `3.2c-fix2#06` | `P7/verify.md` Finding #1 (regression); `REQ-CONV-016`, `REQ-CONV-019`; `D-014`; `conversation-brain.md` §6.3 step 3 | `unit` | `self` profile (`relationship="self"`, `has_received_free_overview=False`) is in `FlowStage.PROBING` | Probing stop condition is met | Still routes directly to `action_type="initial_overview"` without sending a precautionary notice (existing welcome-overview behavior preserved) |
| `3.2c-fix2#07` | `P7/verify.md` Finding #2; `REQ-CONV-018`, `REQ-CONV-012`; `orders-payments.yaml` (`POST /v1/holds` rejects `profile_unlock_and_reading` with `400` if unlocked) | `contract` | Non-`self` family profile that `check_entitlement` reports as `profile_already_unlocked=True` (`resolved_action_type="deep_question"`); strict fake/mock `OrdersClient` rejects `POST /v1/holds` with `400 Invalid Input` if `action_type="profile_unlock_and_reading"` is sent on an unlocked profile | `start_post_payment_reading(..., pre_payment_confirmed=True)` is invoked | Calls `check_entitlement`, resolves `action_type="deep_question"`, reserves hold with `"deep_question"`, and completes delivery without `400` |
| `3.2c-fix2#08` | `P7/verify.md` Finding #2; `REQ-CONV-018`, `REQ-CONV-012`; `orders-payments.yaml` | `contract` | Locked non-`self` family profile (`profile_already_unlocked=False`, `resolved_action_type="profile_unlock_and_reading"`) | `start_post_payment_reading(..., pre_payment_confirmed=True)` is invoked | Calls `check_entitlement`, resolves `action_type="profile_unlock_and_reading"`, and reserves hold with `"profile_unlock_and_reading"` |
| `3.2c-fix2#09` | `P7/verify.md` Finding #2; `REQ-CONV-018`, `REQ-CONV-020`; `orders-payments.yaml` | `contract` | Non-`self` family profile where `check_entitlement` returns `eligible=False` (credits spent before delayed job ran) | `start_post_payment_reading(..., pre_payment_confirmed=True)` is invoked | Does **not** call `reserve_hold`; routes cleanly to paywall / warm reply |
| `3.2c-fix2#10` | `P7/verify.md` Finding #3 (LOW); `REQ-CONV-019`; `conversation-brain.md` §6.3 step 7, §6.4 | `unit` | Paid reading heartbeat detects `abort_state["reason"] == "hold_expired"`, followed by `POST /v1/callbacks/credits-released` with `release_reason="timeout_auto_release"` | Turn aborts and subsequent `credits.released` callback arrives | User receives **at most 1** warm expiry/release notice across the aborted turn and callback (no duplicate apology), and `release_hold` is not called redundantly on an already-expired hold |
| `3.2c-fix2#11` | `P7/verify.md` Finding #3 (LOW); `REQ-CONV-018`, `REQ-CONV-026`; `conversation-brain.md` §6.3 step 2 | `unit` | Locked non-`self` family profile (`credits_required=2`) triggers `start_post_payment_reading(..., pre_payment_confirmed=False)`, and `check_entitlement` raises an error / fails | Delayed job runs | Does **not** silently default `credits_required` to `1` or send a misleading 1-credit precautionary prompt; reserves **0 holds**, sends a safe warm error/retry reply (or schedules no invalid hold), and emits an ops alert |
| `3.2c-fix2#12` | `P7/verify.md` Finding #1; `REQ-CONV-012`, `REQ-CONV-019`; `D-014` | `integration` | Real Postgres 18 (`db_brain`) with consented `self` user who has already received free overview; **no manual `stage=POST_OVERVIEW` seeding** | User asks about daughter (`handle_new_family_profile`) → supplies & confirms birth details (naturally landing in `FlowStage.PROBING`) → completes probing → receives precautionary notice (2 credits, 0 hold) → confirms | `conversation_states` transitions cleanly through `probing` → `awaiting_precautionary_confirm` → `generating_reading` → `post_overview`; `reserve_hold` is called once with `action_type="profile_unlock_and_reading"` (never `"initial_overview"`), and hold is committed on Part 1 `Accepted` |
| `3.2c-fix2#13` | `P7/verify.md` Finding #2; `REQ-CONV-018`, `REQ-CONV-012`; `orders-payments.yaml` | `integration` | Real Postgres 18 (`db_brain`) with user whose `spouse` family profile is already unlocked in `orders-payments` (strict contract fake returning `400` if `profile_unlock_and_reading` is reserved) | `start_post_payment_reading(..., pre_payment_confirmed=True)` runs | Calls `check_entitlement`, resolves `deep_question`, persists turn/state cleanly, reserves hold with `action_type="deep_question"`, and commits hold on Part 1 `Accepted` |

---

## Notes & Deferred Items

- **Durable probing before precautionary notice (confirm with user):** Cases `#01`–`#05` and `#12` keep durable probing (0 credit hold) before the precautionary notice for new family profiles, matching `D-014` and `conversation-brain.md` §6.3 step 3.
- **Locked `test_3_2c_fix1_contract.py:239`:** `verify.md` Finding #3 noted `3.2c-fix1#07(a)` passes `action_type="profile_edit"` instead of `"post_confirm_edit"` in a mock test. That file is locked under `test-lock.json` and is **not** modified by `3.2c-fix2` unless explicitly approved with a `DECISIONS.md` entry.
- **Deferred LOW items from `verify.md` Finding #3:** `turn_id` omission on post-payment precautionary `send_message` (valid per OpenAPI), `llm_http` per-call `50.0s` override (`llm` already enforces `45s` server-side), and per-file coverage notes (`birth_collection_service.py` 79%, `config_rules.py` 73%; aggregate is 91%) are not given standalone failing cases; `#12` naturally increases `birth_collection_service.py` coverage.

---

## Written Test Files

- `services/conversation-brain/tests/unit/test_3_2c_fix2_unit.py` — Cases `#01`–`#06`, `#10`, `#11`
- `services/conversation-brain/tests/contract/test_3_2c_fix2_contract.py` — Cases `#07`–`#09`
- `services/conversation-brain/tests/integration/test_3_2c_fix2_integration.py` — Cases `#12`, `#13`

Locked via `python3 .agents/scripts/tests_lock.py lock`.
