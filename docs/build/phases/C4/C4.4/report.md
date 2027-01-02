# Task C4.4 Report — Decompose `bootstrap.py::build_container`

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- `services/messaging-gateway/src/messaging_gateway/bootstrap.py` (236 → 359 lines; `build_container` 126 → 46 lines with 3 private dataclass bundles and 6 private helpers)
- `docs/build/phases/C4/C4.4/plan.md` (blank line formatted by `uv run ruff format`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 2.56s`, `90%` total coverage, `bootstrap.py` `99%`)
- `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 0.86s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.14s`, run outside sandbox)
- `code_health.py --require bootstrap.py::build_container` → PASS (`long_function: 20 -> 19`, `complex: 10 -> 9`, `unused: 5 -> 0`)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Not run: full 21-test integration suite (gated at `C4.14`/`C4.15`).

## Quality Review Summary
- Verdict: `PASSED` — `bootstrap.py` `236 -> 359L`, `build_container` `126 -> 46L`, `code_health.py PASSED`, zero behaviour change.
- Verification by reviewer: `118 passed` unit/contract, `2 passed` golden integration (`:5433`), `ruff`/`lint-imports`/`mypy src`/`tests_lock.py`/`docker compose config` all passed.
- Minor cleanups/docs noted (not blocking; deferred to `C4.15` / optional follow-up): `_make_uow_factory` -> `functools.partial`; `_assemble_container` + 3 single-use bundles boilerplate; `change.md:103` helper list drift; `README.md:61` `FAKE_MEDIA_BASE_URL` default `"" -> None`.
- Risks carried forward (pre-existing, 0 introduced by `C4.4`): (1) 9 `mypy .` errors in locked `C4.1` `_golden_helpers.py` and `test_chg_004_golden_contract.py`; (2) `or` truthiness fallback in `_build_clients` for falsy injected fakes.

## Human Checks
None (`C4.15`).
