# Test Cases — C1.2-fix2

**Task:** Replace hardcoded datetime in `test_chg_001_same_1_interactive_validation` with `datetime.now(UTC)`
**Locked test file:** `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py`

## Locked Test Change

| Case | Source | Level | Given | When | Then |
|---|---|---|---|---|---|
| `CHG-001#10` | `docs/build/phases/C2/verify.md`, `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py:483` | contract | `_DummySession.now` is set to `datetime.now(UTC)` (replacing hardcoded `datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)` which expires >24h after that timestamp) | `POST /v1/messages` sends (a) valid interactive buttons, (b) malformed interactive shape (missing `buttons`), and (c) 4 buttons | (a) `200 Accepted` regardless of current wall-clock date, (b) `422` error envelope, (c) `400 Invalid Input` error envelope |

### Exact diff in locked test
- **Old (`:483`):** `self.now = datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)`
- **New (`:483`):** `self.now = datetime.now(UTC)`

No assertions change. No production code changes.
