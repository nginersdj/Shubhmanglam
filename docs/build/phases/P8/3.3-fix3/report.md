# Task Report — Task 3.3-fix3

## Round 1 — FAIL (lint nit in locked test + sandbox lacks Docker/Postgres)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 134 locked test file(s) unchanged`) |
| Lint (`make lint`) | `make lint` | FAIL at `uv run ruff check .` (`E501` in `test_3_3_fix3_integration.py:359`) |
| Format check | `uv run ruff format --check .` | FAIL (`test_3_3_fix3_integration.py:359,498`) |
| Type check | `uv run mypy .` | PASS (`Success: no issues found in 472 source files`) |
| Import contracts | `uv run lint-imports` | PASS (`Contracts: 12 kept, 0 broken.`) |
| Targeted 3.3-fix3 & 3.3-fix2 tests | `uv run pytest services/conversation-brain/tests/contract/test_3_3_fix3_contract.py services/conversation-brain/tests/integration/test_3_3_fix3_integration.py services/conversation-brain/tests/integration/test_3_3_fix2_integration.py -v` | 2 passed (`fix3#01`, `fix3#02`), 14 errors (no Postgres on `:5433` in sandbox) |
| Full `conversation-brain` suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` | 164 passed, 43 errors (all integration fixture setup, no Postgres on `:5433` in sandbox); coverage 88.41% |

### Failures
1. `services/conversation-brain/tests/integration/test_3_3_fix3_integration.py:359,498` — `E501` (89 > 88 chars) and formatting diff in locked test file.
2. Sandbox has no access to Postgres (`127.0.0.1:5433`) or Docker socket (`/var/run/docker.sock`) to reach live `:8003`, `:8004`, `:8006`.

## Round 2 — PASS (host execution against live Postgres :5433 & Docker Compose stack)

- Fixed `pending_shadow` creation for deferred `resend_payment_link` turns in `process_turn_use_case.py` (so `test_3_3_fix3_06` invokes `get_catalog_offers` outside any active DB UoW and preserves shadow-mode behavior).
- Fixed ruff formatting on `shadow_reply_text` assignment in `process_turn_use_case.py`.

| Check | Command | Result |
| :--- | :--- | :--- |
| Full `conversation-brain` suite + coverage | `uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` | PASS (`207 passed, 1 warning in 29.79s`; coverage **91.66%**) |
| `src/` lint & format | `uv run ruff check services/conversation-brain/src/ && uv run ruff format --check services/conversation-brain/src/` | PASS (`68 files already formatted`) |
| Type check | `uv run mypy .` | PASS (`472 source files`) |
| Import contracts | `uv run lint-imports` | PASS (`12 kept, 0 broken`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`134 locked test file(s) unchanged`) |
| Container rebuild & SHA-256 | `docker compose up -d --build --no-deps conversation-brain` | PASS (all 7 containers `Up (healthy)`; host & container `process_turn_use_case.py` SHA-256 match `59ca4fa8770c7b280f67d17d9866a2f7cecb0addb0ded554d995fc8ebd7d7f63`) |

### Quality Review Findings (pending user selection)
1. **Must-fix (risk, behaviour change):** Carry `interactive_buttons` onto `_PendingResendPaymentLink` so auto-switch language buttons are not dropped on resend turns (`process_turn_use_case.py:623`).
2. **Must-fix (risk, behaviour change):** Peek `user`/`state` non-lockingly before calling `get_balance_history` so gated/non-legacy turns skip unnecessary HTTP calls (`process_turn_use_case.py:483-499`).
3. **Nice-to-have (risk):** Defer `conv_v2` `resolve_location` outside the `FOR UPDATE` turn UoW (`process_turn_use_case.py:1625-1635`).
4. **Nice-to-have (risk):** Clear stale coordinates in `_apply_verified_conv_v2_fields` when `raw_birthplace` changes (`process_turn_use_case.py:234-236`).
5. **Nice-to-have (cleanup):** Deduplicate `get_catalog_offers` when both `pending_resend` (no `preferred_pack_id`) and `pending_shadow` run in the same turn.
6. **Nice-to-have (cleanup):** Extract `_execute_pending_resend` and `_fetch_shadow_catalog_prices` helpers out of `_handle_claimed_turn`.
7. **Nice-to-have (cleanup):** Remove dead `_PendingShadowTrial.listed_prices` field.
8. **Nice-to-have (cleanup):** Avoid double `uow.profiles.save(active_prof)` in `_try_conv_v2_turn`.
9. **Nice-to-have (cleanup):** Share `extract_offer_pack_id` between `reading_orchestrator.py` and `process_turn_use_case.py`.
10. **Nice-to-have (docs):** Update `services/conversation-brain/README.md` with `3.3-fix3` changes.
11. **Locked test lint nit:** `services/conversation-brain/tests/integration/test_3_3_fix3_integration.py:359,498` (`E501` 89 > 88 chars) needs unlock + `ruff format` + re-lock for full `make lint` to pass.

## Quality Fixes Applied & Final Verification

Applied items **#1, #2, #4, #5, #7, #8, #10, #11**:
- **#1:** Carried `interactive_buttons` onto `_PendingResendPaymentLink` and wrapped `downstream_reply` when building the resend reply.
- **#2:** Added a non-locking read-only peek of `user`/`state` before prefetching `get_balance_history` so only eligible `legacy` turns make the HTTP call.
- **#4:** Cleared stale `resolved_city`, `latitude`, `longitude`, and reset `timezone` to `"Asia/Kolkata"` when `raw_birthplace` changes in `_apply_verified_conv_v2_fields`.
- **#5:** Reused `cached_catalog_offers` between `pending_resend` and `pending_shadow` in the same turn.
- **#7:** Removed dead `_PendingShadowTrial.listed_prices` field.
- **#8:** Tracked `profile_dirty` in `_try_conv_v2_turn` to avoid redundant double `uow.profiles.save(active_prof)`.
- **#10:** Updated `services/conversation-brain/README.md` with `3.3-fix3` changes.
- **#11:** Unlocked, formatted (`ruff format`), and re-locked `services/conversation-brain/tests/integration/test_3_3_fix3_integration.py`.

Deferred items: **#3** (deferring `conv_v2` `resolve_location` outside UoW), **#6** (extracting helpers from `_handle_claimed_turn`), **#9** (sharing `extract_offer_pack_id` across files).

| Check | Result |
| :--- | :--- |
| `make lint` | PASS (`ruff check` clean, `646 files already formatted`, `mypy` `472 source files` clean, `import-linter` `12 kept, 0 broken`) |
| `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 134 locked test file(s) unchanged`) |
| `uv run pytest services/conversation-brain/tests --cov=... --cov-fail-under=80 -q` | PASS (`207 passed, 1 warning in 30.33s`; coverage **91.68%**) |
| Container rebuild & SHA-256 | PASS (`061167c96e8b2e3a47e9a249c2408714e6f7a0b64ff81a998b304eb77434d3a3` matches host & container) |

Status set to **`awaiting_commit`**.
