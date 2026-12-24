"""Internal /v1/media routes for media-storage."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id
from shared.logging import bind_log_context, get_trace_id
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

router = APIRouter(prefix="/v1", tags=["media"])


def resolve_trace_id(x_trace_id: str | None) -> str:
    """Return trimmed X-Trace-Id header, contextvar trace_id, or fresh trc_ ID."""
    if x_trace_id and x_trace_id.strip():
        return x_trace_id.strip()
    ctx_trace_id = get_trace_id()
    if ctx_trace_id:
        return ctx_trace_id
    return generate_id("trc_")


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


@router.post("/media")
async def store_media(
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Store media via direct multipart upload or external source_url."""
    trace_id = resolve_trace_id(x_trace_id)
    content_type = (request.headers.get("content-type") or "").lower()

    if content_type.startswith("multipart/form-data"):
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

        cmd = StoreMediaCommand(
            category=raw_category.strip(),
            source_mode="direct_upload",
            idempotency_key=x_idempotency_key,
            caller_service=caller_service,
            explicit_file_type=explicit_file_type,
            content_type=raw_file.content_type,
            ttl_seconds=ttl_seconds,
            chunks=_upload_file_chunks(raw_file),
        )
    elif content_type.startswith("application/json"):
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

        cmd = StoreMediaCommand(
            category=parsed.category.strip(),
            source_mode="source_url",
            idempotency_key=x_idempotency_key,
            caller_service=caller_service,
            explicit_file_type=parsed.file_type,
            ttl_seconds=parsed.ttl_seconds,
            source_url=parsed.source_url,
            source_auth_header=parsed.source_auth_header,
        )
    else:
        raise InvalidFileError(
            "Content-Type must be multipart/form-data or application/json",
            http_status=422,
        )

    use_case: StoreMediaUseCase = request.app.state.store_media_use_case
    result = await use_case.execute(cmd, trace_id=trace_id)
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.get("/media/{media_id}")
async def get_media_info(
    media_id: str,
    request: Request,
    _caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Check media metadata without issuing or extending a temporary link."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: GetMediaInfoUseCase = request.app.state.get_media_info_use_case
    info = await use_case.execute(media_id)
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
    _caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Delete a single media item and immediately invalidate any active temp link."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: DeleteMediaUseCase = request.app.state.delete_media_use_case
    result = await use_case.delete_single(
        media_id=media_id,
        idempotency_key=x_idempotency_key,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.post("/media/batch-delete")
async def batch_delete_media(
    body: BatchDeleteRequest,
    request: Request,
    _caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Delete a batch of media IDs with per-item commits and status reporting."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: DeleteMediaUseCase = request.app.state.delete_media_use_case
    result = await use_case.delete_batch(
        media_ids=body.media_ids,
        idempotency_key=x_idempotency_key,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=result.http_status, content=result.envelope_json)


@router.post("/media/{media_id}/temp-link")
async def issue_temp_link(
    media_id: str,
    request: Request,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Issue or slide the single active internal temporary link for a media_id."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: IssueTempLinkUseCase = request.app.state.issue_temp_link_use_case
    with bind_log_context(trace_id=trace_id, caller_service=caller_service):
        result = await use_case.execute(media_id)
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
) -> StreamingResponse:
    """Stream raw media bytes for an active internal temporary link token."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: DownloadMediaUseCase = request.app.state.download_media_use_case
    with bind_log_context(trace_id=trace_id, caller_service=caller_service):
        result = await use_case.execute(token)
    return StreamingResponse(
        result.chunks,
        status_code=200,
        media_type=result.file_type,
        headers={
            "Content-Length": str(result.size_bytes),
            "Cache-Control": "no-store",
        },
    )
