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
    ChartImageDataResponse,
    ChartImageRequest,
    CreateKundliRequest,
    D1ChartResponse,
    D9ChartResponse,
    DashaDataResponse,
    KundliDataResponse,
    LocationCandidateResponse,
    LocationResolveDataResponse,
    LocationResolveRequest,
    MarriageWindowResponse,
    TransitPlanetResponse,
    TransitsDataResponse,
    TransitWindowResponse,
    YogaDoshaItemResponse,
)
from astrology_kundli.application.dto import (
    GetKundliCommand,
    GetOrCreateKundliCommand,
    KundliResult,
    ResolveLocationCommand,
)
from astrology_kundli.domain.entities import LocationCandidate
from astrology_kundli.domain.errors import AstrologyStatus, InvalidInputError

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


@router.get(
    "/kundlis/{kundli_id}/transits",
    response_model=ApiResponse[TransitsDataResponse],
)
async def get_transits(
    kundli_id: str,
    request: Request,
    reference_date: Annotated[str | None, Query()] = None,
    include_marriage_windows: Annotated[bool, Query()] = True,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[TransitsDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    container = _get_container(request)

    parsed_ref_date: date | None = None
    if reference_date is not None:
        try:
            parsed_ref_date = date.fromisoformat(reference_date)
        except ValueError as exc:
            raise InvalidInputError(
                f"Invalid reference_date '{reference_date}'; expected YYYY-MM-DD",
                code="invalid_reference_date",
            ) from exc

    with bind_log_context(trace_id=trace_id, turn_id=x_turn_id):
        result = await container.get_transits_use_case.execute(
            kundli_id=kundli_id,
            reference_date=parsed_ref_date,
            include_marriage_windows=include_marriage_windows,
        )
        status_val = (
            AstrologyStatus.PARTIAL_RESULT.value
            if result.partial_result
            else AstrologyStatus.SUCCESS.value
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "transits_retrieved",
            kundli_id=result.kundli_id,
            partial_result=result.partial_result,
            latency_ms=latency_ms,
            status=status_val,
        )

    data = TransitsDataResponse(
        kundli_id=result.kundli_id,
        reference_date=result.reference_date.isoformat(),
        current_transits={
            k: TransitPlanetResponse(
                sign=v.sign,
                sign_number=v.sign_number,
                degree_in_sign=v.degree_in_sign,
                is_retrograde=v.is_retrograde,
                house_from_lagna=v.house_from_lagna,
                house_from_moon=v.house_from_moon,
            )
            for k, v in result.current_transits.items()
        },
        thirty_month_windows=[
            TransitWindowResponse(
                planet=w.planet,
                sign=w.sign,
                sign_number=w.sign_number,
                start_date=w.start_date.isoformat(),
                end_date=w.end_date.isoformat(),
                house_from_lagna=w.house_from_lagna,
                house_from_moon=w.house_from_moon,
            )
            for w in result.thirty_month_windows
        ],
        marriage_windows_48m=(
            [
                MarriageWindowResponse(
                    start_date=m.start_date.isoformat(),
                    end_date=m.end_date.isoformat(),
                    score=m.score,
                    dasha_support=m.dasha_support,
                    double_transit_factors=m.double_transit_factors,
                )
                for m in result.marriage_windows_48m
            ]
            if result.marriage_windows_48m is not None
            else None
        ),
    )
    return ApiResponse[TransitsDataResponse](
        status=status_val,
        data=data,
        error=None,
        trace_id=trace_id,
    )


@router.post(
    "/kundlis/{kundli_id}/chart-image",
    response_model=ApiResponse[ChartImageDataResponse],
)
async def generate_chart_image(
    kundli_id: str,
    request: Request,
    body: ChartImageRequest | None = None,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> ApiResponse[ChartImageDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    container = _get_container(request)
    payload = body if body is not None else ChartImageRequest()

    with bind_log_context(trace_id=trace_id, turn_id=x_turn_id):
        result = await container.generate_chart_image_use_case.execute(
            kundli_id=kundli_id,
            display_birth_label=payload.display_birth_label,
            force_regenerate=payload.force_regenerate,
            trace_id=trace_id,
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "chart_image_processed",
            kundli_id=result.kundli_id,
            media_id=result.media_id,
            reused=result.reused,
            latency_ms=latency_ms,
            status=AstrologyStatus.SUCCESS.value,
        )

    return ApiResponse[ChartImageDataResponse](
        status=AstrologyStatus.SUCCESS.value,
        data=ChartImageDataResponse(
            kundli_id=result.kundli_id,
            media_id=result.media_id,
            reused=result.reused,
        ),
        error=None,
        trace_id=trace_id,
    )
