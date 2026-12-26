"""HTTP client adapter for astrology-kundli internal APIs."""

from __future__ import annotations

from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import (
    build_correlation_headers,
    extract_error_code,
    parse_envelope_error,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    AstrologyLocationError,
    AstrologyNotFoundError,
)
from conversation_brain.ports.clients import (
    ChartImageResult,
    KundliResult,
    LocationCandidate,
    LocationResolveResult,
    TransitsResult,
)


def _parse_candidate(raw: dict[str, Any]) -> LocationCandidate:
    return LocationCandidate(
        city=str(raw.get("city") or ""),
        district=str(raw.get("district") or ""),
        state=str(raw.get("state") or ""),
        latitude=float(raw.get("latitude") or 0.0),
        longitude=float(raw.get("longitude") or 0.0),
        timezone=str(raw.get("timezone") or "Asia/Kolkata"),
    )


class HttpAstrologyClient:
    """Async httpx client calling astrology-kundli internal endpoints (zero PII)."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http = http_client

    async def resolve_location(
        self,
        *,
        query: str,
        state_hint: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> LocationResolveResult:
        body: dict[str, Any] = {"query": query}
        if state_hint is not None:
            body["state_hint"] = state_hint

        try:
            response = await self._http.post(
                "/v1/locations/resolve",
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
                json=body,
            )
        except httpx.HTTPError as exc:
            raise AstrologyError(
                f"astrology-kundli request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="Service Unavailable",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code == 422:
            raise AstrologyLocationError(
                err_msg,
                code=extract_error_code(payload, "not_found_in_india_gazetteer"),
                domain_status=domain_status,
            )
        if response.status_code != 200:
            raise AstrologyError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "ASTROLOGY_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        resolved_raw = data_dict.get("resolved")
        resolved = (
            _parse_candidate(resolved_raw) if isinstance(resolved_raw, dict) else None
        )
        candidates_raw = data_dict.get("candidates")
        candidates = (
            tuple(_parse_candidate(c) for c in candidates_raw if isinstance(c, dict))
            if isinstance(candidates_raw, list)
            else ()
        )
        return LocationResolveResult(
            match_type=str(data_dict.get("match_type") or "exact"),
            resolved=resolved,
            candidates=candidates,
        )

    async def get_or_create_chart(
        self,
        *,
        birth_date: str,
        birth_time: str,
        time_accuracy: str,
        latitude: float,
        longitude: float,
        timezone: str = "Asia/Kolkata",
        ayanamsa: str = "lahiri",
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> KundliResult:
        body: dict[str, Any] = {
            "birth_date": birth_date,
            "birth_time": birth_time,
            "time_accuracy": time_accuracy,
            "latitude": latitude,
            "longitude": longitude,
            "timezone": timezone,
            "ayanamsa": ayanamsa,
        }
        try:
            response = await self._http.post(
                "/v1/kundlis",
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
                json=body,
            )
        except httpx.HTTPError as exc:
            raise AstrologyError(
                f"astrology-kundli request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="Service Unavailable",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code == 422:
            raise AstrologyLocationError(
                err_msg,
                code=extract_error_code(payload, "boundary_review"),
                domain_status=domain_status,
            )
        if response.status_code != 200:
            raise AstrologyError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "ASTROLOGY_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        chart_mid = data_dict.get("chart_image_media_id")
        return KundliResult(
            kundli_id=str(data_dict.get("kundli_id") or ""),
            cache_hit=bool(data_dict.get("cache_hit", False)),
            approximate_time=bool(data_dict.get("approximate_time", False)),
            boundary_caution=bool(data_dict.get("boundary_caution", False)),
            chart_image_media_id=str(chart_mid) if chart_mid is not None else None,
            raw_data=data_dict,
        )

    async def generate_or_get_chart_image(
        self,
        *,
        kundli_id: str,
        display_birth_label: str | None = None,
        force_regenerate: bool = False,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> ChartImageResult:
        body: dict[str, Any] = {"force_regenerate": force_regenerate}
        if display_birth_label is not None:
            body["display_birth_label"] = display_birth_label

        try:
            response = await self._http.post(
                f"/v1/kundlis/{kundli_id}/chart-image",
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
                json=body,
            )
        except httpx.HTTPError as exc:
            raise AstrologyError(
                f"astrology-kundli request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="Service Unavailable",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code != 200:
            raise AstrologyError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "ASTROLOGY_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return ChartImageResult(
            kundli_id=str(data_dict.get("kundli_id") or kundli_id),
            media_id=str(data_dict.get("media_id") or ""),
            reused=bool(data_dict.get("reused", False)),
        )

    async def get_chart(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> KundliResult:
        params: dict[str, str] = {}
        if reference_date is not None:
            params["reference_date"] = reference_date
        try:
            response = await self._http.get(
                f"/v1/kundlis/{kundli_id}",
                params=params or None,
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
            )
        except httpx.HTTPError as exc:
            raise AstrologyError(
                f"astrology-kundli request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="Service Unavailable",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code == 404:
            raise AstrologyNotFoundError(
                err_msg,
                code=extract_error_code(payload, "NOT_FOUND"),
            )
        if response.status_code != 200:
            raise AstrologyError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "ASTROLOGY_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        chart_mid = data_dict.get("chart_image_media_id")
        return KundliResult(
            kundli_id=str(data_dict.get("kundli_id") or kundli_id),
            cache_hit=bool(data_dict.get("cache_hit", True)),
            approximate_time=bool(data_dict.get("approximate_time", False)),
            boundary_caution=bool(data_dict.get("boundary_caution", False)),
            chart_image_media_id=str(chart_mid) if chart_mid is not None else None,
            raw_data=data_dict,
        )

    async def get_transits(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        include_marriage_windows: bool = True,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> TransitsResult:
        params: dict[str, str] = {
            "include_marriage_windows": "true" if include_marriage_windows else "false",
        }
        if reference_date is not None:
            params["reference_date"] = reference_date
        try:
            response = await self._http.get(
                f"/v1/kundlis/{kundli_id}/transits",
                params=params,
                headers=build_correlation_headers(trace_id=trace_id, turn_id=turn_id),
            )
        except httpx.HTTPError as exc:
            raise AstrologyError(
                f"astrology-kundli request failed: {type(exc).__name__}",
                status_code=503,
                domain_status="Service Unavailable",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code == 404:
            raise AstrologyNotFoundError(
                err_msg,
                code=extract_error_code(payload, "NOT_FOUND"),
            )
        if response.status_code != 200:
            raise AstrologyError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
                code=extract_error_code(payload, "ASTROLOGY_ERROR"),
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return TransitsResult(
            kundli_id=str(data_dict.get("kundli_id") or kundli_id),
            status=domain_status,
            raw_data=data_dict,
        )
