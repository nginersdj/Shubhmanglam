"""CLI entrypoint for tools/eval-cli (Offline evaluation against llm service)."""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Literal, NoReturn, TextIO, cast

import httpx

from eval_cli.client import HttpLlmEvalClient
from eval_cli.runner import (
    EvalInputValidationError,
    load_jsonl_cases,
    load_single_case,
    run_cases,
    validate_output_file,
)

DEFAULT_LLM_URL = "http://llm:8003"
DEFAULT_TIMEOUT_SECONDS = 130.0


class _CliArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises EvalInputValidationError instead of exiting."""

    def error(self, message: str) -> NoReturn:
        raise EvalInputValidationError(message)


def _build_parser() -> _CliArgumentParser:
    parser = _CliArgumentParser(
        prog="eval-cli",
        description=(
            "Submit offline evaluation prompts to the Shubhmanglam LLM service "
            "(task_type='evaluation', execution_mode='Offline')."
        ),
    )
    parser.add_argument(
        "--llm-url",
        default=None,
        help="LLM service base URL (default: LLM_BASE_URL or http://llm:8003).",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "Internal API key (default: INTERNAL_API_KEY env var). "
            "Local dev only; prefer INTERNAL_API_KEY so keys do not appear in argv."
        ),
    )
    parser.add_argument(
        "--instructions",
        default=None,
        help="System/evaluation instructions for single-prompt mode.",
    )
    parser.add_argument(
        "--input",
        dest="user_input",
        default=None,
        help="User prompt content for single-prompt mode.",
    )
    parser.add_argument(
        "--input-file",
        default=None,
        help="Path to JSONL file of evaluation cases for batch mode.",
    )
    parser.add_argument(
        "--output-file",
        default=None,
        help="Optional path to write JSON/JSONL output instead of stdout.",
    )
    parser.add_argument(
        "--format",
        dest="expected_output_format",
        choices=("plain_text", "structured_json"),
        default=None,
        help="Expected output format for single-prompt mode (default: plain_text).",
    )
    parser.add_argument(
        "--schema-file",
        default=None,
        help="Path to JSON Schema file (required when --format structured_json).",
    )
    parser.add_argument(
        "--allow-cache",
        action="store_true",
        default=False,
        help="Allow 24h response caching on the LLM service.",
    )
    parser.add_argument(
        "--time-limit",
        type=int,
        default=None,
        help="Optional custom_time_limit_sec forwarded to POST /v1/generate.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="HTTP client timeout in seconds (default: 130.0).",
    )
    return parser


async def run_cli(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Execute the eval-cli asynchronously and return the process exit code."""
    out_stream = sys.stdout if stdout is None else stdout
    err_stream = sys.stderr if stderr is None else stderr
    resolved_env: Mapping[str, str] = os.environ if env is None else env

    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv))

        raw_api_key = (
            args.api_key
            if args.api_key is not None
            else resolved_env.get("INTERNAL_API_KEY", "")
        )
        api_key = raw_api_key.strip()
        if not api_key:
            raise EvalInputValidationError(
                "INTERNAL_API_KEY is required (set INTERNAL_API_KEY or pass --api-key)."
            )

        raw_llm_url = (
            args.llm_url
            if args.llm_url is not None
            else resolved_env.get("LLM_BASE_URL", DEFAULT_LLM_URL)
        )
        llm_url = raw_llm_url.strip()
        if not llm_url:
            raise EvalInputValidationError(
                "LLM service URL is required (set LLM_BASE_URL or pass --llm-url)."
            )

        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise EvalInputValidationError(
                "--timeout must be a finite number greater than 0."
            )

        if args.output_file is not None:
            validate_output_file(args.output_file)

        if args.input_file is not None:
            if (
                args.instructions is not None
                or args.user_input is not None
                or args.expected_output_format is not None
                or args.schema_file is not None
                or args.allow_cache
                or args.time_limit is not None
            ):
                raise EvalInputValidationError(
                    "Cannot combine --input-file with single-prompt flags "
                    "(--instructions, --input, --format, --schema-file, "
                    "--allow-cache, --time-limit)."
                )
            cases = load_jsonl_cases(args.input_file)
        else:
            output_format = cast(
                Literal["plain_text", "structured_json"],
                args.expected_output_format or "plain_text",
            )
            cases = [
                load_single_case(
                    instructions=args.instructions,
                    user_input=args.user_input,
                    expected_output_format=output_format,
                    schema_file=args.schema_file,
                    allow_cache=bool(args.allow_cache),
                    time_limit=args.time_limit,
                )
            ]
    except EvalInputValidationError as exc:
        err_stream.write(f"Validation error: {exc}\n")
        return 2

    async with HttpLlmEvalClient(
        base_url=llm_url,
        internal_api_key=api_key,
        timeout_seconds=args.timeout,
        transport=transport,
    ) as client:
        return await run_cases(
            cases,
            client,
            output_file=args.output_file,
            stdout=out_stream,
            stderr=err_stream,
        )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Synchronous wrapper around run_cli returning the process exit code."""
    resolved_argv = list(sys.argv[1:] if argv is None else argv)
    return asyncio.run(
        run_cli(
            resolved_argv,
            env=env,
            transport=transport,
            stdout=stdout,
            stderr=stderr,
        )
    )


def entrypoint() -> None:
    """Console script entry point for `eval-cli`."""
    raise SystemExit(main())
