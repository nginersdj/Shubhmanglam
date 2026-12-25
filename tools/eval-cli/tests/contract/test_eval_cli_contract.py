"""Contract tests for tools/eval-cli against llm.yaml error envelopes (1.4#5)."""

from __future__ import annotations

import io

import httpx
import pytest
from eval_cli.cli import run_cli


@pytest.mark.parametrize(
    ("http_status", "llm_status", "error_code", "error_message"),
    [
        (401, "Unauthorized", "UNAUTHORIZED", "Invalid internal API key"),
        (403, "Forbidden", "FORBIDDEN", "Missing caller service header"),
        (
            422,
            "Invalid Input / Limit Exceeded",
            "INVALID_INPUT",
            "Input exceeds max_input_chars",
        ),
        (
            422,
            "Refused / Blocked by Provider",
            "PROVIDER_REFUSED",
            "Provider safety filter refused generation",
        ),
        (429, "Budget Exceeded", "BUDGET_EXCEEDED", "Offline daily budget reached"),
        (
            502,
            "Formatting Error",
            "FORMATTING_ERROR",
            "Structured JSON failed schema validation",
        ),
        (503, "Service Disabled", "SERVICE_DISABLED", "Offline mode is disabled"),
        (
            503,
            "All Providers Failed",
            "ALL_PROVIDERS_FAILED",
            "All providers in offline chain failed",
        ),
    ],
    ids=[
        "401_unauthorized",
        "403_forbidden",
        "422_invalid_input",
        "422_refused",
        "429_budget_exceeded",
        "502_formatting_error",
        "503_service_disabled",
        "503_all_providers_failed",
    ],
)
async def test_1_4_5_non_200_contract_statuses_surfaced_cleanly(
    http_status: int,
    llm_status: str,
    error_code: str,
    error_message: str,
) -> None:
    """1.4#5: Non-200 llm.yaml statuses surface status, error & trace_id; exit 1."""
    captured_trace_id: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        trace_id = request.headers["X-Trace-Id"]
        captured_trace_id.append(trace_id)
        return httpx.Response(
            http_status,
            json={
                "schema_version": "1.0",
                "status": llm_status,
                "data": None,
                "error": {"code": error_code, "message": error_message},
                "trace_id": trace_id,
            },
        )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli(
        [
            "--llm-url",
            "http://llm:8003",
            "--instructions",
            "Evaluate quality.",
            "--input",
            "Sample text.",
        ],
        env={"INTERNAL_API_KEY": "test-eval-contract-key"},
        transport=httpx.MockTransport(handler),
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    assert len(captured_trace_id) == 1
    combined = stdout.getvalue() + "\n" + stderr.getvalue()
    assert "Traceback" not in combined
    assert llm_status in combined
    assert error_code in combined or error_message in combined
    assert captured_trace_id[0] in combined
