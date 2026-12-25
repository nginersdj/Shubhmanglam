"""Application orchestration for loading, validating, and running eval cases."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, TextIO

from pydantic import ValidationError

from eval_cli.client import LlmEvalClient
from eval_cli.schemas import ChatMessage, EvalCaseInput, EvalCaseResult


class EvalInputValidationError(ValueError):
    """Raised when CLI arguments or input files fail upfront validation (exit 2)."""


def _load_schema_file(schema_file: str) -> dict[str, Any]:
    path = Path(schema_file)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EvalInputValidationError(
            f"Unable to read schema file '{schema_file}': {exc}"
        ) from exc

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise EvalInputValidationError(
            f"Schema file '{schema_file}' is not valid JSON: {exc.msg}"
        ) from exc

    if not isinstance(parsed, dict):
        raise EvalInputValidationError(
            f"Schema file '{schema_file}' must contain a JSON object."
        )
    return parsed


def load_single_case(
    *,
    instructions: str | None,
    user_input: str | None,
    expected_output_format: Literal["plain_text", "structured_json"],
    schema_file: str | None,
    allow_cache: bool,
    time_limit: int | None,
) -> EvalCaseInput:
    """Validate and construct a single EvalCaseInput from CLI flags."""
    if instructions is None or not instructions.strip():
        raise EvalInputValidationError(
            "--instructions is required and must not be empty or whitespace."
        )
    if user_input is None or not user_input.strip():
        raise EvalInputValidationError(
            "--input is required and must not be empty or whitespace."
        )

    output_schema: dict[str, Any] | None = None
    if schema_file is not None:
        output_schema = _load_schema_file(schema_file)
    elif expected_output_format == "structured_json":
        raise EvalInputValidationError(
            "--schema-file is required when --format is 'structured_json'."
        )

    try:
        return EvalCaseInput(
            instructions=instructions,
            inputs=[ChatMessage(role="user", content=user_input)],
            expected_output_format=expected_output_format,
            output_schema=output_schema,
            allow_response_caching=allow_cache,
            custom_time_limit_sec=time_limit,
        )
    except ValidationError as exc:
        raise EvalInputValidationError(str(exc)) from exc


def load_jsonl_cases(input_file: str) -> list[EvalCaseInput]:
    """Read and validate all evaluation cases from a JSONL file upfront."""
    path = Path(input_file)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EvalInputValidationError(
            f"Unable to read input file '{input_file}': {exc}"
        ) from exc

    cases: list[EvalCaseInput] = []
    for line_no, raw_line in enumerate(raw_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise EvalInputValidationError(
                f"Invalid JSON on line {line_no} of '{input_file}': {exc.msg}"
            ) from exc

        if not isinstance(parsed, dict):
            raise EvalInputValidationError(
                f"Line {line_no} of '{input_file}' must be a JSON object."
            )

        try:
            cases.append(EvalCaseInput.model_validate(parsed))
        except ValidationError as exc:
            raise EvalInputValidationError(
                f"Invalid evaluation case on line {line_no} of '{input_file}': {exc}"
            ) from exc

    if not cases:
        raise EvalInputValidationError(
            f"Input file '{input_file}' contains no evaluation cases."
        )
    return cases


def _format_error_line(result: EvalCaseResult) -> str:
    code = result.error.code if result.error is not None else "ERROR"
    message = result.error.message if result.error is not None else ""
    prefix = f"[{result.case_id}] " if result.case_id else ""
    return (
        f"{prefix}status={result.status} code={code} "
        f"trace_id={result.trace_id} message={message}\n"
    )


def validate_output_file(output_file: str) -> Path:
    """Validate that --output-file is not a directory and its parent is usable."""
    out_path = Path(output_file)
    if out_path.exists() and out_path.is_dir():
        raise EvalInputValidationError(
            f"--output-file '{output_file}' is a directory, not a file."
        )
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise EvalInputValidationError(
            f"Unable to prepare output directory for '{output_file}': {exc}"
        ) from exc
    return out_path


async def run_cases(
    cases: Sequence[EvalCaseInput],
    client: LlmEvalClient,
    *,
    output_file: str | None,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    """Execute validated cases sequentially, emit outputs, and return exit code."""
    results: list[EvalCaseResult] = []
    for case in cases:
        result = await client.evaluate(case)
        results.append(result)
        if result.status != "Success":
            stderr.write(_format_error_line(result))

    serialized_lines = [result.model_dump_json() for result in results]
    rendered = "\n".join(serialized_lines) + "\n"

    if output_file is not None:
        out_path = Path(output_file)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
        except OSError as exc:
            stderr.write(f"Failed to write output file '{output_file}': {exc}\n")
            return 1
    else:
        stdout.write(rendered)

    return 0 if all(r.status == "Success" for r in results) else 1
