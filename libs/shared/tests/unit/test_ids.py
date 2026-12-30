"""Unit tests for shared.ids (Case shared#1)."""

from __future__ import annotations

import uuid

import pytest
from shared.ids import ALLOWED_PREFIXES, generate_id

EXPECTED_PREFIXES = (
    "usr_",
    "knd_",
    "med_",
    "cln_",
    "hld_",
    "ord_",
    "srv_",
    "clm_",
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
)


def test_shared_1_all_12_prefixes_produce_valid_uuidv7() -> None:
    """shared#1, D-036, D-039, D-041, D-064 & D-083: All 31 prefixes generate UUIDv7."""
    assert set(EXPECTED_PREFIXES) == ALLOWED_PREFIXES

    for prefix in EXPECTED_PREFIXES:
        generated = generate_id(prefix)
        assert generated.startswith(prefix), (
            f"Expected ID {generated!r} to start with {prefix!r}"
        )
        raw_uuid = generated[len(prefix) :]
        parsed = uuid.UUID(raw_uuid)
        assert parsed.version == 7, (
            f"Expected UUIDv7 for {generated!r}, got version {parsed.version}"
        )
        # RFC 9562 variant bits: 19th hex char (index 19 in hyphenated form) in 8,9,a,b
        variant_nibble = str(parsed)[19].lower()
        assert variant_nibble in {"8", "9", "a", "b"}, (
            f"Invalid RFC 9562 variant nibble {variant_nibble!r} in {generated!r}"
        )


def test_shared_1_sequential_ids_unique_and_monotonic() -> None:
    """shared#1: Consecutive IDs are unique and lexicographically non-decreasing."""
    ids = [generate_id("evt_") for _ in range(50)]
    assert len(set(ids)) == len(ids), "Generated IDs must be unique"
    assert ids == sorted(ids), "Sequential UUIDv7 IDs must be monotonically ordered"


@pytest.mark.parametrize("bad_prefix", ["", "bad_", "usr", "USR_", "user_"])
def test_shared_1_invalid_prefix_raises_value_error(bad_prefix: str) -> None:
    """shared#1: Unknown or malformed prefix raises ValueError."""
    with pytest.raises(ValueError):
        generate_id(bad_prefix)
