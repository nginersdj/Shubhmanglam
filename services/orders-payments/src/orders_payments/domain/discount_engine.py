"""DiscountEngine no-op extension point for v1 (D-021)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from orders_payments.domain.entities import CatalogItem, DiscountRule


@dataclass(frozen=True, slots=True)
class DiscountEvaluation:
    discount_minor: int = 0
    discount_credits: int = 0
    applied_discounts: list[dict[str, Any]] = field(default_factory=list)


class DiscountEngine:
    """v1 no-op extension point returning zero discount (D-021)."""

    def evaluate_item(
        self,
        *,
        item: CatalogItem,
        rules: list[DiscountRule],
        user_id: str,
        promo_code: str | None = None,
    ) -> DiscountEvaluation:
        _ = (item, rules, user_id, promo_code)
        return DiscountEvaluation(
            discount_minor=0,
            discount_credits=0,
            applied_discounts=[],
        )
