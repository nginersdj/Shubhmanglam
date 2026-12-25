"""Offline evaluation CLI package for Shubhmanglam LLM Service."""

from eval_cli.cli import entrypoint, main, run_cli
from eval_cli.client import HttpLlmEvalClient, LlmEvalClient
from eval_cli.runner import EvalInputValidationError
from eval_cli.schemas import (
    ChatMessage,
    EvalCaseInput,
    EvalCaseResult,
    GenerateDataResponse,
    GenerateEnvelopeResponse,
    GenerateErrorDetail,
    GenerateRequestPayload,
)

__all__ = [
    "ChatMessage",
    "EvalCaseInput",
    "EvalCaseResult",
    "EvalInputValidationError",
    "GenerateDataResponse",
    "GenerateEnvelopeResponse",
    "GenerateErrorDetail",
    "GenerateRequestPayload",
    "HttpLlmEvalClient",
    "LlmEvalClient",
    "entrypoint",
    "main",
    "run_cli",
]
