"""GetKundliUseCase — retrieve saved Kundli snapshot with zero external calls."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from shared.config_store import RuntimeConfigStore

from astrology_kundli.application.dto import (
    GetKundliCommand,
    KundliResult,
    build_kundli_result,
)
from astrology_kundli.application.saturn_transit import resolve_saturn_transit_sign
from astrology_kundli.domain.chart_assembly import (
    assemble_chart_data,
    deserialize_raw_positions,
)
from astrology_kundli.domain.errors import KundliNotFoundError, ServiceDisabledError
from astrology_kundli.domain.validation import IST, validate_reference_date
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.repositories import UnitOfWork


class GetKundliUseCase:
    """Retrieve a saved birth chart by Kundli ID without calling external providers."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWork],
        local_engine: AstrologyCalculationEngine,
        config_store: RuntimeConfigStore,
    ) -> None:
        self._uow_factory = uow_factory
        self._local_engine = local_engine
        self._config_store = config_store

    async def execute(self, cmd: GetKundliCommand) -> KundliResult:
        if not bool(await self._config_store.get("service_enabled")):
            raise ServiceDisabledError()

        async with self._uow_factory() as uow:
            snapshot = await uow.kundlis.get_by_id(cmd.kundli_id)

        if snapshot is None:
            raise KundliNotFoundError(f"Kundli {cmd.kundli_id!r} not found")

        today_ist = datetime.now(IST).date()
        ref_date = cmd.reference_date if cmd.reference_date is not None else today_ist
        validate_reference_date(ref_date, snapshot.birth_date)

        raw_snap = deserialize_raw_positions(snapshot.raw_positions_json)
        saturn_sign = await resolve_saturn_transit_sign(
            target_date=ref_date,
            uow_factory=self._uow_factory,
            local_engine=self._local_engine,
            ayanamsa=snapshot.ayanamsa,
            check_daily_cache=(ref_date == today_ist),
        )
        chart_data = assemble_chart_data(
            raw_snap,
            snapshot.birth_date,
            ref_date,
            saturn_transit_sign_number=saturn_sign,
        )
        return build_kundli_result(snapshot, chart_data, cache_hit=True)
