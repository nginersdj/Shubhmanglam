"""CLI entrypoint for manual user financial record anonymization (D-025).

Usage:
    python -m orders_payments.worker.anonymize <user_id> [--force]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from shared.errors import DomainError

from orders_payments.application.dto import AnonymizeUserCommand
from orders_payments.bootstrap import build_container
from orders_payments.settings import OrdersSettings


async def _run(user_id: str, *, force: bool) -> int:
    settings = OrdersSettings()
    container = build_container(settings, enable_background_workers=False)
    try:
        try:
            result = await container.anonymize_user.execute(
                AnonymizeUserCommand(user_id=user_id, force=force)
            )
        except DomainError as exc:
            print(
                json.dumps(
                    {
                        "error": str(exc.domain_status),
                        "message": exc.message,
                    }
                ),
                file=sys.stderr,
            )
            return 1
        print(
            json.dumps(
                {
                    "original_user_id": result.original_user_id,
                    "anonymized_user_id": result.anonymized_user_id,
                    "rows_updated": result.rows_updated,
                }
            )
        )
        return 0
    finally:
        await container.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Anonymize a user's financial records in db_orders."
    )
    parser.add_argument("user_id", help="User ID to anonymize")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Override active hold / pending manual claim safety guard",
    )
    args = parser.parse_args(argv)
    return asyncio.run(_run(args.user_id, force=bool(args.force)))


if __name__ == "__main__":
    sys.exit(main())
