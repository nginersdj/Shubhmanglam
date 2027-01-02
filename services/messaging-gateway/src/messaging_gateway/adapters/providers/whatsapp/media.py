"""WhatsApp Graph API media download resolution and upload helpers."""

from __future__ import annotations

import httpx
from shared.logging import get_logger

from messaging_gateway.domain.entities import MediaSourceInfo
from messaging_gateway.domain.messages import MediaResolveResult

logger = get_logger("messaging_gateway.adapters.providers.whatsapp.media")


def filename_for_mime(prefix: str, mime_type: str, default_ext: str) -> str:
    ext_map = {
        "audio/ogg": "ogg",
        "audio/mpeg": "mp3",
        "audio/mp4": "m4a",
        "audio/wav": "wav",
        "audio/aac": "aac",
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/webp": "webp",
    }
    normalized = mime_type.split(";", 1)[0].strip().lower()
    ext = ext_map.get(normalized, default_ext)
    return f"{prefix}.{ext}"


async def resolve_whatsapp_media_download(
    client: httpx.AsyncClient,
    *,
    api_base_url: str,
    api_version: str,
    access_token: str,
    provider_media_id: str,
) -> MediaResolveResult:
    """Resolve a WhatsApp media ID to its temporary download URL without raising."""
    url = f"{api_base_url}/{api_version}/{provider_media_id}"
    auth_header = f"Bearer {access_token}"
    headers = {"Authorization": auth_header}
    try:
        resp = await client.get(url, headers=headers)
    # httpx.InvalidURL inherits from Exception, not httpx.HTTPError.
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        logger.warning(
            "whatsapp_media_resolve_http_error",
            channel="whatsapp",
            error_type=type(exc).__name__,
        )
        return MediaResolveResult(
            ok=False,
            retryable=not isinstance(exc, httpx.InvalidURL),
            error_code=type(exc).__name__,
            source=None,
        )

    return _parse_media_resolve_response(resp, auth_header=auth_header)


def _parse_media_resolve_response(
    resp: httpx.Response, *, auth_header: str
) -> MediaResolveResult:
    """Parse a Graph API media-metadata response without raising."""
    if not (200 <= resp.status_code < 300):
        return MediaResolveResult(
            ok=False,
            retryable=resp.status_code >= 500,
            error_code=f"http_{resp.status_code}",
            source=None,
        )
    try:
        data = resp.json()
    except ValueError:
        return MediaResolveResult(
            ok=False,
            retryable=False,
            error_code="invalid_json",
            source=None,
        )
    raw_url = data.get("url") if isinstance(data, dict) else None
    if not raw_url or not str(raw_url).strip():
        return MediaResolveResult(
            ok=False,
            retryable=False,
            error_code="missing_media_url",
            source=None,
        )
    mime_type = str(data.get("mime_type") or "audio/ogg")
    return MediaResolveResult(
        ok=True,
        retryable=False,
        error_code=None,
        source=MediaSourceInfo(
            source_url=str(raw_url),
            auth_header=auth_header,
            mime_type=mime_type,
        ),
    )


async def upload_whatsapp_media_bytes(
    client: httpx.AsyncClient,
    *,
    api_base_url: str,
    api_version: str,
    phone_number_id: str,
    access_token: str,
    data: bytes,
    mime_type: str,
    filename: str,
) -> str | None:
    """Upload outbound media bytes; returns None on any error (safe to retry)."""
    url = f"{api_base_url}/{api_version}/{phone_number_id}/media"
    headers = {"Authorization": f"Bearer {access_token}"}
    files = {"file": (filename, data, mime_type)}
    form_data = {"messaging_product": "whatsapp", "type": mime_type}
    try:
        resp = await client.post(url, headers=headers, data=form_data, files=files)
    except httpx.TransportError as exc:
        logger.warning(
            "whatsapp_media_upload_failed",
            channel="whatsapp",
            error_type=type(exc).__name__,
        )
        return None
    if not (200 <= resp.status_code < 300):
        logger.warning(
            "whatsapp_media_upload_failed",
            channel="whatsapp",
            status_code=resp.status_code,
        )
        return None
    try:
        payload = resp.json()
    except ValueError:
        logger.warning(
            "whatsapp_media_upload_invalid_json",
            channel="whatsapp",
            status_code=resp.status_code,
        )
        return None
    media_id = payload.get("id") if isinstance(payload, dict) else None
    return str(media_id) if media_id is not None else None
