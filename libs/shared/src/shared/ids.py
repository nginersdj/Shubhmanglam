"""Prefixed UUIDv7 ID generator."""

from __future__ import annotations

import secrets
import threading
import time
import uuid

ALLOWED_PREFIXES: frozenset[str] = frozenset(
    {
        "usr_",
        "knd_",
        "med_",
        "hld_",
        "ord_",
        "srv_",
        "clm_",
        "cln_",
        "trn_",
        "msg_",
        "evt_",
        "trc_",
        "pol_",
        "llg_",
        "grt_",
        "ldg_",
        "obx_",
        "dsc_",
        "whj_",
        "vlg_",
        "prf_",
        "cmsg_",
        "csum_",
        "shd_",
        "job_",
        "djob_",
        "blk_",
        "alw_",
        "brs_",
        "bit_",
        "ntf_",
    }
)

_LOCK = threading.Lock()
_LAST_TIMESTAMP_MS = 0
_LAST_RAND_A = 0


def _next_uuidv7() -> uuid.UUID:
    """Generate a monotonic RFC 9562 UUIDv7."""
    global _LAST_TIMESTAMP_MS, _LAST_RAND_A

    with _LOCK:
        timestamp_ms = time.time_ns() // 1_000_000
        if timestamp_ms > _LAST_TIMESTAMP_MS:
            _LAST_TIMESTAMP_MS = timestamp_ms
            # Leave 11 bits of randomness so at least 2048 sequential IDs fit in 1 ms
            _LAST_RAND_A = secrets.randbits(11)
        else:
            _LAST_RAND_A += 1
            if _LAST_RAND_A > 0x0FFF:
                _LAST_TIMESTAMP_MS += 1
                _LAST_RAND_A = 0
            timestamp_ms = _LAST_TIMESTAMP_MS

        rand_a = _LAST_RAND_A

    rand_b = secrets.randbits(62)
    value = (
        ((timestamp_ms & 0xFFFFFFFFFFFF) << 80)
        | (0x7 << 76)
        | ((rand_a & 0x0FFF) << 64)
        | (0b10 << 62)
        | rand_b
    )
    return uuid.UUID(int=value)


def generate_id(prefix: str) -> str:
    """Generate a prefixed RFC 9562 UUIDv7 identifier."""
    if prefix not in ALLOWED_PREFIXES:
        raise ValueError(f"Unsupported ID prefix: {prefix!r}")
    return f"{prefix}{_next_uuidv7()}"
