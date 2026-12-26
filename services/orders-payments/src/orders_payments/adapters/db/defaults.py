"""Shared default catalog items and service_config values (orders-payments.md §12)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from orders_payments.domain.entities import CatalogItem, ItemKind

DEFAULT_CATALOG_ITEMS: tuple[dict[str, Any], ...] = (
    {
        "id": "pack_1_question",
        "item_kind": ItemKind.CREDIT_PACK.value,
        "display_name": "1 Question Pack",
        "description": "1 credit for a detailed reading or question",
        "badge": None,
        "display_order": 1,
        "is_active": True,
        "price_minor": 4900,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 1,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "pack_3_questions",
        "item_kind": ItemKind.CREDIT_PACK.value,
        "display_name": "3 Questions Pack",
        "description": "3 credits for multiple deep questions",
        "badge": "Most Popular",
        "display_order": 2,
        "is_active": True,
        "price_minor": 9900,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 3,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "pack_10_questions",
        "item_kind": ItemKind.CREDIT_PACK.value,
        "display_name": "10 Questions Pack",
        "description": "10 credits for family and ongoing guidance",
        "badge": None,
        "display_order": 3,
        "is_active": True,
        "price_minor": 29900,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 10,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "initial_overview",
        "item_kind": ItemKind.BILLABLE_ACTION.value,
        "display_name": "Initial Overview",
        "description": "First birth-chart overview reading",
        "badge": None,
        "display_order": 1,
        "is_active": True,
        "price_minor": None,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 1,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "deep_question",
        "item_kind": ItemKind.BILLABLE_ACTION.value,
        "display_name": "Deep Question",
        "description": "Detailed astrological reading for a specific question",
        "badge": None,
        "display_order": 2,
        "is_active": True,
        "price_minor": None,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 1,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "post_confirm_edit",
        "item_kind": ItemKind.BILLABLE_ACTION.value,
        "display_name": "Post-Confirm Edit",
        "description": "Edit birth details after confirmation (1st edit free)",
        "badge": None,
        "display_order": 3,
        "is_active": True,
        "price_minor": None,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 1,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "profile_unlock",
        "item_kind": ItemKind.BILLABLE_ACTION.value,
        "display_name": "Family Profile Unlock",
        "description": "One-time unlock for an additional family profile",
        "badge": None,
        "display_order": 4,
        "is_active": True,
        "price_minor": None,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 1,
        "default_expiry_days": None,
        "metadata_json": {},
    },
    {
        "id": "profile_unlock_and_reading",
        "item_kind": ItemKind.BILLABLE_ACTION.value,
        "display_name": "Family Profile Unlock & Reading",
        "description": "Atomic unlock and first reading for a family profile",
        "badge": None,
        "display_order": 5,
        "is_active": True,
        "price_minor": None,
        "mrp_minor": None,
        "currency": "INR",
        "credits_amount": 2,
        "default_expiry_days": None,
        "metadata_json": {},
    },
)

DEFAULT_SERVICE_CONFIG: dict[str, Any] = {
    "service_enabled": True,
    "active_payment_mode": "razorpay",
    "razorpay_to_manual_fallback": False,
    "upi_vpa": "shubhmanglam@upi",
    "upi_payee_name": "Shubhmanglam",
    "payment_link_reuse_minutes": 30,
    "manual_claim_expiry_hours": 72,
    "hold_orphan_timeout_minutes": 10,
    "hold_max_ceiling_minutes": 15,
    "welcome_credits_amount": 1,
    "free_post_confirm_edits_limit": 1,
}


def default_catalog_items() -> list[CatalogItem]:
    """Return fresh domain CatalogItem instances matching DEFAULT_CATALOG_ITEMS."""
    return [
        CatalogItem(
            id=str(item["id"]),
            item_kind=ItemKind(item["item_kind"]),
            display_name=str(item["display_name"]),
            description=item["description"],
            badge=item["badge"],
            display_order=int(item["display_order"]),
            is_active=bool(item["is_active"]),
            price_minor=item["price_minor"],
            mrp_minor=item["mrp_minor"],
            currency=str(item["currency"]),
            credits_amount=int(item["credits_amount"]),
            default_expiry_days=item["default_expiry_days"],
            metadata_json=deepcopy(item["metadata_json"]),
        )
        for item in DEFAULT_CATALOG_ITEMS
    ]


def default_service_config() -> dict[str, Any]:
    """Return a fresh copy of DEFAULT_SERVICE_CONFIG."""
    return deepcopy(DEFAULT_SERVICE_CONFIG)
