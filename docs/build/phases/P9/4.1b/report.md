# Task Report — 4.1b (`messaging-gateway` Inbound Validation, Async Media Relay, Burst Settling & Parallel STT)

## Result (Post-Quality Verification)
- **Unit tests:** PASS (`32 passed`, `uv run pytest services/messaging-gateway/tests/unit/ -v` via combined suite)
- **Contract tests:** PASS (`15 passed`)
- **Integration tests (Postgres `:5433`):** PASS (`8 passed`, `4.1a` + `4.1b`)
- **Combined `messaging-gateway` suite + coverage:** PASS (`55 passed in 6.65s`; `92%` coverage across `messaging_gateway.domain` + `messaging_gateway.application`, threshold `>=80%`)
- **Ruff check & format:** PASS (`All checks passed!`, `53 files already formatted`)
- **Mypy strict (`services/messaging-gateway/src`):** PASS (`0 errors in 43 source files`)
- **Mypy (monorepo):** PASS (`0 errors in 521 source files`)
- **Import-linter:** PASS (`Contracts: 14 kept, 0 broken.`)
- **Test lock:** PASS (`OK: 141 locked test file(s) unchanged`)

## Rounds
- **Pre-implementation:** With user approval, unlocked and updated `FakeGatewayUnitOfWork` in `test_4_1b_inbound_burst_stt_unit.py` to implement the new `WorkerBurstRepository` and `OutboxRepository` methods; re-locked.
- **Round 1 (FAIL):** `32/32` unit, `15/15` contract, `4/4` `4.1b` isolated integration passed (`92%` coverage). Fixed `mypy --strict` narrowing in `media_storage_client.py` and `voice_speech_client.py`, plus `ruff` formatting in `src/`. With user approval, unlocked `tests/integration/conftest.py` (added `service_config` reset between tests so `4.1a-16` doesn't leak `approved_only` into `4.1b-21..23`) and formatted/wrapped the 3 `4.1b` test files; re-locked.
- **Round 2 (FAIL):** All `55/55` `messaging-gateway` tests passed (`93%` coverage); repo-wide `mypy .` failed due to invariant `GatewayUnitOfWork` protocol breaking locked `4.1a` fake. Split `WorkerBurstRepository`, `OutboxEventLike`, and `WorkerGatewayUnitOfWork` with read-only `@property` and covariant `Sequence[OutboxEventLike]` in `ports/repositories.py`.
- **Round 3 (PASS):** All `55` `messaging-gateway` tests, `infra#2`, `shared#9`, `infra#6b`, `mypy .`, `mypy --strict`, `ruff`, `lint-imports`, and `tests_lock.py check` passed.
- **Quality review & post-quality verification (PASS):** Applied all 10 findings (#1–#10): stale snapshot re-read in `fetch_voice_media_use_case.py`, fresh `self._clock()` after external HTTP calls, atomic `failed` + lease in `claim_due_bursts`, alert-before-notice with `send_notice_best_effort`, shared `adapters/clients/_http.py`, `shared.alerts.build_alert_sink`, `application/_helpers.py`, updated `README.md`, batched `burst_items` query, and `OutboxStatus` enum. Re-verified `55 passed` (`92%` coverage), `mypy .` (521 files), `mypy --strict` (43 files), `ruff`, `lint-imports`, and `tests_lock.py check`.

## Human Checks
1. **DEFERRED post-P9 (`4.1b-25`):** With real WhatsApp Cloud API credentials configured in `.env`, send a WhatsApp text, voice note, interactive tap, and image to the test number — expect signature verification, voice persistence to `media-storage`, burst settling + STT, turn forwarding to `conversation-brain`, and polite notice for the image.

## Not Done
- Real WhatsApp Cloud API human verification (`4.1b-25`, held until post-P9).
- Full monorepo pytest outside `services/messaging-gateway/tests/` during post-quality pass (Round 2 ran full suite; only `services/messaging-gateway/tests/` + repo `mypy .` + `lint-imports` were re-run after quality fixes).
- Outbound `POST /v1/messages`, 24h window, typing/reachability, delivery receipts, metrics, `03:00 IST` pruning worker, `Dockerfile`, and Docker Compose wiring (Task **4.2**).
