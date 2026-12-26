# Phase P7 Verification Report — `conversation-brain` (Birth, Probing, Readings & Hold Orchestrator)

Phase P7: **NEEDS FIXES**

No files were modified.

---

## Summary of Checks Run

| Check | Command / Method | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | **PASS** (`OK: 117 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | **PASS** (`OK`, waves 1–9) |
| Ruff lint & format | `.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .` | **PASS** (`All checks passed!`, `603 files already formatted`) |
| Mypy strict | `.venv/bin/python -m mypy .` | **PASS** (`Success: no issues found in 449 source files`) |
| Import-linter | `.venv/bin/python -c "from importlinter import cli; cli.lint_imports()"` | **PASS** (`369 files, 1887 dependencies; Contracts: 12 kept, 0 broken.`) |
| `conversation-brain` full suite + coverage (standalone, Postgres 18 on `127.0.0.1:5433`) | `unset BRAIN_TEST_DATABASE_URL && .venv/bin/python -m pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | **PASS** (`120 passed, 1 warning in 12.25s`; aggregate coverage `90%` — note `birth_collection_service.py` is `78%` and `config_rules.py` is `73%`) |
| `orders-payments` & `astrology-kundli` regression | Included in P1–P5 pytest sweep | **PASS** (`0` failures in either service) |
| `libs/`, `tools/`, `infra/` regression | `.venv/bin/python -m pytest libs/ tools/ infra/ -q` | **55 passed, 5 failed** (all `5` failed with `rc=127` due to stale `.venv/bin/*` shebang pointing to `Extreme SSD1` instead of `Extreme SSD2`: `1` in `libs`, `2` in `tools`, `2` in `infra`) |
| `media-storage`, `llm`, `voice-speech` regression | `.venv/bin/python -m pytest services/{media-storage,llm,orders-payments,astrology-kundli,voice-speech}/tests -q` | **263 passed, 27 failed** (all `27` failed with `rc=127` due to the same stale `.venv/bin/*` `SSD1` shebang: `11` `media-storage`, `8` `llm`, `8` `voice-speech`) |
| Empty-DB Alembic migration + `conversation-brain` health | Temp DB `db_brain_p7v_*` created, `python -m alembic upgrade head`, `create_app()` `/healthz` + `/readyz`, dropped | **PASS** (`200 {'status': 'ok'}`, `200 {'status': 'ready'}`) |
| Running P1–P5 container health | `curl /healthz` and `/readyz` on ports `8007`, `8003`, `8006`, `8005`, `8002` | **PASS** (all 5 containers healthy & HTTP `200` on both endpoints) |
| Live read-only P7→P1/P3/P4 client smoke test (zero external providers) | `HttpAstrologyClient.resolve_location` (`Jaipur`, `Aurangabad` on `:8005`), `HttpMediaClient.check_media_info` (`404` on `:8007`), `HttpOrdersClient.get_catalog_offers` (on `:8006`) | **PASS** (Jaipur exact, Aurangabad ambiguous 2 candidates, media `not_found`, 3 packs returned) |
| In-process P3→P7 callback flow | `HttpConversationBrainCallbackClient` (`orders-payments`) → `conversation-brain` `create_app()` over `httpx.ASGITransport` + temp Postgres 18 DB (`payment.confirmed` `manual_admin` + dedup + `credits.released` `admin_refund` `hold_id=None`) | **PASS** (`scheduled` → `deduplicated` → `notified`, `2` outbound gateway messages) |

*Note:* Initial parallel run of `conversation-brain` tests alongside `infra/tests/integration/test_ci_postgres_integration.py` hit 2 transient `AdminShutdownError` failures (`test_3_1b_18`, `test_3_1b_19`) because `test_ci_postgres_integration.py` restarted Postgres mid-run; standalone re-run passed `120/120`.
*Provider safety check:* Running containers have `RAZORPAY_MODE=real`, `PROKERALA_MODE=real`, `BOLNA_MODE=real`, `NAVANA_MODE=real`, `LLM_PROVIDER_MODE=real`. No external-provider endpoints were invoked during verification.

---

## Requirement / Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-CONV-010` / `conversation-brain#7` (birth uncertainty, midpoints `D-023`, interactive form, city disambiguation, read-back/auto-confirm, hidden `boundary_caution`) | `test_3_2a_1a_daypart_uncertainty_defaults[*]`, `test_3_2a_1_unknown_month_year_partial_and_custom_defaults`, `test_3_2a_2_interactive_birth_form_and_invalid_date_rejection`, `test_3_2a_3_city_disambiguation_attempts_and_422_handling`, `test_3_2a_4_readback_fix_autoconfirm_and_hidden_boundary_caution`, `test_3_2a_13_http_astrology_client_contract_and_zero_pii`, `test_3_2a_16_postgres_birth_collection_edit_and_family_profile` | PASS (unit/contract/DB); **Integration defect** in read-back button payload shape (Finding #1) |
| `REQ-CONV-011` / `conversation-brain#7` (post-confirm edit order `D-022`) | `test_3_2a_5_post_confirm_edit_free_paid_confirm_and_cancel`, `test_3_2a_6_paid_edit_astrology_failure_and_insufficient_credits`, `test_3_2a_15_http_orders_client_entitlement_spend_and_holds_contract`, `test_3_2a_16_postgres_birth_collection_edit_and_family_profile` | PASS |
| `REQ-CONV-012` / `conversation-brain#8` (multi-person family profiles, `profile_unlock_and_reading`) | `test_3_2a_7_family_profile_free_creation_and_atomic_unlock_hold`, `test_3_2a_16_postgres_birth_collection_edit_and_family_profile` | **FAIL (code defect)** — unit test passes, but `handle_family_profile_reading_hold` reserves a hold and never executes a reading, heartbeat, or release (Finding #3) |
| `REQ-CONV-014` / `conversation-brain#16` (60% compaction, 14-fact memory) | `test_3_2a_10_context_compaction_threshold_and_llm_failure`, `test_3_2a_11_long_term_memory_dedup_and_14_fact_cap`, `test_3_2a_17_postgres_language_chart_regen_compaction_and_memory` | PASS (minor LOW: `maybe_compact` omits `trace_id`/`turn_id`) |
| `REQ-CONV-016` / `conversation-brain#9` (durable probing 0 hold, follow-up classifier + cap `D-022`, repeat cache) | `test_3_2b_1_durable_probing_zero_hold_and_hurried_stop`, `test_3_2b_2_followup_cap_unlimited_new_topic_and_repeat_cache`, `test_3_2b_15_pg_probing_overview_followup_and_paid_reading` | PASS |
| `REQ-CONV-017` / `conversation-brain#18` (chart-first best-effort `D-023`, 8-part paid reading + non-fatal `SAAR`, scripture port, grief/body/minor overrides, `404` re-create, `hold_settlement_outbox`) | `test_3_2b_7_initial_overview_chart_first_and_part1_commit_gate`, `test_3_2b_8_paid_8part_saar_retries_scripture_and_404_recreate`, `test_3_2b_9_special_content_overrides_minor_grief_and_body`, `test_3_2b_10_llm_compaction_retry_refusal_and_astro_errors`, `test_3_2b_11_suppress_delivery_and_hold_settlement_outbox_durability`, `test_3_2b_14_http_astrology_llm_and_scripture_adapter_contract`, `test_3_2b_15`, `test_3_2b_16` | PASS (see Finding #2 on HTTP timeouts & Finding #5 on `notified_released_holds`) |
| `REQ-CONV-018` / `conversation-brain#11` (`payment.confirmed`, 90s settle, 120s paid probe, cancel on new turn) | `test_3_2c_13_payment_confirmed_reachability_dedup_optout_and_error`, `test_3_2c_15_delayed_flow_post_payment_settle_branches`, `test_3_2c_16_paid_probe_timeout_and_cancel_on_new_turn`, `test_3_2c_18_payment_confirmed_dedup_delayed_job_and_cancel` | **FAIL (code/test gap)** — `3.2c#15(a)` uses `_SpyReadingOrchestrator`; real `start_post_payment_reading` calls `execute_reading` directly and skips precautionary notice when no pre-pay confirmation occurred (Finding #4) |
| `REQ-CONV-019` / `conversation-brain#10` (precautionary notice, 60s heartbeat/15m ceiling, commit/release gate, `notified_released_holds` `D-025`) | `test_3_2b_3_precautionary_confirm_cancel_and_overview_skip`, `test_3_2b_4_entitlement_and_reserve_hold_error_paths`, `test_3_2b_5_hold_heartbeat_lease_extension_expiry_and_ceiling`, `test_3_2b_6_part1_accepted_uncertain_failed_and_window_closed`, `test_3_2b_13_http_orders_client_heartbeat_commit_release_contract`, `test_3_2b_16_pg_part1_failures_outbox_and_suppress_delivery`, `test_3_2c_14`, `test_3_2c_19` | PASS (with **MEDIUM** Finding #5: non-Part-1 `caller_release` paths omit `notified_released_holds`, and **HIGH** Finding #1 on button schema) |
| `REQ-CONV-020` / `conversation-brain#24` (paywall 3/day & 6h gap, UTR side-flow) | `test_3_2c_06_paywall_daily_cap_6h_gap_and_ist_reset`, `test_3_2c_07_paywall_simple_ack_cadence_and_explicit_bypass`, `test_3_2c_08_insufficient_credits_paywall_pitch_vs_suppressed`, `test_3_2c_09_manual_upi_valid_utr_clears_flags`, `test_3_2c_10_manual_upi_duplicate_invalid_and_cancel`, `test_3_2c_20_delivery_status_monotonic_and_utr_clears_db_flags` | PASS (note: `test_3_2c_21` checks phone redaction on callbacks but does not exercise the UTR path; code inspection confirms `_handle_utr_side_flow` does not log raw UTR) |
| `REQ-CONV-022` / `conversation-brain#12` (2-turn language auto-switch button & lock) | `test_3_2a_8_smart_language_switching_and_locking`, `test_3_2a_17_postgres_language_chart_regen_compaction_and_memory` | PASS (unit/DB); **Integration defect** in switch-button payload shape (Finding #1) |
| `REQ-CONV-023`, `REQ-CONV-026` / `conversation-brain#13` (`<=4,000` char split, parallel TTS, text fallback, Part 2+ retry keys) | `test_3_2c_01_parallel_tts_split_and_part2_text_fallback`, `test_3_2c_02_script_splitter_and_text_chunks_boundaries`, `test_3_2c_03_reply_mode_and_language_voice_gating[*]`, `test_3_2c_04_tts_failure_modes_zero_retry_and_alerts[*]`, `test_3_2c_05_post_commit_part2_retry_keys_fallback_alert_and_uncertain`, `test_3_2c_17_http_voice_and_gateway_clients_headers_and_extra_ignore` | PASS |
| `REQ-CONV-025` / `conversation-brain#14` (reusable `chart_media_id` liveness & regen) | `test_3_2a_9_reusable_chart_media_id_lifecycle`, `test_3_2a_14_http_media_client_check_media_info_contract`, `test_3_2a_17_postgres_language_chart_regen_compaction_and_memory` | PASS |
| PII logging hygiene (`3.2a#12`, `3.2b#12`, `3.2c#21`) | `test_3_2a_12`, `test_3_2b_12`, `test_3_2c_21` | PASS (minor test gap: `3.2c#21` does not run UTR submission path) |
| Callback contract (`3.2c#11`) | `test_3_2c_11_callback_endpoints_auth_roles_validation_and_404_contract` | PASS |

No `skip`/`xfail` markers found in `services/conversation-brain/tests/`.

---

## Integration Findings

1. **HIGH — Interactive button payload & `message_type` mismatch with `messaging-gateway.yaml` (`InteractiveButtonsPayload`)**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/domain/probing_rules.py:224-230` (`precautionary_buttons()`) returns `{"type": "buttons", "buttons": [...]}`.
     - `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py:926-932` (`_readback_buttons()`) returns `{"type": "buttons", "buttons": [...]}`.
     - `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:553-556` emits `{"type": "buttons", "buttons": list(lang_decision.interactive_buttons)}`.
     - `TurnReply.message_type` defaults to `"text"` (`birth_collection_service.py:50`) and `process_turn_use_case.py:423` sends `message_type="text"` alongside `interactive={...}`.
     - `docs/tech/contracts/api/messaging-gateway.yaml:331-342` requires `message_type="interactive"` and `InteractiveButtonsPayload` with **`subtype: "buttons"`**, **`body_text: string`**, and **`buttons: [{id, title}]`**.
   - **Impact:** Every read-back, precautionary confirm, and language-switch button message will be rejected (`422`) by `messaging-gateway` in P9.
   - **Suggested fix:** Emit `{"subtype": "buttons", "body_text": text, "buttons": [...]}` and set `message_type="interactive"` (and add a contract test asserting against `messaging-gateway.yaml`'s `InteractiveButtonsPayload` schema).

2. **HIGH — `bootstrap.py` HTTP client timeouts violate `conversation-brain.md` §9 & `llm` ceilings**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/bootstrap.py:204-212`: `llm_http` is configured with `timeout_seconds=30.0`, while `docs/tech/services/conversation-brain.md` §9 specifies **`50s` interactive / `130s` long-form** (above `llm`'s `45s`/`120s` ceilings).
     - `services/conversation-brain/src/conversation_brain/bootstrap.py:197`: `astro_http` is configured with `timeout_seconds=15.0`, while §9 specifies **`25s`** (Prokerala's own timeout is `15s` before `SwissEphEngine` fallback).
   - **Impact:** Paid/free readings or scripture enrichment calls taking >30s abort prematurely, release the credit hold, and leave `llm` running & billing tokens; `astrology-kundli` calls time out before backup fallback completes.
   - **Suggested fix:** Configure `llm_http` default timeout to `130.0` (with optional per-call timeout override of `50.0` for interactive tasks) and `astro_http` to `25.0`.

3. **HIGH — Family profile reading hold leak (`handle_family_profile_reading_hold`)**
   - **Evidence:** `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:831-843` routes any turn with a confirmed non-`self` `active_profile` to `birth_collection_service.py:446-520` (`handle_family_profile_reading_hold`), which calls `orders_client.reserve_hold(...)`, sets `state.active_hold_id = hold.hold_id` and `state.active_turn_is_paid = True`, and returns `"Aapki reading taiyaar ki ja rahi hai..."` — **without** calling `ReadingOrchestrator.execute_reading(...)`, starting the 60s heartbeat, sending precautionary notice, or committing/releasing the hold.
   - **Impact:** No reading is ever generated for family profiles; the hold stays orphaned for 10 minutes until `orders-payments` auto-releases it.
   - **Suggested fix:** Route confirmed family-profile turns through durable probing / `ReadingOrchestrator` (passing `profile_unlock_and_reading` when `not ent.profile_already_unlocked` and `deep_question` when unlocked, with precautionary notice, heartbeat, reading delivery, and commit/release).

4. **HIGH — `DelayedFlowUseCase` / `start_post_payment_reading` skips precautionary notice**
   - **Evidence:** `services/conversation-brain/src/conversation_brain/application/delayed_flow_use_case.py:165-170,183-187` calls `reading_orchestrator.start_post_payment_reading(...)`, which calls `self.execute_reading(...)` directly (`reading_orchestrator.py:1303-1340`). `docs/tech/services/conversation-brain.md` §6.7 and `3.2c#15(a)` specify skipping precautionary notice *only* if the user explicitly confirmed credit deduction before paying; otherwise send precautionary notice first. `test_3_2c_15` only checked `len(spy_a.calls) == 1` against `_SpyReadingOrchestrator`.
   - **Impact:** Post-payment background timer can deduct credits without explicit pre-deduction confirmation.
   - **Suggested fix:** Track pre-payment confirmation (e.g., flag on `delayed_flow_jobs.payload_json` or `conversation_states`) and have `start_post_payment_reading` send the precautionary notice (`AWAITING_PRECAUTIONARY_CONFIRM`, 0 hold) when unconfirmed.

5. **MEDIUM — Pre-send release / refusal / ceiling-abort paths omit `notified_released_holds.record(hold_id)` (`D-025`)**
   - **Evidence:** Only Part 1 `Failed` (`reading_orchestrator.py:1179`) records `hold_id` in `notified_released_holds` before calling `release_hold`. `_release_and_apologize` (`reading_orchestrator.py:1503-1538`), LLM refusal (`reading_orchestrator.py:694-714`), and ceiling abort (`reading_orchestrator.py:748-760`) all release with `reason="caller_release"` and send an apology without recording `notified_released_holds`.
   - **Impact:** `orders-payments` emits `credits.released` (`release_reason="caller_release"`), and `CreditsReleasedUseCase` sends a duplicate credit-returned message to the user.
   - **Suggested fix:** Record `await uow.notified_released_holds.record(hold_id)` before `_settle_hold_with_outbox(..., RELEASE, reason="caller_release")` on every path that sends an in-turn apology.

6. **LOW — Contract/hygiene items to consider bundling**
   - `adapters/clients/orders_client.py:165`: reads `data_dict.get("ledger_entry_id")` from `POST /v1/credits/spend`, whereas `DirectSpendData` returns `service_order_id` (`services/orders-payments/src/orders_payments/api/schemas.py:42-49`; previously deferred from `3.2a`).
   - `adapters/clients/gateway_client.py:67-71`: reads `data.get("failure_reason")`, whereas `SendMessageEnvelope` in `messaging-gateway.yaml:395-404` defines `data: {message_id, used_text_fallback}` (error text lives under `error.message`).
   - `application/compaction_service.py:72`: `maybe_compact` passes `pass_correlation=False`, dropping `trace_id`/`turn_id` on outbound `llm` requests.
   - `api/router.py`: `/v1/callbacks/delivery-status` does not enforce `caller_service == "messaging-gateway"` (allowed by `conversation-brain.yaml`, though `conversation-brain.md` §5 labels it `(messaging-gateway)`).
   - `tests/unit/test_callbacks_delayed_flow_and_pii_unit.py:515-560` (`test_3_2c_21`): does not exercise the UTR submission path when checking `INFO` log redaction.

*Cross-service contract alignment verified with no mismatch:* `orders-payments` (`brain_callback_client.py`, `_helpers.py`, `admin_use_case.py`) ↔ `conversation-brain` (`/v1/callbacks/payment-confirmed`, `/v1/callbacks/credits-released`), `orders-payments` (`/v1/entitlements/check`, `/v1/holds*`, `/v1/credits/spend`, `/v1/catalog/offers`, `/v1/payments/start`, `/v1/manual-claims`), `astrology-kundli` (`/v1/locations/resolve`, `/v1/kundlis*`), `llm` (`/v1/generate`), `voice-speech` (`/v1/tts`), `media-storage` (`GET /v1/media/{id}`, `POST /v1/media/batch-delete`).

---

## Unapproved Choices

- **Code / dependencies / scope:** None. `git diff --stat 1bb3d2b..15b5a7b` touches only `services/conversation-brain/` and `docs/build/` (zero new dependencies, zero `pyproject.toml`/`uv.lock`/`docker-compose.yml`/`.env.example` changes).
- **Decisions log gap:** `3.2a/report.md` (locked test `3.2a#17`), `3.2b/report.md` (locked test `3.2b#16`), and `3.2c/report.md` (3 locked `3.2c` test files) document user-approved edits to locked test files, but no corresponding `D-` entries were added to `docs/tech/DECISIONS.md` (last entry is `D-049` for P5 `2.3c`), unlike P4–P6's `D-043`, `D-045`–`D-049`.

---

## Not Checked

1. **32 P0–P5 subprocess-invoking tests** (`5` in `libs/`/`tools/`/`infra/`, `11` in `media-storage`, `8` in `llm`, `8` in `voice-speech`) could not pass because `.venv/bin/{pytest,mypy,lint-imports,alembic}` contain stale shebangs referencing `/media/jaindev/Extreme SSD1/...` after the drive remounted as `Extreme SSD2` (`rc=127`). `make lint` hits the same issue on `mypy`/`lint-imports`, although all 4 static gates pass via `.venv/bin/python -m ...`.
2. **Live `conversation-brain` Docker container** — not checked because `conversation-brain` is not yet wired into `docker-compose.yml` (scheduled for task `3.3` in `P8`).
3. **Live real-provider endpoints** (`POST /v1/kundlis`, `POST /v1/payments/start`, `POST /v1/generate`, `POST /v1/tts`) — intentionally skipped because all running P2–P5 containers are in `real` provider mode.

---

## Human Checks

1. Recreate the local virtualenv on the current SSD2 mount (e.g., `rm -rf .venv && uv sync`) so `make lint`, `uv run alembic`, and all 32 subprocess-invoking P0–P5 regression tests run cleanly.
2. Backfill `docs/tech/DECISIONS.md` entries for the P7 locked-test updates (`3.2a#17`, `3.2b#16`, and the 3 `3.2c` test files) if desired for audit consistency with `D-043`–`D-049`.
3. Once `3.2c-fix1` (and P8/P9) are complete, run a live-provider sanity check covering a real reading end-to-end (Prokerala → LLM → TTS → WhatsApp interactive buttons).

---

## Proposed DAG Changes

- **New fix task `3.2c-fix1` in phase `P7`:**
  - `depends_on`: `["3.2c"]`
  - `folders`: `["services/conversation-brain/"]`
  - `read`: `["docs/tech/services/conversation-brain.md", "docs/tech/contracts/api/messaging-gateway.yaml", "docs/tech/contracts/api/orders-payments.yaml", "docs/tech/DECISIONS.md", "docs/build/phases/P7/verify.md"]`
  - Scope: Fix Findings #1–#5 (interactive button payload & `message_type="interactive"`, `bootstrap.py` `llm`/`astrology-kundli` timeouts, `handle_family_profile_reading_hold` routing into `ReadingOrchestrator`, precautionary notice gating in `DelayedFlowUseCase` / `start_post_payment_reading`, and `notified_released_holds.record(hold_id)` before `release_hold` on all in-turn apology paths), plus optional LOW cleanups (#6). Update/add tests (explicitly recording any locked-test edits in `DECISIONS.md`).
- **Update task `3.3` (`P8`):** change `depends_on` from `["3.2c"]` to `["3.2c-fix1"]`.
- **Tasks to mark `stale`:** None (`P0`–`P6` code and shared contracts were not modified by P7).
- **Phase P7 status:** Keep `in_progress` until `3.2c-fix1` completes and the 32 stale-`.venv` regression tests + `make lint` pass cleanly.
