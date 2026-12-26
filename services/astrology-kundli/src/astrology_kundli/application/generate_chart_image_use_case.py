"""GenerateChartImageUseCase — serialized Pillow render & media-storage upload."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore

from astrology_kundli.domain.entities import ChartImageResult
from astrology_kundli.domain.errors import (
    ImageStorageFailedError,
    KundliNotFoundError,
    ServiceDisabledError,
)
from astrology_kundli.ports.chart_renderer import ChartImageRenderer
from astrology_kundli.ports.clients import MediaStorageClient
from astrology_kundli.ports.repositories import ExtendedUnitOfWork


class GenerateChartImageUseCase:
    """Render or reuse a branded 1080x1350 parchment Kundli PNG via media-storage."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], ExtendedUnitOfWork],
        chart_renderer: ChartImageRenderer,
        media_client: MediaStorageClient,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
    ) -> None:
        self._uow_factory = uow_factory
        self._chart_renderer = chart_renderer
        self._media_client = media_client
        self._config_store = config_store
        self._alert_sink = alert_sink

    async def execute(
        self,
        *,
        kundli_id: str,
        display_birth_label: str | None = None,
        force_regenerate: bool = False,
        trace_id: str,
    ) -> ChartImageResult:
        if not bool(await self._config_store.get("service_enabled")):
            raise ServiceDisabledError()
        if not bool(await self._config_store.get("chart_image_module_enabled")):
            raise ServiceDisabledError("Chart image module is currently disabled")

        async with self._uow_factory() as uow:
            record = await uow.kundlis.get_by_id_for_update(kundli_id)
            if record is None:
                raise KundliNotFoundError(f"Kundli '{kundli_id}' not found")

            if record.chart_image_media_id is not None and not force_regenerate:
                return ChartImageResult(
                    kundli_id=record.kundli_id,
                    media_id=record.chart_image_media_id,
                    reused=True,
                )

            # display_birth_label is kept strictly in memory and never persisted/logged.
            png_bytes = await asyncio.to_thread(
                self._chart_renderer.render_north_indian_png,
                record,
                display_birth_label,
            )

            next_version = record.chart_image_version + 1
            idempotency_key = f"chart:{record.kundli_id}:{next_version}"
            filename = f"{record.kundli_id}.png"

            try:
                media_id = await self._media_client.upload_chart_image(
                    image_bytes=png_bytes,
                    filename=filename,
                    idempotency_key=idempotency_key,
                    trace_id=trace_id,
                )
            except Exception as exc:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="astrology-kundli",
                        severity="error",
                        category="chart_image_storage_failed",
                        message=(
                            f"Failed to store chart image for {record.kundli_id}: "
                            f"{type(exc).__name__}"
                        ),
                        context={
                            "kundli_id": record.kundli_id,
                            "version": next_version,
                            "error_type": type(exc).__name__,
                        },
                    )
                )
                if isinstance(exc, ImageStorageFailedError):
                    raise
                raise ImageStorageFailedError(
                    f"Chart image upload failed: {type(exc).__name__}"
                ) from exc

            await uow.kundlis.update_chart_image(
                kundli_id=record.kundli_id,
                media_id=media_id,
                version=next_version,
                updated_at=datetime.now(UTC),
            )
            await uow.commit()

            return ChartImageResult(
                kundli_id=record.kundli_id,
                media_id=media_id,
                reused=False,
            )
