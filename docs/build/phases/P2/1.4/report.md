# Task 1.4 — Report (`tools/eval-cli` Offline Evaluation CLI)

## Summary

- **Task:** `1.4` — `tools/eval-cli` Offline Evaluation CLI
- **Base commit:** `ac1b26d95a787031ad2372df9fe2ecb90c556989`
- **Status:** `awaiting_commit`

## Test Rounds

### Round 1 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 49 locked test file(s) unchanged`) |
| Lint / Format / Type / Imports | `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`) | PASS (0 issues; 4/4 contracts kept) |
| Task 1.4 unit & contract | `LLM_PROVIDER_MODE=fake uv run pytest tools/eval-cli/tests/unit tools/eval-cli/tests/contract -v --cov=eval_cli --cov-report=term-missing` | PASS (`15 passed in 0.40s`) |
| Task 1.4 integration (`db_llm`, fake providers) | `LLM_PROVIDER_MODE=fake STORAGE_MODE=fake uv run pytest tools/eval-cli/tests/integration -v` | PASS (`2 passed in 0.99s`: `1.4#8`, `1.4#9`) |
| Task 1.4 coverage (`>=80%`) | `LLM_PROVIDER_MODE=fake STORAGE_MODE=fake uv run pytest tools/eval-cli/tests --cov=eval_cli --cov-report=term-missing --cov-fail-under=80` | PASS (`17 passed`; `87.96%` coverage) |
| Full monorepo suite | `LLM_PROVIDER_MODE=fake STORAGE_MODE=fake uv run pytest -q` | PASS (`153 passed in 27.98s`) |

### Quality Review & Round 2 — PASS

Applied quality-review findings `#1` (reject conflicting single-prompt flags in `--input-file` mode), `#2` (upfront `--output-file` validation + `OSError` handling), `#3` (preserve `error.details`), `#4` (`--api-key` argv-exposure warning), `#5` (strip `api_key`/`llm_url` + finite `--timeout`), `#6` (consistent `trace_id` redaction), and `#8` (expanded `tools/eval-cli/README.md`). Deferred `#7` (locked test helper dedup across `services/llm/tests/`).

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 49 locked test file(s) unchanged`) |
| Ruff check | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`187 files already formatted`) |
| Type check (`--strict`) | `uv run mypy .` | PASS (`Success: no issues found in 157 source files`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 4 kept, 0 broken`) |
| Task 1.4 tests + coverage (`>=80%`) | `LLM_PROVIDER_MODE=fake uv run pytest tools/eval-cli/tests --cov=eval_cli --cov-fail-under=80 -q` | PASS (`17 passed in 1.21s`; `86.69%` coverage) |
| Full monorepo suite | `LLM_PROVIDER_MODE=fake uv run pytest -q` | PASS (`153 passed in 28.49s`) |
| CLI entrypoint smoke | `uv run eval-cli --help` | PASS (exit `0`) |

## Human Checks

### `1.4#10` — Docker Compose `eval-cli` → `llm` Container E2E Smoke Check — PASS
Verified live against running `postgres` + `llm` (`LLM_PROVIDER_MODE=fake`) Docker Compose containers on `http://localhost:8003`:
- Re-enabled `offline_mode_enabled: true` via `PATCH /v1/admin/config` and registered fake `groq` key via `PUT /v1/admin/provider-keys` (with `X-Operator-Id: op_smoke`).
- `INTERNAL_API_KEY=change-me-internal-api-key uv run eval-cli --llm-url http://localhost:8003 --instructions ... --input ...` exited `0` and returned `status="Success"`, `http_status=200`, `result_text="Namaste! Aapka din shubh ho."`, `input_tokens=120`, `output_tokens=40`, `estimated_cost_usd_micros=102`, `latency_ms=9`, `trace_id="trc_01a2af62-8593-71d9-8b2f-07d9eaa686e8"`, with zero provider/model/key leaks.
- `GET /v1/admin/metrics` (with `X-Admin-Api-Key` and `X-Operator-Id: op_smoke`) returned `by_task_type.evaluation: {"calls": 3, "spend_usd_micros": 102}` and `by_status.Success: 1`.

## Not Done / Deferred
- Quality finding `#7`: deduplicating `db_llm` integration test setup helpers shared with locked `services/llm/tests/integration/` files (deferred outside Task `1.4` scope).

## Suggested Commit Message
```
feat(eval-cli): implement offline evaluation CLI for llm service
```
