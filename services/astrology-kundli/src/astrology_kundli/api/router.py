"""FastAPI controller routes for /v1/locations/resolve and /v1/kundlis."""

from __future__ import annotations

import time
from datetime import date
from typing import TYPE_CHECKING, Annotated, cast

from fastapi import APIRouter, Depends, Header, Query, Request
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from astrology_kundli.api.schemas import (
    CreateKundliRequest,
    D1ChartResponse,
    D9ChartResponse,
    DashaDataResponse,
    KundliDataResponse,
    LocationCandidateResponse,
    LocationResolveDataResponse,
    LocationResolveRequest,
    YogaDoshaItemResponse,
)
from astrology_kundli.application.dto import (
    GetKundliCommand,
    GetOrCreateKundliCommand,
    KundliResult,
    ResolveLocationCommand,
)
from astrology_kundli.domain.entities import LocationCandidate
from astrology_kundli.domain.errors import AstrologyStatus

if TYPE_CHECKING:
    from astrology_kundli.bootstrap import AppContainer

router = APIRouter(prefix="/v1", tags=["astrology"])
logger = get_logger("astrology_kundli.api")


def _get_container(request: Request) -> AppContainer:
    return cast("AppContainer", request.app.state.container)


def _resolve_trace_id(x_trace_id: str | None) -> str:
    return x_trace_id if x_trace_id else generate_id("trc_")


def _to_candidate_response(
    candidate: LocationCandidate,
) -> LocationCandidateResponse:
    return LocationCandidateResponse(
        city=candidate.city,
        district=candidate.district,
        state=candidate.state,
        latitude=candidate.latitude,
        longitude=candidate.longitude,
        timezone="Asia/Kolkata",
    )


def _to_kundli_response(result: KundliResult) -> KundliDataResponse:
    return KundliDataResponse(
        kundli_id=result.kundli_id,
        cache_hit=result.cache_hit,
        approximate_time=result.approximate_time,
        boundary_caution=result.boundary_caution,
        chart_image_media_id=result.chart_image_media_id,
        d1=D1ChartResponse.model_validate(result.d1),
        d9=D9ChartResponse.model_validate(result.d9),
        dasha=DashaDataResponse.model_validate(result.dasha),
        yogas_and_doshas=[
            YogaDoshaItemResponse.model_validate(item)
            for item in result.yogas_and_doshas
        ],
    )


@router.post(
    "/locations/resolve",
    response_model=ApiResponse[LocationResolveDataResponse],
)
async def resolve_location(
    body: LocationResolveRequest,
    request: Request,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[LocationResolveDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    container = _get_container(request)

    with bind_log_context(trace_id=trace_id, turn_id=x_turn_id):
        resolution = await container.resolve_location_use_case.execute(
            ResolveLocationCommand(query=body.query, state_hint=body.state_hint)
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "location_resolved",
            match_type=resolution.match_type,
            candidate_count=len(resolution.candidates),
            latency_ms=latency_ms,
            status=AstrologyStatus.SUCCESS.value,
        )

    data = LocationResolveDataResponse(
        match_type=resolution.match_type,
        resolved=(
            _to_candidate_response(resolution.resolved)
            if resolution.resolved is not None
            else None
        ),
        candidates=[_to_candidate_response(c) for c in resolution.candidates],
    )
    return ApiResponse[LocationResolveDataResponse](
        status=AstrologyStatus.SUCCESS.value,
        data=data,
        error=None,
        trace_id=trace_id,
    )


@router.post(
    "/kundlis",
    response_model=ApiResponse[KundliDataResponse],
)
async def create_or_get_kundli(
    body: CreateKundliRequest,
    request: Request,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[KundliDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    container = _get_container(request)

    with bind_log_context(trace_id=trace_id, turn_id=x_turn_id):
        result = await container.get_or_create_kundli_use_case.execute(
            GetOrCreateKundliCommand(
                birth_date=body.birth_date,
                birth_time=body.birth_time,
                time_accuracy=body.time_accuracy,
                latitude=body.latitude,
                longitude=body.longitude,
                timezone=body.timezone,
                ayanamsa=body.ayanamsa,
            )
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "kundli_processed",
            kundli_id=result.kundli_id,
            source_provider=result.source_provider,
            cache_hit=result.cache_hit,
            boundary_caution=result.boundary_caution,
            latency_ms=latency_ms,
            status=AstrologyStatus.SUCCESS.value,
        )

    return ApiResponse[KundliDataResponse](
        status=AstrologyStatus.SUCCESS.value,
        data=_to_kundli_response(result),
        error=None,
        trace_id=trace_id,
    )


@router.get(
    "/kundlis/{kundli_id}",
    response_model=ApiResponse[KundliDataResponse],
)
async def get_kundli(
    kundli_id: str,
    request: Request,
    reference_date: Annotated[date | None, Query()] = None,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[KundliDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    container = _get_container(request)

    with bind_log_context(trace_id=trace_id, turn_id=x_turn_id):
        result = await container.get_kundli_use_case.execute(
            GetKundliCommand(kundli_id=kundli_id, reference_date=reference_date)
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "kundli_retrieved",
            kundli_id=result.kundli_id,
            source_provider=result.source_provider,
            cache_hit=result.cache_hit,
            boundary_caution=result.boundary_caution,
            latency_ms=latency_ms,
            status=AstrologyStatus.SUCCESS.value,
        )

    return ApiResponse[KundliDataResponse](
        status=AstrologyStatus.SUCCESS.value,
        data=_to_kundli_response(result),
        error=None,
        trace_id=trace_id,
    )
