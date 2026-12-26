"""Internal service HTTP client protocols for conversation-brain."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class SendMessageResult:
    status: str
    message_id: str | None = None
    failure_reason: str | None = None


@dataclass(frozen=True)
class ReachabilityResult:
    reachable: bool
    reason: str
    window_expires_at: datetime | None = None


@dataclass(frozen=True)
class HoldSettlementResult:
    status: str
    hold_id: str
    credits_affected: int = 0


@dataclass(frozen=True)
class BatchDeleteResult:
    deleted_count: int
    results: dict[str, str] | None = None


class MediaClient(Protocol):
    async def batch_delete(
        self,
        media_ids: list[str],
        *,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> BatchDeleteResult: ...


class MessagingGatewayClient(Protocol):
    async def send_message(
        self,
        *,
        channel: str,
        channel_user_id: str,
        message_type: str,
        idempotency_key: str,
        text: str | None = None,
        media_id: str | None = None,
        fallback_text: str | None = None,
        caption: str | None = None,
        interactive: dict[str, Any] | None = None,
        turn_id: str | None = None,
    ) -> SendMessageResult: ...

    async def show_typing(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> None: ...

    async def check_reachability(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> ReachabilityResult: ...


class OrdersClient(Protocol):
    async def release_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        reason: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult: ...

    async def commit_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult: ...


class LlmClient(Protocol):
    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


class VoiceSpeechClient(Protocol):
    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]: ...
