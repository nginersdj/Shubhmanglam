"""Application service for reusable chart_media_id lifecycle (REQ-CONV-025)."""

from __future__ import annotations

from dataclasses import dataclass

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from conversation_brain.domain.entities import BirthProfile
from conversation_brain.domain.errors import AstrologyError, BrainError
from conversation_brain.ports.clients import AstrologyClient, MediaClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.chart_reuse")


@dataclass(frozen=True)
class ChartReuseOutcome:
    media_id: str | None
    apology_text: str | None = None
    regenerated: bool = False


class ChartReuseService:
    """Checks chart_media_id in media-storage and regenerates once if expired."""

    def __init__(
        self,
        *,
        media_client: MediaClient | None,
        astrology_client: AstrologyClient | None,
        alert_sink: AlertSink,
    ) -> None:
        self._media_client = media_client
        self._astrology_client = astrology_client
        self._alert_sink = alert_sink

    async def resolve_chart_image(
        self,
        uow: BrainUnitOfWork,
        *,
        profile: BirthProfile,
        trace_id: str,
        turn_id: str,
    ) -> ChartReuseOutcome:
        if profile.chart_media_id and self._media_client is not None:
            try:
                info = await self._media_client.check_media_info(
                    profile.chart_media_id,
                    trace_id=trace_id,
                )
                if info.status == "active":
                    return ChartReuseOutcome(
                        media_id=profile.chart_media_id,
                        regenerated=False,
                    )
            except BrainError as exc:
                logger.warning(
                    "chart_media_info_check_failed",
                    trace_id=trace_id,
                    turn_id=turn_id,
                    user_id=profile.user_id,
                    http_status=exc.http_status,
                )

        if not profile.kundli_id or self._astrology_client is None:
            return ChartReuseOutcome(
                media_id=None,
                apology_text=(
                    "Aapka Kundli chart abhi taiyaar nahi hai. "
                    "Kripya pehle apni janam details confirm karein."
                ),
            )

        try:
            chart_img = await self._astrology_client.generate_or_get_chart_image(
                kundli_id=profile.kundli_id,
                force_regenerate=True,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        except (AstrologyError, BrainError) as exc:
            logger.warning(
                "chart_image_regeneration_failed",
                trace_id=trace_id,
                turn_id=turn_id,
                user_id=profile.user_id,
                http_status=exc.http_status,
            )
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category="chart_image_failed",
                    message=f"Chart image regeneration failed: {exc.domain_status}",
                    context={
                        "trace_id": trace_id,
                        "turn_id": turn_id,
                        "user_id": profile.user_id,
                        "kundli_id": profile.kundli_id,
                    },
                )
            )
            return ChartReuseOutcome(
                media_id=None,
                apology_text=(
                    "Kshama karein, abhi aapka Kundli chart image tayar nahi ho "
                    "pa raha hai. Kripya thodi der baad dobara koshish karein."
                ),
            )

        profile.chart_media_id = chart_img.media_id
        await uow.profiles.save(profile)
        return ChartReuseOutcome(
            media_id=chart_img.media_id,
            regenerated=True,
        )
