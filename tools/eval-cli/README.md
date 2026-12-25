# `tools/eval-cli` — Offline Evaluation CLI

Minimal CLI client for running offline prompt evaluations against `services/llm` (`POST /v1/generate`) using `task_type="evaluation"`, `execution_mode="Offline"`, and `source_tag="eval-cli"`.

This package owns no HTTP server, endpoints, database tables, or Alembic migrations. Every request makes **exactly one** HTTP attempt (no blind caller retry loop, per `D-014`) and sends:
- `X-Internal-Api-Key: <key>`
- `X-Caller-Service: eval-cli`
- `X-Trace-Id: trc_<uuidv7>` (fresh per evaluation case)

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `INTERNAL_API_KEY` | *(required)* | Shared internal API key sent via `X-Internal-Api-Key`. Never printed or logged. Overridden by `--api-key`. |
| `LLM_BASE_URL` | `http://llm:8003` | Base URL for `services/llm` (container-internal default). Use `http://localhost:8003` from the host. Overridden by `--llm-url`. |
| `LLM_TEST_DATABASE_URL` | *(unset)* | Optional async Postgres DSN override for `tests/integration`. When unset, `tests/integration/conftest.py` creates and drops an isolated `db_llm_test_<pid>_<hex>` database using `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT` (default `localhost:5433`) so live `db_llm` is never truncated. Refuses `db_llm` unless `ALLOW_LIVE_DB_LLM_TESTS=1`. |

## CLI Flags

- `--llm-url <url>` — LLM service base URL (defaults to `LLM_BASE_URL` or `http://llm:8003`).
- `--api-key <key>` — Internal API key (defaults to `INTERNAL_API_KEY`). Prefer `INTERNAL_API_KEY` on shared/CI hosts because CLI arguments are visible in process lists and shell history.
- `--instructions <text>` — Evaluation instructions (single-prompt mode; non-blank).
- `--input <text>` — User prompt content to evaluate (single-prompt mode; non-blank).
- `--format plain_text|structured_json` — Expected output format (single-prompt mode; default: `plain_text`).
- `--schema-file <path>` — Path to JSON Schema object file (single-prompt mode; required when `--format structured_json`).
- `--allow-cache` — Forward `allow_response_caching: true` to `llm` (single-prompt mode). Note: `services/llm` seeds `evaluation` with `cache_enabled=False` by default, so caching only takes effect if enabled in `llm` admin config.
- `--time-limit <sec>` — Optional `custom_time_limit_sec` forwarded to `llm` (single-prompt mode; clamped by `llm` to `[5, request_ceiling_sec]`).
- `--input-file <path>` — JSONL file of evaluation cases (batch mode). Cannot be combined with single-prompt flags (`--instructions`, `--input`, `--format`, `--schema-file`, `--allow-cache`, `--time-limit`); set per-case fields in each JSONL line instead (exits `2` on conflict).
- `--output-file <path>` — Write JSONL output to a file (validated upfront; parent directories are created automatically) instead of `stdout`.
- `--timeout <sec>` — Finite HTTP client timeout in seconds (default: `130.0`, exceeding `llm`'s seeded `120s` `evaluation` request ceiling).

## Exit Codes

- `0` — All evaluation cases returned `status="Success"`.
- `1` — One or more cases failed (non-200 LLM contract status, malformed response, timeout, or transport error). Failed cases are summarized on `stderr` and still emitted in the JSONL output.
- `2` — Invalid CLI flags, missing `INTERNAL_API_KEY`, unwritable `--output-file`, or invalid JSONL/schema input (zero HTTP calls made).

## Usage Examples

### Help
```bash
uv run eval-cli --help
```

### Single Prompt
```bash
INTERNAL_API_KEY=change-me-internal-api-key \
  uv run eval-cli \
  --llm-url http://localhost:8003 \
  --instructions "Evaluate the following response for warmth and clarity." \
  --input "Namaste, aapki kundli dekh kar lagta hai ki agla mahina shubh rahega."
```

### Batch JSONL
```bash
INTERNAL_API_KEY=change-me-internal-api-key \
  uv run eval-cli \
  --llm-url http://localhost:8003 \
  --input-file cases.jsonl \
  --output-file results.jsonl
```

Blank lines in `cases.jsonl` are skipped. Each non-blank line must be a JSON object matching `EvalCaseInput`:
- Required: `instructions` (non-blank string), `inputs` (non-empty array of `{"role": "user"|"assistant"|"system", "content": "<non-blank>"}`).
- Optional: `case_id` (`string`), `expected_output_format` (`"plain_text"` | `"structured_json"`), `output_schema` (`object`, required for `"structured_json"`), `variability` (`0.0`–`1.0`), `max_output_length` (`>= 1`), `custom_time_limit_sec` (`>= 1`), `allow_response_caching` (`bool`, default `false`).

Example row:
```json
{"case_id":"c1","instructions":"Evaluate warmth.","inputs":[{"role":"user","content":"Namaste, agla mahina shubh rahega."}],"expected_output_format":"plain_text"}
```

Output is one JSON object per line (`stdout` or `--output-file`) with fields: `case_id`, `status`, `http_status`, `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms`, `trace_id`, `error` (`null` on success, otherwise `{"code", "message", "details"}`).

(`services/llm` seeds `evaluation` with `max_input_chars=120000`, `default_timeout_sec=60`, `request_ceiling_sec=120`, and `cache_enabled=False`.)

## Checks & Tests

Run from the monorepo root:

```bash
# Unit & contract tests (no Postgres required)
uv run pytest tools/eval-cli/tests/unit tools/eval-cli/tests/contract

# Coverage check (>=80% on eval_cli)
uv run pytest tools/eval-cli/tests/unit tools/eval-cli/tests/contract --cov=eval_cli --cov-fail-under=80

# Integration tests (requires Postgres 18 on POSTGRES_PORT, default 5433, with CREATE/DROP DATABASE privilege; uses isolated temp DB via conftest.py)
uv run pytest tools/eval-cli/tests/integration

# Lint, format, and strict typing
uv run ruff check tools/eval-cli
uv run ruff format --check tools/eval-cli
uv run mypy tools/eval-cli/src tools/eval-cli/tests
```
