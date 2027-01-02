# Task C4.5 Report — Consolidate HTTP Helpers & Decompose `adapters/clients/`

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- `services/messaging-gateway/src/messaging_gateway/adapters/clients/_http.py` (+55/-1)
- `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py` (+80/-91 vs HEAD; incl. `C4.2` edit and `C4.2` quality-review cleanup restoring bounded `range(2)` loop and dropping dead initial `last_error`)
- `services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` (+15/-26)
- `services/messaging-gateway/src/messaging_gateway/adapters/clients/brain_client.py` (+11/-10)
- `docs/build/phases/C4/C4.5/plan.md` (markdown code block formatted by `uv run ruff format`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 2.60s`, `90%` total coverage; `_http.py` 100%, `brain_client.py` 100%, `voice_speech_client.py` 100%, `media_storage_client.py` 98%)
- `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 0.80s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.11s`, run outside sandbox)
- `code_health.py --require media_storage_client.py --require voice_speech_client.py` → PASS (`long_function: 20 -> 16`, `complex: 10 -> 9`, `unused: 5 -> 0`)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Not run: full 21-test integration suite (gated at `C4.14`/`C4.15`).

## Quality Review Summary
- Verdict: `PASSED` — `store_media_from_url` `53L -> 42L`, `download_temp_bytes` `57L -> 25L`, `transcribe` `58L -> 47L`, `code_health.py PASSED`, zero behaviour change.
- Risks carried forward (all pre-existing, 0 introduced by `C4.5`): (1) non-dict JSON `AttributeError` in `unpack_api_envelope`; (2) ignored per-call timeout when `http_client` is injected; (3) 9 `mypy .` errors in locked `C4.1` `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Cleanups/docs deferred: `SharedHttpClient` pooling/consistency (post-`CHG-004`); optional removal of unreachable `raise RuntimeError` in `download_temp_bytes`; `README.md:61` `FAKE_MEDIA_BASE_URL` default `"" -> None` (`C4.15`).

## Human Checks
None (`C4.15`).
