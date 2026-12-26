# Task 1.4 — Test Cases (`tools/eval-cli` Offline Evaluation CLI)

*Derived from `docs/tech/services/llm.md`, `docs/tech/contracts/api/llm.yaml`, `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/BUILD.md`, and `docs/build/phases/P2/card.md`.*

## Automated Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `1.4#1` | `AT-LLM-03`, `REQ-LLM-007`, `REQ-LLM-008`, `llm.md` §5.1, `llm.yaml`, `D-006`, `D-007` | `unit` | A fake `POST /v1/generate` responder returning `200` `GenerateEnvelope(status="Success")` and valid single-prompt CLI args (`--instructions`, `--input`) with `INTERNAL_API_KEY` set | `eval-cli` runs | Sends 1 `POST /v1/generate` request with headers `X-Caller-Service: eval-cli`, `X-Internal-Api-Key`, `X-Trace-Id` (`trc_...`) and JSON body `{task_type: "evaluation", execution_mode: "Offline", source_tag: "eval-cli", instructions, inputs: [{role: "user", content}]}`; outputs JSON result containing `status="Success"`, `result_text`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms`, `trace_id`; exits `0`. |
| `1.4#2` | `REQ-LLM-007`, `REQ-LLM-008`, `REQ-LLM-010`, `llm.md` §5.1, `llm.yaml` | `unit` | A JSONL `--input-file` with 2 cases: (1) `plain_text` prompt, (2) `structured_json` prompt with `output_schema`, `allow_response_caching: true`, and `custom_time_limit_sec: 30`; plus a fake `POST /v1/generate` responder | `eval-cli` runs with `--input-file` and `--output-file` | Submits both cases sequentially with `task_type="evaluation"`, `execution_mode="Offline"`, `source_tag="eval-cli"`, forwarding `expected_output_format`, `output_schema`, `allow_response_caching`, and `custom_time_limit_sec`; writes 2 JSONL output lines (including parsed `result_json` on case 2); exits `0`. |
| `1.4#3` | `REQ-LLM-003`, `REQ-LLM-004`, `00-baseline.md` §4, `D-008` | `unit` | A `200 Success` `GenerateEnvelope` response containing extra forward-compatible fields (`extra_future_field`) on both envelope and `data` | `eval-cli` parses and emits the response | Succeeds without error (`extra="ignore"` additive-only evolution) and emits zero provider names, model IDs, or API keys in output or logs. |
| `1.4#4` | `REQ-LLM-023`, `llm.md` §5.1, `llm.yaml` | `unit` | Invalid CLI inputs: (a) missing `INTERNAL_API_KEY`, (b) blank/whitespace `--instructions` or `--input`, (c) `--format structured_json` without `--schema-file`, (d) malformed JSONL line or empty `inputs` array in `--input-file` | `eval-cli` runs for each invalid input | Exits with code `2`, prints a clear validation error to `stderr`, and performs zero HTTP requests. |
| `1.4#5` | `REQ-LLM-004`, `REQ-LLM-020`, `REQ-LLM-024`, `REQ-LLM-026`, `llm.md` §5.1, `llm.yaml`, `D-006` | `contract` | Fake `POST /v1/generate` returning each non-200 contract status: `401 Unauthorized`, `403 Forbidden`, `422 Invalid Input / Limit Exceeded`, `422 Refused / Blocked by Provider`, `429 Budget Exceeded`, `502 Formatting Error`, `503 Service Disabled`, `503 All Providers Failed` | `eval-cli` runs against each response | Surfaces exact `status`, `error.code`/`message`, and `trace_id` cleanly (no raw traceback), exits with code `1`. |
| `1.4#6` | `REQ-LLM-016`, `llm.md` §3b, §9, `02-orchestration.md` §4, `D-014` | `unit` | Fake HTTP transport raising `httpx.ConnectError` or `httpx.ReadTimeout` | `eval-cli` runs | Performs **exactly 1** HTTP attempt (no blind caller retry loop per single-layer retry ownership `D-014`), emits sanitized transport/timeout error, and exits with code `1`. |
| `1.4#7` | `REQ-LLM-022`, `00-baseline.md` §5, `llm.md` §10 | `unit` | `INTERNAL_API_KEY="super-secret-eval-key-999"` on both a `200 Success` run and a `401`/`503`/timeout failure run | `eval-cli` runs and `stdout`, `stderr`, and `--output-file` are inspected | `"super-secret-eval-key-999"` never appears anywhere in `stdout`, `stderr`, or `--output-file`. |
| `1.4#8` | `AT-LLM-03`, `REQ-LLM-007`, `REQ-LLM-008`, `REQ-LLM-022`, `llm.md` §13, `P2/card.md` | `integration` | Real `llm` FastAPI app wired to real Postgres `db_llm` (`LLM_PROVIDER_MODE=fake` test double) with `evaluation` configured via `PATCH /v1/admin/config` to `live_chain=[anthropic/claude-sonnet-4-5, openai/gpt-4o]` and `offline_chain=[groq/llama-3.3-70b-versatile, cerebras/llama3.3-70b]`, plus active `Live` and `Offline` daily budget policies | `eval-cli` executes an evaluation prompt containing a distinctive marker string against the real `llm` app | `eval-cli` exits `0` with `status="Success"`, non-empty `result_text`, `estimated_cost_usd_micros > 0`, and zero provider/model/key fields in CLI output; `db_llm.llm_usage_logs` records `task_type="evaluation"`, `execution_mode="Offline"`, `source_tag="eval-cli"`, `caller_service="eval-cli"`, `provider_used="groq"` (Offline chain, never `anthropic`), and zero raw prompt/output text; `db_llm.llm_budget_counters` increments the `Offline` daily counter while leaving the `Live` daily counter at `0`. |
| `1.4#9` | `AT-LLM-03`, `REQ-LLM-026`, `llm.md` §5.1, §7.3 | `integration` | Real `llm` app + real Postgres `db_llm` (`LLM_PROVIDER_MODE=fake`) with `offline_mode_enabled=false` set via `PATCH /v1/admin/config` | `eval-cli` executes an evaluation prompt | `llm` returns `503 Service Disabled`, `eval-cli` exits with code `1` reporting `Service Disabled`, and zero fake provider calls are made. |

---

## Human Checks

### `1.4#10` — Docker Compose `eval-cli` → `llm` Container E2E Smoke Check
- **Source:** `AT-LLM-03`, `BUILD.md` Task 1.4, `docs/build/phases/P2/card.md`
- **Level:** `human`
- **Steps:**
  1. Ensure Postgres and the `llm` container are running in `fake` provider mode (no real vendor keys spent):
     ```bash
     export LLM_KEY_ENCRYPTION_KEY="$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
     LLM_PROVIDER_MODE=fake docker compose up -d --build postgres llm
     curl -sf http://localhost:8003/readyz
     ```
  2. Run `eval-cli` against the running `llm` container:
     ```bash
     INTERNAL_API_KEY=change-me-internal-api-key \
       uv run eval-cli \
       --llm-url http://localhost:8003 \
       --instructions "Evaluate the following response for warmth and clarity." \
       --input "Namaste, aapki kundli dekh kar lagta hai ki agla mahina shubh rahega."
     ```
  3. Inspect `GET /v1/admin/metrics` on `llm`:
     ```bash
     curl -sf -H "X-Admin-Api-Key: change-me-admin-api-key" \
       http://localhost:8003/v1/admin/metrics
     ```
- **Expected:**
  - Step 2 exits `0` and prints a JSON object with `"status": "Success"`, `"result_text"`, token/cost/latency fields, `"trace_id"`, and zero provider/model/key fields.
  - Step 3 shows `by_task_type.evaluation` incremented under `Offline` mode with no `Live` budget impact.

---

## Test Files (locked in `docs/build/test-lock.json`)
- `tools/eval-cli/tests/unit/test_eval_cli.py` (`1.4#1`, `1.4#2`, `1.4#3`, `1.4#4`, `1.4#6`, `1.4#7`)
- `tools/eval-cli/tests/contract/test_eval_cli_contract.py` (`1.4#5`)
- `tools/eval-cli/tests/integration/test_eval_cli_llm_integration.py` (`1.4#8`, `1.4#9`)
