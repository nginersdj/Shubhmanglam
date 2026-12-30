# Task 2.3c-fix2 Plan

## Files to change
- `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py` (line 146: `"/healthz"` → `"/readyz"`), unlocked and re-locked per `D-084`.
- `docs/tech/DECISIONS.md` (`D-084`).
- `docs/build/test-lock.json` (updated by `tests_lock.py lock`).
- `docs/build/state.json` (reconcile `2.3c-fix1` commit `d3477250c94d11489737943750e81ef4eca906ff`; record `2.3c-fix2` as `awaiting_commit`).

## Deliberately not done
- No change to `docker-compose.yml` or `services/voice-speech/src/`.
