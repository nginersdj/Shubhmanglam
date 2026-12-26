"""Idempotent default catalog & service_config seeder (orders-payments.md §12)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from orders_payments.adapters.db.defaults import (
    DEFAULT_CATALOG_ITEMS,
    DEFAULT_SERVICE_CONFIG,
)
from orders_payments.adapters.db.models import CatalogItemModel, ServiceConfigModel


async def seed_defaults(session: AsyncSession) -> None:
    """Idempotently seed default catalog items and service_config keys."""
    now = datetime.now(UTC)
    for item in DEFAULT_CATALOG_ITEMS:
        stmt = (
            insert(CatalogItemModel)
            .values(created_at=now, updated_at=now, **item)
            .on_conflict_do_nothing(index_elements=["id"])
        )
        await session.execute(stmt)

    for key, value in DEFAULT_SERVICE_CONFIG.items():
        cfg_stmt = (
            insert(ServiceConfigModel)
            .values(
                key=key,
                value_json=value,
                updated_at=now,
                updated_by="system",
            )
            .on_conflict_do_nothing(index_elements=["key"])
        )
        await session.execute(cfg_stmt)
