"""Unit tests for tools/eval-cli (cases 1.4#1, 1.4#2, 1.4#3, 1.4#4, 1.4#6, 1.4#7)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from eval_cli.cli import run_cli

PROVIDER_LEAK_TOKENS = (
    "anthropic",
    "openai",
    "gemini",
    "groq",
    "cerebras",
    "claude-",
    "gpt-4",
    "llama-3",
)


def _success_envelope(
    *,
    trace_id: str,
    result_text: str | None = "Warmth: 5/5. Clarity: 5/5.",
    result_json: dict[str, Any] | list[Any] | None = None,
    from_cache: bool = False,
    input_tokens: int = 120,
    output_tokens: int = 45,
    estimated_cost_usd_micros: int = 850,
    latency_ms: int = 210,
    extra_envelope: dict[str, Any] | None = None,
    extra_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "result_text": result_text,
        "result_json": result_json,
        "from_cache": from_cache,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "estimated_cost_usd_micros": estimated_cost_usd_micros,
        "latency_ms": latency_ms,
    }
    if extra_data:
        data.update(extra_data)
    envelope: dict[str, Any] = {
        "schema_version": "1.0",
        "status": "Success",
        "data": data,
        "error": None,
        "trace_id": trace_id,
    }
    if extra_envelope:
        envelope.update(extra_envelope)
    return envelope


async def test_1_4_1_single_prompt_offline_evaluation_success() -> None:
    """1.4#1: Single-prompt CLI sends Offline evaluation request & outputs JSON."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        trace_id = request.headers.get("X-Trace-Id", "trc_missing")
        return httpx.Response(
            200,
            json=_success_envelope(
                trace_id=trace_id,
                result_text="Evaluation score: 9/10",
                input_tokens=110,
                output_tokens=32,
                estimated_cost_usd_micros=640,
                latency_ms=175,
            ),
        )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli(
        [
            "--llm-url",
            "http://llm:8003",
            "--instructions",
            "Evaluate tone and clarity.",
            "--input",
            "Namaste, agla mahina shubh rahega.",
        ],
        env={"INTERNAL_API_KEY": "test-eval-key-141"},
        transport=httpx.MockTransport(handler),
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 0, f"stderr={stderr.getvalue()}"
    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert req.url.path == "/v1/generate"
    assert req.headers["X-Caller-Service"] == "eval-cli"
    assert req.headers["X-Internal-Api-Key"] == "test-eval-key-141"
    trace_id = req.headers.get("X-Trace-Id", "")
    assert trace_id.startswith("trc_")

    body = json.loads(req.content.decode("utf-8"))
    assert body["task_type"] == "evaluation"
    assert body["execution_mode"] == "Offline"
    assert body["source_tag"] == "eval-cli"
    assert body["instructions"] == "Evaluate tone and clarity."
    assert body["inputs"] == [
        {"role": "user", "content": "Namaste, agla mahina shubh rahega."}
    ]

    output = json.loads(stdout.getvalue())
    assert output["status"] == "Success"
    assert output["result_text"] == "Evaluation score: 9/10"
    assert output["input_tokens"] == 110
    assert output["output_tokens"] == 32
    assert output["estimated_cost_usd_micros"] == 640
    assert output["latency_ms"] == 175
    assert output["trace_id"] == trace_id


async def test_1_4_2_batch_jsonl_plain_and_structured_json(tmp_path: Path) -> None:
    """1.4#2: JSONL --input-file submits plain_text + structured_json cases."""
    schema = {
        "type": "object",
        "required": ["score", "verdict"],
        "properties": {
            "score": {"type": "integer"},
            "verdict": {"type": "string"},
        },
    }
    input_file = tmp_path / "cases.jsonl"
    output_file = tmp_path / "results.jsonl"
    input_rows = [
        {
            "instructions": "Evaluate warmth.",
            "inputs": [{"role": "user", "content": "Case 1 text"}],
            "expected_output_format": "plain_text",
        },
        {
            "instructions": "Return structured score.",
            "inputs": [{"role": "user", "content": "Case 2 text"}],
            "expected_output_format": "structured_json",
            "output_schema": schema,
            "allow_response_caching": True,
            "custom_time_limit_sec": 30,
        },
    ]
    input_file.write_text(
        "\n".join(json.dumps(row) for row in input_rows) + "\n",
        encoding="utf-8",
    )

    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        trace_id = request.headers["X-Trace-Id"]
        if len(captured_bodies) == 1:
            return httpx.Response(
                200,
                json=_success_envelope(
                    trace_id=trace_id,
                    result_text="Warm and respectful.",
                    result_json=None,
                ),
            )
        return httpx.Response(
            200,
            json=_success_envelope(
                trace_id=trace_id,
                result_text=None,
                result_json={"score": 5, "verdict": "pass"},
            ),
        )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli(
        [
            "--llm-url",
            "http://llm:8003",
            "--input-file",
            str(input_file),
            "--output-file",
            str(output_file),
        ],
        env={"INTERNAL_API_KEY": "test-eval-key-142"},
        transport=httpx.MockTransport(handler),
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 0, f"stderr={stderr.getvalue()}"
    assert len(captured_bodies) == 2

    first, second = captured_bodies
    for payload in (first, second):
        assert payload["task_type"] == "evaluation"
        assert payload["execution_mode"] == "Offline"
        assert payload["source_tag"] == "eval-cli"

    assert first["expected_output_format"] == "plain_text"
    assert second["expected_output_format"] == "structured_json"
    assert second["output_schema"] == schema
    assert second["allow_response_caching"] is True
    assert second["custom_time_limit_sec"] == 30

    out_lines = [
        line
        for line in output_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(out_lines) == 2
    out_1 = json.loads(out_lines[0])
    out_2 = json.loads(out_lines[1])
    assert out_1["status"] == "Success"
    assert out_1["result_text"] == "Warm and respectful."
    assert out_2["status"] == "Success"
    assert out_2["result_json"] == {"score": 5, "verdict": "pass"}


async def test_1_4_3_forward_compatible_envelope_and_zero_leak() -> None:
    """1.4#3: Extra envelope/data fields ignored; zero provider/model/key leaks."""
    secret_key = "test-eval-key-143"

    def handler(request: httpx.Request) -> httpx.Response:
        trace_id = request.headers["X-Trace-Id"]
        return httpx.Response(
            200,
            json=_success_envelope(
                trace_id=trace_id,
                result_text="Clean evaluation output.",
                extra_envelope={"extra_future_field": "v2-metadata"},
                extra_data={"extra_future_field": {"nested": 42}},
            ),
        )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli(
        [
            "--llm-url",
            "http://llm:8003",
            "--instructions",
            "Evaluate clarity.",
            "--input",
            "Sample response.",
        ],
        env={"INTERNAL_API_KEY": secret_key},
        transport=httpx.MockTransport(handler),
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 0, f"stderr={stderr.getvalue()}"
    combined_lower = (stdout.getvalue() + "\n" + stderr.getvalue()).lower()
    assert secret_key not in stdout.getvalue()
    assert secret_key not in stderr.getvalue()
    for forbidden in PROVIDER_LEAK_TOKENS:
        assert forbidden not in combined_lower, f"Leaked {forbidden!r} in CLI output"
    parsed = json.loads(stdout.getvalue())
    assert parsed["status"] == "Success"
    assert parsed["result_text"] == "Clean evaluation output."


async def test_1_4_4_invalid_cli_inputs_exit_2_without_http(tmp_path: Path) -> None:
    """1.4#4: Invalid CLI inputs exit 2, print stderr error, and make 0 HTTP calls."""
    http_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(200, json=_success_envelope(trace_id="trc_unexpected"))

    malformed_jsonl = tmp_path / "malformed.jsonl"
    malformed_jsonl.write_text("{not valid json\n", encoding="utf-8")

    empty_inputs_jsonl = tmp_path / "empty_inputs.jsonl"
    empty_inputs_jsonl.write_text(
        json.dumps({"instructions": "Grade this.", "inputs": []}) + "\n",
        encoding="utf-8",
    )

    invalid_invocations: list[tuple[str, list[str], dict[str, str]]] = [
        (
            "missing_api_key",
            [
                "--llm-url",
                "http://llm:8003",
                "--instructions",
                "Evaluate.",
                "--input",
                "Hello",
            ],
            {},
        ),
        (
            "blank_instructions",
            [
                "--llm-url",
                "http://llm:8003",
                "--instructions",
                "   ",
                "--input",
                "Hello",
            ],
            {"INTERNAL_API_KEY": "valid-key"},
        ),
        (
            "blank_input",
            [
                "--llm-url",
                "http://llm:8003",
                "--instructions",
                "Evaluate.",
                "--input",
                "  \t ",
            ],
            {"INTERNAL_API_KEY": "valid-key"},
        ),
        (
            "structured_json_without_schema",
            [
                "--llm-url",
                "http://llm:8003",
                "--instructions",
                "Evaluate.",
                "--input",
                "Hello",
                "--format",
                "structured_json",
            ],
            {"INTERNAL_API_KEY": "valid-key"},
        ),
        (
            "malformed_jsonl",
            [
                "--llm-url",
                "http://llm:8003",
                "--input-file",
                str(malformed_jsonl),
            ],
            {"INTERNAL_API_KEY": "valid-key"},
        ),
        (
            "empty_inputs_array",
            [
                "--llm-url",
                "http://llm:8003",
                "--input-file",
                str(empty_inputs_jsonl),
            ],
            {"INTERNAL_API_KEY": "valid-key"},
        ),
    ]

    for label, argv, env in invalid_invocations:
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = await run_cli(
            argv,
            env=env,
            transport=httpx.MockTransport(handler),
            stdout=stdout,
            stderr=stderr,
        )
        assert exit_code == 2, f"{label}: expected exit 2, got {exit_code}"
        assert stderr.getvalue().strip(), f"{label}: expected stderr validation message"
        assert http_calls == 0, f"{label}: expected 0 HTTP calls, got {http_calls}"


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda req: httpx.ConnectError("connection refused", request=req),
        lambda req: httpx.ReadTimeout("timed out waiting for llm", request=req),
    ],
    ids=["connect_error", "read_timeout"],
)
async def test_1_4_6_transport_error_single_attempt_no_blind_retry(
    exc_factory: Any,
) -> None:
    """1.4#6: ConnectError / ReadTimeout performs exactly 1 attempt & exits 1."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise exc_factory(request)

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli(
        [
            "--llm-url",
            "http://llm:8003",
            "--instructions",
            "Evaluate.",
            "--input",
            "Hello",
        ],
        env={"INTERNAL_API_KEY": "test-eval-key-146"},
        transport=httpx.MockTransport(handler),
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    assert attempts == 1, f"Expected exactly 1 attempt (D-014), got {attempts}"
    combined = stdout.getvalue() + "\n" + stderr.getvalue()
    assert combined.strip()
    assert "Traceback" not in combined


async def test_1_4_7_internal_api_key_never_leaks_in_success_or_failures(
    tmp_path: Path,
) -> None:
    """1.4#7: INTERNAL_API_KEY never appears in stdout, stderr, or --output-file."""
    secret = "super-secret-eval-key-999"

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=_success_envelope(trace_id=request.headers["X-Trace-Id"])
        )

    def err_401_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "schema_version": "1.0",
                "status": "Unauthorized",
                "data": None,
                "error": {"code": "UNAUTHORIZED", "message": "Bad internal key"},
                "trace_id": request.headers["X-Trace-Id"],
            },
        )

    def err_503_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "All Providers Failed",
                "data": None,
                "error": {
                    "code": "ALL_PROVIDERS_FAILED",
                    "message": "Offline chain exhausted",
                },
                "trace_id": request.headers["X-Trace-Id"],
            },
        )

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    scenarios: list[tuple[str, Any, int]] = [
        ("success_200", ok_handler, 0),
        ("error_401", err_401_handler, 1),
        ("error_503", err_503_handler, 1),
        ("timeout", timeout_handler, 1),
    ]

    for label, handler, expected_exit in scenarios:
        out_file = tmp_path / f"{label}.jsonl"
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = await run_cli(
            [
                "--llm-url",
                "http://llm:8003",
                "--instructions",
                "Evaluate.",
                "--input",
                "Test input.",
                "--output-file",
                str(out_file),
            ],
            env={"INTERNAL_API_KEY": secret},
            transport=httpx.MockTransport(handler),
            stdout=stdout,
            stderr=stderr,
        )
        assert exit_code == expected_exit, f"{label}: unexpected exit {exit_code}"
        assert secret not in stdout.getvalue(), f"{label}: key leaked in stdout"
        assert secret not in stderr.getvalue(), f"{label}: key leaked in stderr"
        if out_file.exists():
            assert secret not in out_file.read_text(encoding="utf-8"), (
                f"{label}: key leaked in output-file"
            )
