---
doc: modules/eval-cli
title: eval-cli
kind: module
covers:
  - tools/**
verified: true
---

# eval-cli

## 1. Purpose
`eval-cli` is a Python command-line client package (`version = "0.1.0"`) for running offline evaluations against the Shubhmanglam LLM Service via `POST /v1/generate`. [tools/eval-cli/pyproject.toml:1-4] [tools/eval-cli/src/eval_cli/client.py:1-1]

It fixes every outgoing request to `task_type="evaluation"`, `execution_mode="Offline"`, and `source_tag="eval-cli"`. [tools/eval-cli/src/eval_cli/schemas.py:66-68]

It registers the console script `eval-cli = "eval_cli.cli:entrypoint"`. [tools/eval-cli/pyproject.toml:12-13]

## 2. Responsibilities and behaviour
- The CLI parses arguments with `_CliArgumentParser`, which overrides `error` to raise `EvalInputValidationError` instead of exiting directly. [tools/eval-cli/src/eval_cli/cli.py:28-32]
- The CLI validates `INTERNAL_API_KEY` (or `--api-key`), `LLM_BASE_URL` (or `--llm-url`, defaulting to `DEFAULT_LLM_URL`), finite positive `--timeout`, `--output-file`, and input flags upfront before creating an HTTP client; any `EvalInputValidationError` writes `Validation error: ...` to `err_stream` and returns exit code `2`. [tools/eval-cli/src/eval_cli/cli.py:73-73] [tools/eval-cli/src/eval_cli/cli.py:127-189]
- The CLI rejects combining `--input-file` with any single-prompt flag (`--instructions`, `--input`, `--format`, `--schema-file`, `--allow-cache`, `--time-limit`). [tools/eval-cli/src/eval_cli/cli.py:157-170]
- In single-prompt mode, `load_single_case` builds one `EvalCaseInput` with a single `user` `ChatMessage`, requires non-blank `--instructions` and `--input`, and requires `--schema-file` when `expected_output_format == "structured_json"`. [tools/eval-cli/src/eval_cli/runner.py:43-80]
- In batch mode, `load_jsonl_cases` reads UTF-8 text from `input_file`, skips blank lines, parses each line as a JSON object, validates it with `EvalCaseInput.model_validate`, and raises `EvalInputValidationError` if no cases are present. [tools/eval-cli/src/eval_cli/runner.py:83-121]
- `HttpLlmEvalClient.evaluate` sends exactly one POST request to `"/v1/generate"` with a fresh `trace_id = generate_id("trc_")` in header `X-Trace-Id` and the `GenerateRequestPayload` dumped with `mode="json"` and `exclude_none=True`. [tools/eval-cli/src/eval_cli/client.py:55-67]
- Comment states: `Send exactly one POST /v1/generate request (no blind retry per D-014).` [tools/eval-cli/src/eval_cli/client.py:56-56]
- `HttpLlmEvalClient._redact` replaces exact occurrences of `self._internal_api_key` with `[REDACTED]` in returned `trace_id`, `status`, `error_detail.code`, and `error_detail.message` strings. [tools/eval-cli/src/eval_cli/client.py:50-53] [tools/eval-cli/src/eval_cli/client.py:112-112] [tools/eval-cli/src/eval_cli/client.py:141-148]
- `run_cases` executes validated cases sequentially, writes one formatted error line to `stderr` for each result whose `status != "Success"`, serializes every `EvalCaseResult` as JSONL via `model_dump_json()`, writes to `output_file` or `stdout`, and returns `0` if all results have `status == "Success"` else `1`. [tools/eval-cli/src/eval_cli/runner.py:150-180]
- Response and input Pydantic models configure `ConfigDict(extra="ignore")` so unknown extra fields are dropped. [tools/eval-cli/src/eval_cli/schemas.py:13-13] [tools/eval-cli/src/eval_cli/schemas.py:29-29] [tools/eval-cli/src/eval_cli/schemas.py:64-64] [tools/eval-cli/src/eval_cli/schemas.py:95-95] [tools/eval-cli/src/eval_cli/schemas.py:109-109] [tools/eval-cli/src/eval_cli/schemas.py:119-119] [tools/eval-cli/src/eval_cli/schemas.py:131-131]
- The package re-exports its public symbols via `__all__` in `tools/eval-cli/src/eval_cli/__init__.py`. [tools/eval-cli/src/eval_cli/__init__.py:16-30]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `DEFAULT_LLM_URL` | const | `"http://llm:8003"` | Default base URL when `--llm-url` and `LLM_BASE_URL` are unset | [tools/eval-cli/src/eval_cli/cli.py:24-24] [tools/eval-cli/src/eval_cli/cli.py:44-46] |
| `DEFAULT_TIMEOUT_SECONDS` | const | `130.0` | Default HTTP client timeout in seconds | [tools/eval-cli/src/eval_cli/cli.py:25-25] |
| `run_cli` | async function | `(argv: Sequence[str], *, env: Mapping[str, str] \| None = None, transport: httpx.AsyncBaseTransport \| None = None, stdout: TextIO \| None = None, stderr: TextIO \| None = None) -> int` | Parses args, validates config/inputs, runs cases via `HttpLlmEvalClient`, returns exit code `0`, `1`, or `2` | [tools/eval-cli/src/eval_cli/cli.py:110-203] |
| `main` | function | `(argv: Sequence[str] \| None = None, *, env: Mapping[str, str] \| None = None, transport: httpx.AsyncBaseTransport \| None = None, stdout: TextIO \| None = None, stderr: TextIO \| None = None) -> int` | Runs `run_cli` via `asyncio.run`, defaulting `argv` to `sys.argv[1:]` | [tools/eval-cli/src/eval_cli/cli.py:206-224] |
| `entrypoint` | function | `() -> None` | Console script entrypoint calling `raise SystemExit(main())` | [tools/eval-cli/src/eval_cli/cli.py:227-229] |
| `LlmEvalClient` | Protocol | `evaluate(case: EvalCaseInput) -> EvalCaseResult`, `aclose() -> None` | Structural port for executing a single offline evaluation request | [tools/eval-cli/src/eval_cli/client.py:21-26] |
| `HttpLlmEvalClient` | class | `(*, base_url: str, internal_api_key: str, timeout_seconds: float = 130.0, transport: httpx.AsyncBaseTransport \| None = None, caller_service: str = "eval-cli")` | Async context-managed `SharedHttpClient` wrapper sending single-attempt `POST /v1/generate` requests | [tools/eval-cli/src/eval_cli/client.py:29-162] |
| `EvalInputValidationError` | class | `(ValueError)` | Raised when CLI arguments or input files fail upfront validation | [tools/eval-cli/src/eval_cli/runner.py:16-17] |
| `load_single_case` | function | `(*, instructions: str \| None, user_input: str \| None, expected_output_format: Literal["plain_text", "structured_json"], schema_file: str \| None, allow_cache: bool, time_limit: int \| None) -> EvalCaseInput` | Validates single-prompt flags and optional schema file into one `EvalCaseInput` | [tools/eval-cli/src/eval_cli/runner.py:43-80] |
| `load_jsonl_cases` | function | `(input_file: str) -> list[EvalCaseInput]` | Reads and validates all non-blank JSONL lines from `input_file` | [tools/eval-cli/src/eval_cli/runner.py:83-121] |
| `validate_output_file` | function | `(output_file: str) -> Path` | Rejects directories and creates parent directories via `mkdir(parents=True, exist_ok=True)` | [tools/eval-cli/src/eval_cli/runner.py:134-147] |
| `run_cases` | async function | `(cases: Sequence[EvalCaseInput], client: LlmEvalClient, *, output_file: str \| None, stdout: TextIO, stderr: TextIO) -> int` | Evaluates cases sequentially, logs failures to `stderr`, emits JSONL to `stdout` or `output_file`, returns `0` or `1` | [tools/eval-cli/src/eval_cli/runner.py:150-180] |
| `ChatMessage` | Pydantic model | `role: Literal["user", "assistant", "system"]`, `content: str` | Single prompt message; rejects empty or whitespace-only `content` | [tools/eval-cli/src/eval_cli/schemas.py:10-23] |
| `EvalCaseInput` | Pydantic model | `case_id`, `instructions`, `inputs`, `expected_output_format`, `output_schema`, `variability`, `max_output_length`, `custom_time_limit_sec`, `allow_response_caching` | Validated case input; requires non-blank `instructions`, `min_length=1` `inputs`, and `output_schema` when `expected_output_format == "structured_json"` | [tools/eval-cli/src/eval_cli/schemas.py:26-58] |
| `GenerateRequestPayload` | Pydantic model | `from_case(case: EvalCaseInput) -> GenerateRequestPayload` | `POST /v1/generate` body with fixed `task_type="evaluation"`, `execution_mode="Offline"`, `source_tag="eval-cli"` | [tools/eval-cli/src/eval_cli/schemas.py:61-89] |
| `GenerateDataResponse` | Pydantic model | `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms` | Payload inside `GenerateEnvelope` | [tools/eval-cli/src/eval_cli/schemas.py:92-103] |
| `GenerateErrorDetail` | Pydantic model | `code: str = "UNKNOWN_ERROR"`, `message: str = ""`, `details: dict[str, Any] \| None = None` | Error detail object inside response envelope and CLI output | [tools/eval-cli/src/eval_cli/schemas.py:106-113] |
| `GenerateEnvelopeResponse` | Pydantic model | `schema_version: str = "1.0"`, `status: str`, `data`, `error`, `trace_id` | Envelope model for `POST /v1/generate` responses | [tools/eval-cli/src/eval_cli/schemas.py:116-125] |
| `EvalCaseResult` | Pydantic model | `case_id`, `status`, `http_status`, `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms`, `trace_id`, `error` | Output record emitted one JSON object per line | [tools/eval-cli/src/eval_cli/schemas.py:128-144] |
| `__all__` | const | list of 13 exported names | Re-exports `ChatMessage`, `EvalCaseInput`, `EvalCaseResult`, `EvalInputValidationError`, `GenerateDataResponse`, `GenerateEnvelopeResponse`, `GenerateErrorDetail`, `GenerateRequestPayload`, `HttpLlmEvalClient`, `LlmEvalClient`, `entrypoint`, `main`, `run_cli` | [tools/eval-cli/src/eval_cli/__init__.py:16-30] |

Internal helpers not exported: `_CliArgumentParser` and `_build_parser` [tools/eval-cli/src/eval_cli/cli.py:28-107], `HttpLlmEvalClient._redact` [tools/eval-cli/src/eval_cli/client.py:50-53], `_load_schema_file` and `_format_error_line` [tools/eval-cli/src/eval_cli/runner.py:20-40] [tools/eval-cli/src/eval_cli/runner.py:124-131].

## 4. Data and state
NOT_IN_CODE: no database, ORM, migration, cache, or HTTP server code in tools/eval-cli/src. searched: grep "database|sqlalchemy|alembic|postgres|redis|server|fastapi" --path tools/eval-cli/src

### Files read and written
- Reads JSON Schema file as UTF-8 text when `schema_file` is passed (`_load_schema_file`). [tools/eval-cli/src/eval_cli/runner.py:20-23]
- Reads batch cases file as UTF-8 text when `input_file` is passed (`load_jsonl_cases`). [tools/eval-cli/src/eval_cli/runner.py:83-87]
- Creates parent directories (`mkdir(parents=True, exist_ok=True)`) and writes UTF-8 JSONL output when `output_file` is passed (`validate_output_file`, `run_cases`). [tools/eval-cli/src/eval_cli/runner.py:141-142] [tools/eval-cli/src/eval_cli/runner.py:169-173]

### Validated field constraints on `EvalCaseInput`
- `inputs`: `list[ChatMessage]` with `min_length=1`. [tools/eval-cli/src/eval_cli/schemas.py:33-33]
- `expected_output_format`: `Literal["plain_text", "structured_json"] = "plain_text"`. [tools/eval-cli/src/eval_cli/schemas.py:34-34]
- `variability`: `float | None = Field(default=None, ge=0.0, le=1.0)`. [tools/eval-cli/src/eval_cli/schemas.py:36-36]
- `max_output_length`: `int | None = Field(default=None, ge=1)`. [tools/eval-cli/src/eval_cli/schemas.py:37-37]
- `custom_time_limit_sec`: `int | None = Field(default=None, ge=1)`. [tools/eval-cli/src/eval_cli/schemas.py:38-38]
- `allow_response_caching`: `bool = False`. [tools/eval-cli/src/eval_cli/schemas.py:39-39]

## 5. Key flows

### Single-prompt evaluation
1. `entrypoint()` calls `main()`, which executes `run_cli` via `asyncio.run`. [tools/eval-cli/src/eval_cli/cli.py:216-229]
2. `run_cli` parses arguments, resolves `api_key`, `llm_url`, checks finite positive `args.timeout`, and validates `args.output_file` if provided. [tools/eval-cli/src/eval_cli/cli.py:123-155]
3. Because `args.input_file` is `None`, `run_cli` calls `load_single_case`, which loads optional `--schema-file` via `_load_schema_file` and returns one `EvalCaseInput`. [tools/eval-cli/src/eval_cli/cli.py:172-186] [tools/eval-cli/src/eval_cli/runner.py:62-78]
4. `run_cli` opens `HttpLlmEvalClient` as an async context manager and calls `run_cases`. [tools/eval-cli/src/eval_cli/cli.py:191-203]
5. `HttpLlmEvalClient.evaluate` calls `self._client.post("/v1/generate", headers={"X-Trace-Id": trace_id}, json=payload)` once. [tools/eval-cli/src/eval_cli/client.py:63-67]
6. When `response.status_code == 200`, `envelope.status == "Success"`, and `envelope.data is not None`, it returns an `EvalCaseResult` populated from `envelope.data` with `error=None`. [tools/eval-cli/src/eval_cli/client.py:113-132]
7. `run_cases` writes the serialized JSON line to `output_file` or `stdout` and returns `0`. [tools/eval-cli/src/eval_cli/runner.py:166-180]

### Batch JSONL evaluation
1. When `args.input_file` is set, `run_cli` rejects any single-prompt flag and calls `load_jsonl_cases(args.input_file)`. [tools/eval-cli/src/eval_cli/cli.py:157-171]
2. `load_jsonl_cases` validates all non-blank lines upfront before any HTTP call; on error it raises `EvalInputValidationError` and `run_cli` returns `2`. [tools/eval-cli/src/eval_cli/runner.py:93-121] [tools/eval-cli/src/eval_cli/cli.py:187-189]
3. `run_cases` awaits `client.evaluate(case)` sequentially for each case, emitting failure summaries to `stderr` for non-`"Success"` results. [tools/eval-cli/src/eval_cli/runner.py:160-164]
4. All results (both success and failure) are written as JSONL lines to `output_file` or `stdout`, returning `0` if every result succeeded else `1`. [tools/eval-cli/src/eval_cli/runner.py:166-180]

## 6. Dependencies

### Internal
- `shared.http_client.SharedHttpClient` (from workspace package `shared`) used to issue `POST /v1/generate`. [tools/eval-cli/src/eval_cli/client.py:1-1] [tools/eval-cli/src/eval_cli/client.py:9-9] [tools/eval-cli/src/eval_cli/client.py:42-48] [tools/eval-cli/pyproject.toml:9-9] [tools/eval-cli/pyproject.toml:15-16]
- `shared.ids.generate_id` used to generate `trc_` trace IDs. [tools/eval-cli/src/eval_cli/client.py:10-10] [tools/eval-cli/src/eval_cli/client.py:57-57]

### External
- `httpx>=0.28` used for `httpx.AsyncBaseTransport`, `httpx.TimeoutException`, and `httpx.HTTPError`. [tools/eval-cli/pyproject.toml:7-7] [tools/eval-cli/src/eval_cli/client.py:7-7] [tools/eval-cli/src/eval_cli/client.py:38-38] [tools/eval-cli/src/eval_cli/client.py:68-79]
- `pydantic>=2.14,<2.15` used for DTO models, validators, and `ValidationError` handling. [tools/eval-cli/pyproject.toml:8-8] [tools/eval-cli/src/eval_cli/schemas.py:7-7] [tools/eval-cli/src/eval_cli/client.py:8-8]
- Build backend: `hatchling` (`hatchling.build`) packaging `tools/eval-cli/src/eval_cli`, Python `>=3.13,<3.14`. [tools/eval-cli/pyproject.toml:5-5] [tools/eval-cli/pyproject.toml:18-23]

## 7. Configuration

### Environment variables
- `INTERNAL_API_KEY`: required unless `--api-key` is supplied; stripped before check; blank value exits `2`. [tools/eval-cli/src/eval_cli/cli.py:127-136] [tools/eval-cli/src/eval_cli/cli.py:187-189]
- `LLM_BASE_URL`: optional base URL overriding `DEFAULT_LLM_URL` (`"http://llm:8003"`) when `--llm-url` is not passed; blank value exits `2`. [tools/eval-cli/src/eval_cli/cli.py:24-24] [tools/eval-cli/src/eval_cli/cli.py:138-147] [tools/eval-cli/src/eval_cli/cli.py:187-189]

### CLI flags defined in `_build_parser`
- `--llm-url` (default `None`, falls back to `LLM_BASE_URL` or `http://llm:8003`). [tools/eval-cli/src/eval_cli/cli.py:43-47]
- `--api-key` (default `None`, falls back to `INTERNAL_API_KEY`). [tools/eval-cli/src/eval_cli/cli.py:48-55]
- `--instructions` (default `None`). [tools/eval-cli/src/eval_cli/cli.py:56-60]
- `--input` (`dest="user_input"`, default `None`). [tools/eval-cli/src/eval_cli/cli.py:61-66]
- `--input-file` (default `None`). [tools/eval-cli/src/eval_cli/cli.py:67-71]
- `--output-file` (default `None`). [tools/eval-cli/src/eval_cli/cli.py:72-76]
- `--format` (`dest="expected_output_format"`, choices `("plain_text", "structured_json")`, default `None`, coerced to `"plain_text"` in single-prompt mode). [tools/eval-cli/src/eval_cli/cli.py:77-83] [tools/eval-cli/src/eval_cli/cli.py:173-176]
- `--schema-file` (default `None`). [tools/eval-cli/src/eval_cli/cli.py:84-88]
- `--allow-cache` (`action="store_true"`, default `False`). [tools/eval-cli/src/eval_cli/cli.py:89-94]
- `--time-limit` (`type=int`, default `None`). [tools/eval-cli/src/eval_cli/cli.py:95-100]
- `--timeout` (`type=float`, default `DEFAULT_TIMEOUT_SECONDS` = `130.0`). [tools/eval-cli/src/eval_cli/cli.py:25-25] [tools/eval-cli/src/eval_cli/cli.py:101-106]

## 8. Errors and edge cases handled
- Validation errors (bad flags, missing/blank `INTERNAL_API_KEY` or `LLM_BASE_URL`, non-finite or `<= 0` `--timeout`, directory `--output-file` or unwritable parent, combined `--input-file` + single-prompt flags, unreadable/invalid JSON/non-object schema file, unreadable/invalid JSON/non-object/invalid-model/empty JSONL file, missing `--schema-file` for `structured_json`) raise `EvalInputValidationError`, print to `err_stream`, and return exit code `2` with no HTTP calls. [tools/eval-cli/src/eval_cli/cli.py:124-189] [tools/eval-cli/src/eval_cli/runner.py:20-121] [tools/eval-cli/src/eval_cli/runner.py:134-147]
- `httpx.TimeoutException` returns `EvalCaseResult` with `status="Timeout Error"`, `http_status=None`, and `error.code="REQUEST_TIMEOUT"`. [tools/eval-cli/src/eval_cli/client.py:68-78]
- `httpx.HTTPError` returns `EvalCaseResult` with `status="Transport Error"`, `http_status=None`, and `error.code="TRANSPORT_ERROR"` containing `type(exc).__name__`. [tools/eval-cli/src/eval_cli/client.py:79-92]
- Non-JSON or envelope-invalid responses (`ValueError`, `ValidationError`) return `EvalCaseResult` with `status="Invalid Response"`, `http_status=response.status_code`, and `error.code="INVALID_RESPONSE"`. [tools/eval-cli/src/eval_cli/client.py:94-110]
- Non-200 or non-`"Success"` envelopes (or `envelope.data is not None` false) return `EvalCaseResult` with redacted `status`, redacted `trace_id`, `http_status=response.status_code`, and redacted `error_detail.code`/`error_detail.message` (falling back to `f"HTTP_{response.status_code}"` when `envelope.error` is absent). [tools/eval-cli/src/eval_cli/client.py:113-116] [tools/eval-cli/src/eval_cli/client.py:134-152]
- `OSError` when writing `output_file` in `run_cases` writes an error message to `stderr` and returns exit code `1`. [tools/eval-cli/src/eval_cli/runner.py:174-176]
- NOT_IN_CODE: no retry loop, backoff, or sleep exists in eval-cli source. searched: grep "retry|backoff|sleep|retries" --path tools/eval-cli/src (only hit is the docstring stating no blind retry per D-014). [tools/eval-cli/src/eval_cli/client.py:56-56]

## 9. Tests
Commands documented in README (`uv run pytest tools/eval-cli/tests/unit tools/eval-cli/tests/contract`, `--cov=eval_cli --cov-fail-under=80`, integration tests, ruff, mypy). [tools/eval-cli/README.md:81-93]

- `tools/eval-cli/tests/unit/test_eval_cli.py`: `test_1_4_1_single_prompt_offline_evaluation_success`, `test_1_4_2_batch_jsonl_plain_and_structured_json`, `test_1_4_3_forward_compatible_envelope_and_zero_leak`, `test_1_4_4_invalid_cli_inputs_exit_2_without_http`, `test_1_4_6_transport_error_single_attempt_no_blind_retry`, `test_1_4_7_internal_api_key_never_leaks_in_success_or_failures`. [tools/eval-cli/tests/unit/test_eval_cli.py:62-62] [tools/eval-cli/tests/unit/test_eval_cli.py:127-127] [tools/eval-cli/tests/unit/test_eval_cli.py:229-229] [tools/eval-cli/tests/unit/test_eval_cli.py:273-273] [tools/eval-cli/tests/unit/test_eval_cli.py:379-379] [tools/eval-cli/tests/unit/test_eval_cli.py:422-422]
- `tools/eval-cli/tests/contract/test_eval_cli_contract.py`: `test_1_4_5_non_200_contract_statuses_surfaced_cleanly`. [tools/eval-cli/tests/contract/test_eval_cli_contract.py:12-12]
- `tools/eval-cli/tests/integration/test_eval_cli_llm_integration.py`: `test_1_4_8_eval_cli_offline_chain_budget_isolation_and_pii_zero`, `test_1_4_9_eval_cli_respects_offline_kill_switch`. [tools/eval-cli/tests/integration/test_eval_cli_llm_integration.py:94-94] [tools/eval-cli/tests/integration/test_eval_cli_llm_integration.py:287-287]

## 10. Unknowns and gaps
- UNKNOWN: Exact HTTP headers set, connection pooling, or timeout/retry behaviour inside `shared.http_client.SharedHttpClient` (outside this shard; README states `X-Internal-Api-Key` and `X-Caller-Service: eval-cli` are sent). [tools/eval-cli/src/eval_cli/client.py:9-9] [tools/eval-cli/README.md:5-8]
- UNKNOWN: Exact ID format generated by `shared.ids.generate_id` (outside this shard; README states `trc_<uuidv7>`). [tools/eval-cli/src/eval_cli/client.py:10-10] [tools/eval-cli/README.md:8-8]
- UNKNOWN: `HttpLlmEvalClient._redact` redacts `trace_id`, `status`, `error_detail.code`, and `error_detail.message`, but passes `error_detail.details` and `envelope.data` (`result_text`, `result_json`) through without calling `_redact`. [tools/eval-cli/src/eval_cli/client.py:50-53] [tools/eval-cli/src/eval_cli/client.py:112-124] [tools/eval-cli/src/eval_cli/client.py:141-145]
