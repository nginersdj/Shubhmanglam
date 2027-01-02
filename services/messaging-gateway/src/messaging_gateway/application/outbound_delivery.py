"""Outbound envelope, media relay, fallback, and provider dispatch helpers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from messaging_gateway.domain.entities import ProviderSendResult
from messaging_gateway.domain.messages import (
    SendMessageCommand as DomainSendMessageCommand,
)
from messaging_gateway.ports.clients import MediaStorageClient
from messaging_gateway.ports.providers import ChannelAdapter

logger = get_logger("messaging_gateway.outbound")

_ALERTING_MEDIA_STATUSES = frozenset({"Service Disabled", "Storage Unavailable"})


def build_outbound_envelope(
    *,
    status: str,
    trace_id: str,
    message_id: str,
    used_text_fallback: bool,
    provider_message_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] | None = None
    if error_code is not None:
        error = {"code": error_code, "message": error_message or error_code}
    return {
        "schema_version": "1.0",
        "status": status,
        "data": {
            "message_id": message_id,
            "provider_message_id": provider_message_id,
            "used_text_fallback": used_text_fallback,
        },
        "error": error,
        "trace_id": trace_id,
    }


def metric_key_for_outbound_status(status: str) -> str:
    if status == "Accepted":
        return "outbound_accepted"
    if status == "Window Closed":
        return "outbound_window_closed"
    if status == "Uncertain":
        return "outbound_uncertain"
    return "outbound_failed"


async def safe_emit_alert(alert_sink: AlertSink, payload: AlertPayload) -> None:
    try:
        await alert_sink.emit(payload)
    except Exception as exc:
        logger.warning(
            "alert_emit_failed",
            category=payload.category,
            error_type=type(exc).__name__,
        )


async def safe_call_provider(
    op: Callable[[], Awaitable[ProviderSendResult]],
) -> ProviderSendResult:
    try:
        return await op()
    except Exception as exc:
        return ProviderSendResult(
            status="Uncertain",
            failure_reason=f"transport_error:{type(exc).__name__}",
        )


async def fallback_or_fail(
    *,
    adapter: ChannelAdapter,
    normalized_user_id: str,
    fallback_text: str | None,
    failure_reason: str,
) -> tuple[ProviderSendResult, bool]:
    if fallback_text:
        res = await safe_call_provider(
            lambda: adapter.send_text(normalized_user_id, fallback_text)
        )
        return res, res.status == "Accepted"
    return (
        ProviderSendResult(status="Failed", failure_reason=failure_reason),
        False,
    )


async def _emit_media_error_alert(
    alert_sink: AlertSink,
    *,
    message: str,
    context: dict[str, Any],
) -> None:
    await safe_emit_alert(
        alert_sink,
        AlertPayload(
            service="messaging-gateway",
            severity="error",
            category="media_storage_outbound_error",
            message=message,
            context=context,
        ),
    )


async def _download_outbound_media(
    *,
    media_storage_client: MediaStorageClient,
    alert_sink: AlertSink,
    media_id: str,
    trace_id: str,
    default_mime_type: str,
) -> tuple[bytes, str] | tuple[None, str]:
    temp = await media_storage_client.get_temp_link(
        media_id=media_id, trace_id=trace_id
    )
    if temp.status != "Success" or not temp.download_url:
        if temp.status in _ALERTING_MEDIA_STATUSES:
            await _emit_media_error_alert(
                alert_sink,
                message=f"media-storage temp-link failed: {temp.status}",
                context={
                    "trace_id": trace_id,
                    "media_id": media_id,
                    "status": temp.status,
                },
            )
        return None, temp.error_code or temp.status

    dl = await media_storage_client.download_temp_bytes(
        download_url=temp.download_url, trace_id=trace_id
    )
    if not dl.ok or dl.data is None:
        await _emit_media_error_alert(
            alert_sink,
            message="media-storage outbound download failed",
            context={
                "trace_id": trace_id,
                "media_id": media_id,
                "error": dl.error_message,
            },
        )
        return None, dl.error_code or "Storage Unavailable"

    media_bytes = dl.data
    mime_type = dl.content_type or default_mime_type
    dl.data = None
    return media_bytes, mime_type


async def fetch_and_send_media(
    *,
    adapter: ChannelAdapter,
    media_storage_client: MediaStorageClient,
    alert_sink: AlertSink,
    media_id: str,
    trace_id: str,
    normalized_user_id: str,
    default_mime_type: str,
    fallback_text: str | None,
    sender: Callable[[bytes, str], Awaitable[ProviderSendResult]],
) -> tuple[ProviderSendResult, bool]:
    media_bytes, mime_or_reason = await _download_outbound_media(
        media_storage_client=media_storage_client,
        alert_sink=alert_sink,
        media_id=media_id,
        trace_id=trace_id,
        default_mime_type=default_mime_type,
    )
    if media_bytes is None:
        return await fallback_or_fail(
            adapter=adapter,
            normalized_user_id=normalized_user_id,
            fallback_text=fallback_text,
            failure_reason=mime_or_reason,
        )

    def _send_op(data: bytes = media_bytes) -> Awaitable[ProviderSendResult]:
        return sender(data, mime_or_reason)

    try:
        res = await safe_call_provider(_send_op)
    finally:
        del media_bytes

    if res.status == "Failed" and fallback_text:
        return await fallback_or_fail(
            adapter=adapter,
            normalized_user_id=normalized_user_id,
            fallback_text=fallback_text,
            failure_reason=res.failure_reason or "Send Failed",
        )
    return res, False


async def dispatch_to_provider(
    *,
    adapter: ChannelAdapter,
    media_storage_client: MediaStorageClient,
    alert_sink: AlertSink,
    domain_cmd: DomainSendMessageCommand,
    trace_id: str,
    normalized_user_id: str,
) -> tuple[ProviderSendResult, bool]:
    msg_type = domain_cmd.message_type.strip().lower()
    if msg_type == "text":
        text = domain_cmd.text or ""
        res = await safe_call_provider(
            lambda: adapter.send_text(normalized_user_id, text)
        )
        return res, False

    if msg_type == "interactive":
        assert domain_cmd.interactive is not None
        interactive = domain_cmd.interactive
        res = await safe_call_provider(
            lambda: adapter.send_interactive(normalized_user_id, interactive)
        )
        return res, False

    assert domain_cmd.media_id is not None
    is_voice = msg_type == "voice"

    def _send_media(data: bytes, mime: str) -> Awaitable[ProviderSendResult]:
        if is_voice:
            return adapter.send_voice(normalized_user_id, data, mime)
        return adapter.send_image(normalized_user_id, data, mime, domain_cmd.caption)

    return await fetch_and_send_media(
        adapter=adapter,
        media_storage_client=media_storage_client,
        alert_sink=alert_sink,
        media_id=domain_cmd.media_id,
        trace_id=trace_id,
        normalized_user_id=normalized_user_id,
        default_mime_type="audio/ogg" if is_voice else "image/png",
        fallback_text=domain_cmd.fallback_text if is_voice else None,
        sender=_send_media,
    )
