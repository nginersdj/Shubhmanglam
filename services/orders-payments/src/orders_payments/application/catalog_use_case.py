"""GetPersonalizedOffersUseCase: active catalog items through DiscountEngine no-op."""

from __future__ import annotations

from collections.abc import Callable

from orders_payments.application._helpers import (
    ensure_service_enabled,
    require_non_empty,
)
from orders_payments.application.dto import (
    ActionOfferDTO,
    MoneyDTO,
    PackOfferDTO,
    PersonalizedOffersResult,
)
from orders_payments.domain.discount_engine import DiscountEngine
from orders_payments.domain.entities import ItemKind
from orders_payments.ports.repositories import OrdersUnitOfWork


class GetPersonalizedOffersUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        discount_engine: DiscountEngine | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._discount_engine = discount_engine or DiscountEngine()

    async def execute(
        self,
        *,
        user_id: str,
        promo_code: str | None = None,
    ) -> PersonalizedOffersResult:
        clean_user_id = require_non_empty(user_id, "user_id")

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)

            active_items = await uow.catalog.list_active_items()
            active_rules = await uow.discounts.list_active_rules()

            packs: list[PackOfferDTO] = []
            actions: list[ActionOfferDTO] = []

            for item in active_items:
                discount = self._discount_engine.evaluate_item(
                    item=item,
                    rules=active_rules,
                    user_id=clean_user_id,
                    promo_code=promo_code,
                )
                if item.item_kind == ItemKind.CREDIT_PACK:
                    base_minor = item.price_minor or 0
                    final_minor = max(0, base_minor - discount.discount_minor)
                    packs.append(
                        PackOfferDTO(
                            id=item.id,
                            display_name=item.display_name,
                            description=item.description,
                            badge=item.badge,
                            display_order=item.display_order,
                            credits_amount=item.credits_amount,
                            original_amount=MoneyDTO(
                                amount_minor=base_minor,
                                currency=item.currency,
                            ),
                            discount_amount=MoneyDTO(
                                amount_minor=discount.discount_minor,
                                currency=item.currency,
                            ),
                            final_amount=MoneyDTO(
                                amount_minor=final_minor,
                                currency=item.currency,
                            ),
                            applied_discounts=list(discount.applied_discounts),
                        )
                    )
                elif item.item_kind == ItemKind.BILLABLE_ACTION:
                    final_credits = max(
                        0, item.credits_amount - discount.discount_credits
                    )
                    actions.append(
                        ActionOfferDTO(
                            id=item.id,
                            display_name=item.display_name,
                            description=item.description,
                            display_order=item.display_order,
                            original_credits=item.credits_amount,
                            discount_credits=discount.discount_credits,
                            final_credits=final_credits,
                            discount_amount=MoneyDTO(
                                amount_minor=discount.discount_minor,
                                currency=item.currency,
                            ),
                            applied_discounts=list(discount.applied_discounts),
                        )
                    )

            return PersonalizedOffersResult(packs=packs, actions=actions)
