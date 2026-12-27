# Implementation Plan — Task 3.3-fix3 (`conversation-brain` P8 `paid_probe` 422 Fix, `conv_v2` Coordinates Gate & Orders HTTP Outside UoW)

**Phase:** `P8`
**Task:** `3.3-fix3`
**Decision:** `D-063` (Option A)

## Files to Change (by Architecture Layer)

### 1. Ports (`services/conversation-brain/src/conversation_brain/ports/`)
- **`ports/clients.py`**:
  - Add frozen dataclass `BalanceHistoryResult(available_credits: int, held_credits: int, welcome_granted: bool)`.
  - Add `async def get_balance_history(self, *, user_id: str, limit: int = 1, trace_id: str | None = None) -> BalanceHistoryResult: ...` to `OrdersClient` protocol.

### 2. Adapters (`services/conversation-brain/src/conversation_brain/adapters/`)
- **`adapters/clients/orders_client.py`**:
  - Implement `HttpOrdersClient.get_balance_history(user_id=..., limit=1, trace_id=...)` calling `GET /v1/users/{user_id}/balance-history?limit={limit}` with `X-Internal-Api-Key`, `X-Caller-Service: conversation-brain`, and `X-Trace-Id`, parsing `data.wallet.{available_credits, held_credits, welcome_granted}` into `BalanceHistoryResult`.
- **`adapters/clients/fakes.py`**:
  - Add `default_balance_history: BalanceHistoryResult` (default `available_credits=0, held_credits=0, welcome_granted=False`) and `balance_history_calls: list[dict[str, Any]]` to `FakeOrdersClient`, implementing `get_balance_history`.

### 3. Application (`services/conversation-brain/src/conversation_brain/application/`)
- **`application/process_turn_use_case.py`**:
  - **HIGH #1 (`paid_probe` removal):**
    - Remove the invalid `orders_client.check_entitlement(..., action_type="paid_probe")` call inside `_route_domain_turn`.
    - Before opening the main turn `FOR UPDATE` UoW in `_handle_claimed_turn`, prefetch `has_paid_credits` via `await self._orders_client.get_balance_history(user_id=item.user_id, limit=1, trace_id=item.trace_id)` (catching exceptions safely and defaulting to `False` with structured warning `legacy_precheck_balance_failed`). Pass `prefetched_has_paid_credits` into `_route_domain_turn`.
  - **MEDIUM #3 (`conv_v2` coordinates gate):**
    - In `_handle_conv_v2_turn`, before auto-confirming `active_prof` on `skip_readback` / `should_stop`: if `active_prof.latitude is None or active_prof.longitude is None` and `active_prof.raw_birthplace` is non-empty and `self._astrology_client is not None`, call `resolve_location(query=active_prof.raw_birthplace, trace_id=item.trace_id, turn_id=item.turn_id)`. On `match_type == "exact"` with `resolved is not None`, populate `resolved_city`, `latitude`, `longitude`, `timezone`.
    - Gate `active_prof.confirmation_status = ProfileConfirmStatus.CONFIRMED.value` (and therefore `state.stage = FlowStage.PROBING`) on `active_prof.latitude is not None and active_prof.longitude is not None`.
  - **MEDIUM #4 (`orders-payments` HTTP outside `FOR UPDATE` UoW & preserve pending pack on resend):**
    - When `precheck.kind == "resend_payment_link"` triggers in `_route_domain_turn`, return a deferred `_PendingResendPaymentLink(user_id=..., preferred_pack_id=state.live_sheet_json.get("pending_payment_pack_id"), mind_decision=...)` instead of calling `orders_client.get_catalog_offers` / `start_payment` inside the open UoW.
    - After the main turn UoW commits and closes, execute `get_catalog_offers` (only if `preferred_pack_id` is absent) and `start_payment(pack_id=chosen_pack_id, idempotency_key=f"resend:{item.turn_id}")` outside any UoW, build the resend reply (applying Mind Pass if applicable), persist `pending_payment_order_id`, `live_sheet_json["pending_payment_pack_id"]`, and the outbound `ChatMessage` in a short follow-up UoW, and deliver the reply.
    - Move `self._orders_client.get_catalog_offers` for `pending_shadow` (`listed_prices` / `allowed_numbers`) out of the turn UoW so it runs right after the UoW closes, before `self._shadow_trial_runner.run(...)`.
- **`application/reading_orchestrator.py`**:
  - When paywall link creation sets `state.pending_payment_order_id`, also record `live_sheet_json["pending_payment_pack_id"] = chosen_pack_id` so subsequent link resends preserve the original pack.

### 4. Tests (`services/conversation-brain/tests/`) — Step 2 (written before implementation)
- **`tests/contract/test_3_3_fix3_contract.py`**: `3.3-fix3#01`, `3.3-fix3#02`.
- **`tests/integration/test_3_3_fix3_integration.py`**: `3.3-fix3#03` through `3.3-fix3#08`.
- **`tests/integration/test_3_3_fix2_integration.py`**: Unlock under `D-063`, update `test_3_3_fix2_10_legacy_prechecks_uses_real_paid_credits` to use `default_balance_history` instead of `"paid_probe"`, and re-lock.

## Contracts, Tables & Migrations
- **Contracts used (read-only, no changes):** `docs/tech/contracts/api/orders-payments.yaml` (`GET /v1/users/{user_id}/balance-history`, `POST /v1/entitlements/check`, `POST /v1/payments/start`), `docs/tech/contracts/api/astrology-kundli.yaml` (`POST /v1/locations/resolve`).
- **Tables / migrations:** None. `pending_payment_pack_id` is stored inside existing `conversation_states.live_sheet_json` (JSONB), requiring zero schema migrations.

## Order of Work
1. Approve `cases.md` + `plan.md` (this step).
2. In a new chat (`test-design` Step 2): add `BalanceHistoryResult` + `get_balance_history` port/fake stub, unlock & update `test_3_3_fix2_10`, write `test_3_3_fix3_contract.py` and `test_3_3_fix3_integration.py`, run tests to confirm red-before-green, and lock with `tests_lock.py lock`.
3. In a new chat (`build-phase` implement): implement `HttpOrdersClient.get_balance_history`, refactor `ProcessTurnUseCase` & `ReadingOrchestrator`, run `test-runner` loop (and `make lint`), rebuild & restart `:8004` (`docker compose up -d --build conversation-brain`), run `quality-reviewer`, and produce `report.md`.

## Open Questions
None (all decisions settled in `D-063`).

## Deliberately Not Done
- No changes to `orders-payments`, `llm`, `astrology-kundli`, or OpenAPI YAML contracts.
- No Alembic schema migration (`live_sheet_json` already holds ephemeral turn/payment flow metadata).
- `ShadowTrialRunner` safe actions (`city_pick`, `update_live_sheet`, `set_language`) remain logged-only as in `3.3-fix2` (LOW #5, deferred).
