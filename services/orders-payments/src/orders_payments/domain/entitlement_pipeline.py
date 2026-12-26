"""Pass-ready entitlement evaluation pipeline (REQ-PAY-008)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from orders_payments.domain.entities import ActionType


@dataclass(frozen=True, slots=True)
class EntitlementContext:
    user_id: str
    action_type: ActionType
    credits_required: int
    available_credits: int
    held_credits: int
    is_free_allowance: bool = False


@dataclass(frozen=True, slots=True)
class EntitlementDecision:
    eligible: bool
    credits_required: int
    shortfall_credits: int


class EntitlementStep(Protocol):
    def evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None: ...


class DailyPassStubStep:
    """v1 pass-through stub enabling future daily/unlimited passes."""

    def evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None:
        return None


class WalletBalanceStep:
    """Authoritative v1 wallet balance eligibility check."""

    def evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None:
        if ctx.is_free_allowance or ctx.credits_required <= 0:
            return EntitlementDecision(
                eligible=True,
                credits_required=0,
                shortfall_credits=0,
            )
        shortfall = max(0, ctx.credits_required - ctx.available_credits)
        return EntitlementDecision(
            eligible=shortfall == 0,
            credits_required=ctx.credits_required,
            shortfall_credits=shortfall,
        )


class EntitlementPipeline:
    """Evaluates ordered EntitlementSteps; first non-None decision wins."""

    def __init__(self, steps: Sequence[EntitlementStep] | None = None) -> None:
        self._steps: tuple[EntitlementStep, ...] = tuple(
            steps if steps is not None else (DailyPassStubStep(), WalletBalanceStep())
        )

    def evaluate(self, ctx: EntitlementContext) -> EntitlementDecision:
        for step in self._steps:
            decision = step.evaluate(ctx)
            if decision is not None:
                return decision
        fallback = WalletBalanceStep().evaluate(ctx)
        assert fallback is not None
        return fallback
