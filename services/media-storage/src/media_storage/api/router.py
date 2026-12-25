"""Internal /v1/media routes for media-storage."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger, get_trace_id
from starlette.datastructures import UploadFile as StarletteUploadFile

from media_storage.api.schemas import (
    BatchDeleteRequest,
    MediaInfoData,
    StoreSourceUrlRequest,
    TempLinkData,
)
from media_storage.application.delete_media_use_case import DeleteMediaUseCase
from media_storage.application.download_media_use_case import DownloadMediaUseCase
from media_storage.application.dto import StoreMediaCommand
from media_storage.application.get_media_info_use_case import GetMediaInfoUseCase
from media_storage.application.issue_temp_link_use_case import IssueTempLinkUseCase
from media_storage.application.store_media_use_case import StoreMediaUseCase
from media_storage.domain.errors import InvalidFileError

_UPLOAD_CHUNK_SIZE = 65_536
_logger = get_logger("media_storage.api")

router = APIRouter(prefix="/v1", tags=["media"])


def resolve_trace_id(x_trace_id: str | None) -> str:
    """Return trimmed X-Trace-Id header, contextvar trace_id, or fresh trc_ ID."""
    if x_trace_id and x_trace_id.strip():
        return x_trace_id.strip()
    ctx_trace_id = get_trace_id()
    if ctx_trace_id:
        return ctx_trace_id
    return generate_id("trc_")


def _resolve_turn_id(x_turn_id: str | None) -> str | None:
    """Return trimmed X-Turn-Id header if non-empty, else None."""
    if x_turn_id and x_turn_id.strip():
        return x_turn_id.strip()
    return None


def _validate_idempotency_key(raw: str) -> str:
    """Strip X-Idempotency-Key and reject blank/whitespace-only values with 422."""
    cleaned = raw.strip()
    if not cleaned:
        raise InvalidFileError(
            "X-Idempotency-Key must not be blank",
            http_status=422,
        )
    return cleaned


def _latency_ms(start: float) -> float:
    return round((perf_counter() - start) * 1000, 2)


@contextmanager
def _observe_request(
    route: str,
    *,
    caller_service: str,
    x_trace_id: str | None,
    x_turn_id: str | None,
) -> Iterator[tuple[str, dict[str, object]]]:
    """Bind request log context and emit request_completed on normal exit."""
    start = perf_counter()
    trace_id = resolve_trace_id(x_trace_id)
    turn_id = _resolve_turn_id(x_turn_id)
    log_fields: dict[str, object] = {}
    with bind_log_context(
        trace_id=trace_id,
        turn_id=turn_id,
        caller_service=caller_service,
    ):
        yield trace_id, log_fields
        _logger.info(
            "request_completed",
            route=route,
            latency_ms=_latency_ms(start),
            **log_fields,
        )


def _upload_file_chunks(upload: StarletteUploadFile) -> AsyncIterator[bytes]:
    async def _gen() -> AsyncIterator[bytes]:
        try:
            while True:
                chunk = await upload.read(_UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            await upload.close()

    return _gen()


async def _parse_multipart_store_command(
    request: Request,
    *,
    idempotency_key: str,
    caller_service: str,
) -> StoreMediaCommand:
    form = await request.form()
    raw_category = form.get("category")
    raw_file = form.get("file")
    if not isinstance(raw_category, str) or not raw_category.strip():
        raise InvalidFileError("category is required", http_status=422)
    if not isinstance(raw_file, StarletteUploadFile):
        raise InvalidFileError("file is required", http_status=422)

    raw_file_type = form.get("file_type")
    explicit_file_type = (
        raw_file_type.strip()
        if isinstance(raw_file_type, str) and raw_file_type.strip()
        else None
    )

    raw_ttl = form.get("ttl_seconds")
    ttl_seconds: int | None = None
    if isinstance(raw_ttl, str) and raw_ttl.strip():
        try:
            ttl_seconds = int(raw_ttl.strip())
        except ValueError as exc:
            raise InvalidFileError(
                "ttl_seconds must be an integer",
                http_status=422,
            ) from exc

    return StoreMediaCommand(
        category=raw_category.strip(),
        source_mode="direct_upload",
        idempotency_key=idempotency_key,
        caller_service=caller_service,
        explicit_file_type=explicit_file_type,
        content_type=raw_file.content_type,
        ttl_seconds=ttl_seconds,
        chunks=_upload_file_chunks(raw_file),
    )


async def _parse_json_store_command(
    request: Request,
    *,
    idempotency_key: str,
    caller_service: str,
) -> StoreMediaCommand:
    try:
        raw_body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise InvalidFileError(
            "Malformed JSON request body",
            http_status=422,
        ) from exc
    try:
        parsed = StoreSourceUrlRequest.model_validate(raw_body)
    except ValidationError as exc:
        raise InvalidFileError(
            "Invalid JSON store request",
            http_status=422,
        ) from exc

    return StoreMediaCommand(
        category=parsed.category.strip(),
        source_mode="source_url",
        idempotency_key=idempotency_key,
        caller_service=caller_service,
        explicit_file_type=parsed.file_type,
        ttl_seconds=parsed.ttl_seconds,
        source_url=parsed.source_url,
        source_auth_header=parsed.source_auth_header,
    )


async def _build_store_command(
    request: Request,
    *,
    idempotency_key: str,
    caller_service: str,
) -> StoreMediaCommand:
    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("multipart/form-data"):
        return await _parse_multipart_store_command(
            request,
            idempotency_key=idempotency_key,
            caller_service=caller_service,
        )
    if content_type.startswith("application/json"):
        return await _parse_json_store_command(
            request,
            idempotency_key=idempotency_key,
            caller_service=caller_service,
        )
    raise InvalidFileError(
        "Content-Type must be multipart/form-data or application/json",
        http_status=422,
    )


@router.post("/media")
async def store_media(
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> JSONResponse:
    """Store media via direct multipart upload or external source_url."""
    with _observe_request(
        "POST /v1/media",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (trace_id, log_fields):
        idempotency_key = _validate_idempotency_key(x_idempotency_key)
        cmd = await _build_store_command(
            request,
            idempotency_key=idempotency_key,
            caller_service=caller_service,
        )
        use_case: StoreMediaUseCase = request.app.state.store_media_use_case
        result = await use_case.execute(cmd, trace_id=trace_id)
        log_fields["status"] = result.envelope_json.get("status", result.http_status)
        log_fields["category"] = cmd.category
        data = result.envelope_json.get("data")
        if isinstance(data, dict):
            if "media_id" in data:
                log_fields["media_id"] = data["media_id"]
            if "size_bytes" in data:
                log_fields["size_bytes"] = data["size_bytes"]
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.get("/media/{media_id}")
async def get_media_info(
    media_id: str,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> JSONResponse:
    """Check media metadata without issuing or extending a temporary link."""
    use_case: GetMediaInfoUseCase = request.app.state.get_media_info_use_case
    with _observe_request(
        "GET /v1/media/{media_id}",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (trace_id, log_fields):
        info = await use_case.execute(media_id)
        log_fields.update(
            status="Success",
            media_id=info.media_id,
            category=info.category,
            size_bytes=info.size_bytes,
        )
    envelope = ApiResponse[MediaInfoData](
        status="Success",
        data=MediaInfoData(
            media_id=info.media_id,
            availability=info.availability,
            category=info.category,
            file_type=info.file_type,
            size_bytes=info.size_bytes,
            created_at=info.created_at,
            expires_at=info.expires_at,
        ),
        error=None,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=200, content=envelope.model_dump(mode="json"))


@router.delete("/media/{media_id}")
async def delete_media(
    media_id: str,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> JSONResponse:
    """Delete a single media item and immediately invalidate any active temp link."""
    use_case: DeleteMediaUseCase = request.app.state.delete_media_use_case
    with _observe_request(
        "DELETE /v1/media/{media_id}",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (trace_id, log_fields):
        idempotency_key = _validate_idempotency_key(x_idempotency_key)
        result = await use_case.delete_single(
            media_id=media_id,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
        )
        log_fields.update(
            status=result.envelope_json.get("status", result.http_status),
            media_id=media_id,
        )
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.post("/media/batch-delete")
async def batch_delete_media(
    body: BatchDeleteRequest,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> JSONResponse:
    """Delete a batch of media IDs with per-item commits and status reporting."""
    use_case: DeleteMediaUseCase = request.app.state.delete_media_use_case
    with _observe_request(
        "POST /v1/media/batch-delete",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (trace_id, log_fields):
        idempotency_key = _validate_idempotency_key(x_idempotency_key)
        result = await use_case.delete_batch(
            media_ids=body.media_ids,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
        )
        log_fields["status"] = result.envelope_json.get("status", result.http_status)
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.post("/media/{media_id}/temp-link")
async def issue_temp_link(
    media_id: str,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> JSONResponse:
    """Issue or slide the single active internal temporary link for a media_id."""
    use_case: IssueTempLinkUseCase = request.app.state.issue_temp_link_use_case
    with _observe_request(
        "POST /v1/media/{media_id}/temp-link",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (trace_id, log_fields):
        result = await use_case.execute(media_id)
        log_fields.update(
            status="Success",
            media_id=result.media_id,
            size_bytes=result.size_bytes,
        )
    envelope = ApiResponse[TempLinkData](
        status="Success",
        data=TempLinkData(
            media_id=result.media_id,
            download_url=result.download_url,
            expires_at=result.expires_at,
            file_type=result.file_type,
            size_bytes=result.size_bytes,
        ),
        error=None,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=200, content=envelope.model_dump(mode="json"))


@router.get("/internal/download/{token}")
async def download_media(
    token: str,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
    x_turn_id: Annotated[str | None, Header(alias="X-Turn-Id")] = None,
) -> StreamingResponse:
    """Stream raw media bytes for an active internal temporary link token."""
    use_case: DownloadMediaUseCase = request.app.state.download_media_use_case
    with _observe_request(
        "GET /v1/internal/download/{token}",
        caller_service=caller_service,
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
    ) as (_trace_id, log_fields):
        result = await use_case.execute(token)
        log_fields.update(
            status="Success",
            size_bytes=result.size_bytes,
        )
    return StreamingResponse(
        result.chunks,
        status_code=200,
        media_type=result.file_type,
        headers={
            "Content-Length": str(result.size_bytes),
            "Cache-Control": "no-store",
        },
    )
