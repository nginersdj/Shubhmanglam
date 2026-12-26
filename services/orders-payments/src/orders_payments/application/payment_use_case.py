"""StartPaymentFlowUseCase: Razorpay 30m link reuse, Manual UPI & fallback toggle."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id

from orders_payments.application._helpers import (
    ensure_service_enabled,
    require_non_empty,
    utc_now,
)
from orders_payments.application.dto import (
    MoneyDTO,
    StartPaymentCommand,
    StartPaymentResult,
)
from orders_payments.domain.discount_engine import DiscountEngine
from orders_payments.domain.entities import (
    ItemKind,
    PaymentMode,
    PaymentOrder,
    PaymentOrderStatus,
    UserWallet,
)
from orders_payments.domain.errors import (
    InvalidInputError,
    PaymentProviderUnavailableError,
)
from orders_payments.domain.state_machine import assert_payment_order_transition
from orders_payments.domain.upi_link import build_upi_deep_link, generate_reference_code
from orders_payments.ports.providers import PaymentGatewayAdapter
from orders_payments.ports.repositories import OrdersUnitOfWork


class StartPaymentFlowUseCase:
    """Create or reuse a Razorpay payment link or Manual UPI deep link."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        payment_gateway: PaymentGatewayAdapter,
        *,
        discount_engine: DiscountEngine | None = None,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._payment_gateway = payment_gateway
        self._discount_engine = discount_engine or DiscountEngine()
        self._alert_sink = alert_sink
        self._clock = clock or utc_now

    async def execute(self, cmd: StartPaymentCommand) -> StartPaymentResult:
        user_id = require_non_empty(cmd.user_id, "user_id")
        pack_id = require_non_empty(cmd.pack_id, "pack_id")
        channel = (cmd.channel or "whatsapp").strip() or "whatsapp"
        now = self._clock()

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)

            item = await uow.catalog.get_item(pack_id)
            if (
                item is None
                or not item.is_active
                or item.item_kind != ItemKind.CREDIT_PACK
                or item.price_minor is None
                or item.credits_amount <= 0
            ):
                raise InvalidInputError(f"Unknown or inactive credit pack: {pack_id!r}")

            config = await uow.config.get_all()
            active_mode = str(
                config.get("active_payment_mode", PaymentMode.RAZORPAY.value)
            )
            if active_mode not in (
                PaymentMode.RAZORPAY.value,
                PaymentMode.MANUAL_UPI.value,
            ):
                raise InvalidInputError(
                    f"Unsupported active_payment_mode: {active_mode!r}"
                )

            fallback_enabled = bool(config.get("razorpay_to_manual_fallback", False))
            reuse_minutes = max(1, int(config.get("payment_link_reuse_minutes", 30)))
            upi_vpa = str(config.get("upi_vpa", "shubhmanglam@upi"))
            upi_payee_name = str(config.get("upi_payee_name", "Shubhmanglam"))

            # Ensure wallet row exists for payment_orders FK without granting welcome
            await uow.wallets.insert_if_absent(
                UserWallet(
                    user_id=user_id,
                    available_credits=0,
                    held_credits=0,
                    welcome_granted=False,
                    free_edits_used=0,
                    paid_orders_count=0,
                    created_at=now,
                    updated_at=now,
                )
            )

            existing = await uow.payment_orders.find_reusable_awaiting_payment(
                user_id=user_id,
                pack_id=pack_id,
                payment_mode=active_mode,
                now=now,
            )
            if (
                existing is not None
                and existing.payment_url
                and existing.link_expires_at is not None
            ):
                await uow.commit()
                return _to_result(existing, reused_existing_link=True)

            rules = await uow.discounts.list_active_rules()
            evaluation = self._discount_engine.evaluate_item(
                item=item,
                rules=rules,
                user_id=user_id,
                promo_code=cmd.promo_code,
            )
            original_amount_minor = item.price_minor
            discount_amount_minor = min(
                original_amount_minor, max(0, evaluation.discount_minor)
            )
            final_amount_minor = original_amount_minor - discount_amount_minor

            order_id = generate_id("ord_")
            reference_code = generate_reference_code(order_id)
            expire_at = now + timedelta(minutes=reuse_minutes)

            order = PaymentOrder(
                id=order_id,
                reference_code=reference_code,
                user_id=user_id,
                channel=channel,
                pack_id=pack_id,
                credits_to_grant=item.credits_amount,
                original_amount_minor=original_amount_minor,
                discount_amount_minor=discount_amount_minor,
                final_amount_minor=final_amount_minor,
                currency=item.currency,
                applied_discounts_json=list(evaluation.applied_discounts),
                payment_mode=active_mode,
                status=PaymentOrderStatus.CREATED,
                created_at=now,
                updated_at=now,
            )

            if active_mode == PaymentMode.MANUAL_UPI.value:
                _apply_manual_upi_activation(
                    order,
                    upi_vpa=upi_vpa,
                    upi_payee_name=upi_payee_name,
                    expire_at=expire_at,
                    now=now,
                )
                await uow.payment_orders.add(order)
                await uow.commit()
                return _to_result(order, reused_existing_link=False)

            # Razorpay mode: commit CREATED order before external HTTP call
            await uow.payment_orders.add(order)
            await uow.commit()

        try:
            link = await self._payment_gateway.create_payment_link(
                order_id=order.id,
                reference_code=order.reference_code,
                amount_minor=order.final_amount_minor,
                currency=order.currency,
                description=item.display_name,
                expire_at=expire_at,
                user_id=user_id,
                notes={
                    "order_id": order.id,
                    "reference_code": order.reference_code,
                },
            )
        except PaymentProviderUnavailableError:
            if fallback_enabled:
                return await self._fallback_to_manual_upi(
                    order=order,
                    upi_vpa=upi_vpa,
                    upi_payee_name=upi_payee_name,
                    expire_at=expire_at,
                    trace_id=cmd.trace_id,
                )
            await self._expire_order_and_alert(order=order, trace_id=cmd.trace_id)
            raise
        except Exception:
            await self._expire_order_only(order)
            raise

        now_done = self._clock()
        async with self._uow_factory() as uow:
            assert_payment_order_transition(
                order.status, PaymentOrderStatus.AWAITING_PAYMENT
            )
            order.provider_link_id = link.provider_link_id
            order.payment_url = link.payment_url
            order.link_expires_at = link.expires_at
            order.status = PaymentOrderStatus.AWAITING_PAYMENT
            order.updated_at = now_done
            await uow.payment_orders.save(order)
            await uow.commit()

        return _to_result(order, reused_existing_link=False)

    async def _fallback_to_manual_upi(
        self,
        *,
        order: PaymentOrder,
        upi_vpa: str,
        upi_payee_name: str,
        expire_at: datetime,
        trace_id: str,
    ) -> StartPaymentResult:
        now_fb = self._clock()
        try:
            _apply_manual_upi_activation(
                order,
                upi_vpa=upi_vpa,
                upi_payee_name=upi_payee_name,
                expire_at=expire_at,
                now=now_fb,
            )
        except Exception:
            await self._expire_order_only(order)
            raise

        async with self._uow_factory() as uow:
            await uow.payment_orders.save(order)
            await uow.commit()

        if self._alert_sink is not None:
            await self._alert_sink.emit(
                AlertPayload(
                    service="orders-payments",
                    severity="warning",
                    category="razorpay_fallback_triggered",
                    message=(
                        "Razorpay unavailable; fell back to Manual UPI "
                        f"for order {order.id}"
                    ),
                    context={
                        "order_id": order.id,
                        "user_id": order.user_id,
                        "pack_id": order.pack_id,
                        "trace_id": trace_id,
                    },
                )
            )
        return _to_result(order, reused_existing_link=False)

    async def _expire_order_only(self, order: PaymentOrder) -> None:
        now_exp = self._clock()
        async with self._uow_factory() as uow:
            assert_payment_order_transition(order.status, PaymentOrderStatus.EXPIRED)
            order.status = PaymentOrderStatus.EXPIRED
            order.updated_at = now_exp
            await uow.payment_orders.save(order)
            await uow.commit()

    async def _expire_order_and_alert(
        self,
        *,
        order: PaymentOrder,
        trace_id: str,
    ) -> None:
        await self._expire_order_only(order)
        if self._alert_sink is not None:
            await self._alert_sink.emit(
                AlertPayload(
                    service="orders-payments",
                    severity="warning",
                    category="razorpay_unavailable",
                    message=(
                        f"Razorpay payment link creation failed for order {order.id}"
                    ),
                    context={
                        "order_id": order.id,
                        "user_id": order.user_id,
                        "pack_id": order.pack_id,
                        "trace_id": trace_id,
                    },
                )
            )


def _apply_manual_upi_activation(
    order: PaymentOrder,
    *,
    upi_vpa: str,
    upi_payee_name: str,
    expire_at: datetime,
    now: datetime,
) -> None:
    upi_url = build_upi_deep_link(
        vpa=upi_vpa,
        payee_name=upi_payee_name,
        amount_minor=order.final_amount_minor,
        reference_code=order.reference_code,
        currency=order.currency,
    )
    assert_payment_order_transition(order.status, PaymentOrderStatus.AWAITING_PAYMENT)
    order.payment_mode = PaymentMode.MANUAL_UPI.value
    order.payment_url = upi_url
    order.link_expires_at = expire_at
    order.status = PaymentOrderStatus.AWAITING_PAYMENT
    order.updated_at = now


def _to_result(
    order: PaymentOrder,
    *,
    reused_existing_link: bool,
) -> StartPaymentResult:
    if order.payment_url is None or order.link_expires_at is None:
        raise RuntimeError(f"PaymentOrder {order.id} missing payment_url/expiry")
    return StartPaymentResult(
        order_id=order.id,
        reference_code=order.reference_code,
        payment_mode=order.payment_mode,
        payment_url=order.payment_url,
        amount=MoneyDTO(
            amount_minor=order.final_amount_minor,
            currency=order.currency,
        ),
        original_amount=MoneyDTO(
            amount_minor=order.original_amount_minor,
            currency=order.currency,
        ),
        discount_amount=MoneyDTO(
            amount_minor=order.discount_amount_minor,
            currency=order.currency,
        ),
        credits_to_grant=order.credits_to_grant,
        reused_existing_link=reused_existing_link,
        link_expires_at=order.link_expires_at,
    )
