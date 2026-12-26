"""Pure UPI deep-link builder and payment reference helpers."""

from __future__ import annotations

import re
from urllib.parse import urlencode

from orders_payments.domain.errors import InvalidInputError

_UTR_PATTERN = re.compile(r"^[A-Z0-9]{12,22}$")


def format_paise_as_rupees(amount_minor: int) -> str:
    """Format integer paise as rupees with 2 decimal places using zero floats."""
    if isinstance(amount_minor, bool) or amount_minor < 0:
        raise InvalidInputError("amount_minor must be a non-negative integer")
    rupees, paise = divmod(amount_minor, 100)
    return f"{rupees}.{paise:02d}"


def build_upi_deep_link(
    *,
    vpa: str,
    payee_name: str,
    amount_minor: int,
    reference_code: str,
    currency: str = "INR",
) -> str:
    """Build a upi://pay?... deep link using integer paise arithmetic."""
    clean_vpa = vpa.strip()
    clean_payee = payee_name.strip()
    clean_ref = reference_code.strip()
    clean_currency = currency.strip().upper()
    if not clean_vpa:
        raise InvalidInputError("upi_vpa must be non-empty")
    if not clean_payee:
        raise InvalidInputError("upi_payee_name must be non-empty")
    if not clean_ref:
        raise InvalidInputError("reference_code must be non-empty")
    if not clean_currency:
        raise InvalidInputError("currency must be non-empty")

    amount_str = format_paise_as_rupees(amount_minor)
    query = urlencode(
        {
            "pa": clean_vpa,
            "pn": clean_payee,
            "am": amount_str,
            "cu": clean_currency,
            "tn": f"Shubhmanglam {clean_ref}",
            "tr": clean_ref,
        }
    )
    return f"upi://pay?{query}"


def generate_reference_code(order_id: str) -> str:
    """Derive a concise <=24-char unique reference code from an order_id."""
    cleaned = order_id.removeprefix("ord_").replace("-", "").upper()
    token = f"{cleaned[:4]}{cleaned[-12:]}" if len(cleaned) >= 16 else cleaned
    return f"SM-{token}"[:24]


def normalize_and_validate_utr(raw_utr: str) -> str:
    """Strip spaces/hyphens, uppercase, and validate ^[A-Z0-9]{12,22}$."""
    normalized = re.sub(r"[\s-]+", "", raw_utr).upper()
    if not _UTR_PATTERN.fullmatch(normalized):
        raise InvalidInputError(
            "UTR must be 12-22 alphanumeric characters after stripping spaces/hyphens"
        )
    return normalized
