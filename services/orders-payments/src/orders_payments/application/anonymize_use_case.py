"""Manual user financial anonymization use case (shadow-row pattern, D-025)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime

from orders_payments.application._helpers import require_non_empty, utc_now
from orders_payments.application.dto import AnonymizeUserCommand, AnonymizeUserResult
from orders_payments.domain.errors import AnonymizationBlockedError, InvalidInputError
from orders_payments.ports.repositories import OrdersUnitOfWork


class AnonymizeUserFinancialsUseCase:
    """Anonymize a user's financial records across all 8 tables in a single UoW."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        anonymization_salt: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._anonymization_salt = anonymization_salt
        self._clock = clock or utc_now

    async def execute(self, command: AnonymizeUserCommand) -> AnonymizeUserResult:
        user_id = require_non_empty(command.user_id, "user_id")
        if not self._anonymization_salt:
            raise InvalidInputError("ANONYMIZATION_SALT must be configured")

        digest = hashlib.sha256(
            f"{self._anonymization_salt}:{user_id}".encode()
        ).hexdigest()[:16]
        anon_id = f"anon_{digest}"
        now = self._clock()

        async with self._uow_factory() as uow:
            if not command.force:
                active_hold = await uow.holds.get_active_for_user(user_id)
                if active_hold is not None:
                    raise AnonymizationBlockedError(
                        f"User {user_id} has an active credit hold ({active_hold.id}); "
                        "pass force=True to override"
                    )
                pending_claim = await uow.manual_claims.find_pending_for_user(user_id)
                if pending_claim is not None:
                    raise AnonymizationBlockedError(
                        f"User {user_id} has a pending manual claim "
                        f"({pending_claim.id}); pass force=True to override"
                    )

            rows_updated = await uow.wallets.anonymize_user_records(
                user_id,
                anon_id,
                now=now,
            )
            await uow.commit()

        return AnonymizeUserResult(
            original_user_id=user_id,
            anonymized_user_id=anon_id,
            rows_updated=rows_updated,
        )
