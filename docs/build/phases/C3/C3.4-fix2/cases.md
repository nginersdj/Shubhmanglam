# Test Cases: C3.4-fix2 (close C3 re-verify gaps)

Task: `C3.4-fix2` (`CHG-003`, Phase `C3`)
Sources: `docs/build/phases/C3/verify.md`, `docs/build/changes/CHG-003/change.md`, `docs/tech/services/conversation-brain.md` (§6.8, turn queue retry), `docs/tech/DECISIONS.md` (`D-025`, `D-085`, `D-086`, `D-088`)

Status of this list: questions answered by the user (`D-089`; reply copy for a bare confirm with no worry is `D-090`). Auto-approved under autopilot.

## Locked tests affected

| Test | Old | New (`D-089`) |
|---|---|---|
| `tests/unit/test_c3_2_goal_guided_readback_unit.py::test_c3_2_06_pending_confirm_underage_guard_and_kundli_failure`, part (b) | Fake `get_or_create_chart` raises `RuntimeError("astrology-kundli unavailable")`; asserts a reply is sent and `kundli_id is None` | Fake raises `AstrologyError("astrology-kundli unavailable")`; both assertions unchanged |

Evidence: on a scratch copy of the source with only the `except` narrowed, this test fails with `RuntimeError` and the other 386 unit and contract tests pass. `D-089` amends `D-088` and approves this one unlock.

## Case list

| Case | Source | Level | Given | When | Then |
|---|---|---|---|---|---|
| `C3.4-fix2-01` (bug) | `CHG-003#4`, `REQ-CONV-034`, `D-088(1b)` | unit | `goal_guided`, `PENDING_CONFIRM`, all birth slots complete, `probing_state_json = {topic: "career", worry: ""}` | User types `"Confirm"` | Profile `CONFIRMED`, stage `PROBING`; stored `worry` stays empty and `topic` stays `career`; reply asks for the worry (`?`); no reading starts. Fails today: `worry == "Confirm"`. |
| `C3.4-fix2-02` | `CHG-003#4`, `D-088(1b)`, §6.8 (no worry known: ask) | unit | Same as `01` | `"Ji theek hai"`, `"Haan"`, or a `birth_confirm` tap (parametrized) | Same as `01`: the confirm text is never stored as `worry` and no reading starts. Today `"Ji theek hai"` is stored as the worry and `"Haan"` starts a reading with no worry. |
| `C3.4-fix2-03` | `CHG-003#4`, `CHG-003` clarification 4 (never make users repeat a worry) | unit | Same as `01` | `"haan, meri job 6 mahine se atki hai"` | Profile confirmed; stored `worry` contains the job problem; the user is not asked which topic they want. |
| `C3.4-fix2-04` | §6.8 probing cap (a), `CHG-003#4` | unit | Same as `01` with `probe_count = 2` | `birth_confirm` tap | `initial_overview` reading starts (as today); `"Confirm"` is not stored as `worry`. |
| `C3.4-fix2-05` | `D-086(3)`, `D-088(1a)` | unit | `PENDING_CONFIRM` profile; fake `get_or_create_chart` raises `RuntimeError` or `ValueError` (parametrized) | `BirthCollectionService.confirm_profile()` is called | The same exception propagates; no confirmation reply is returned; `kundli_id` stays `None`. |
| `C3.4-fix2-06` | `D-086(3)`, §6.8 (graceful fallback if `astrology-kundli` fails) | unit | As `05`, fake raises `AstrologyError` (503), `AstrologyNotFoundError` or `AstrologyLocationError` (parametrized) | Same call | Nothing is raised; the existing fallback result, log and alert are the same as before the change; `kundli_id` stays `None`; captured logs contain no name, birth date or birthplace. |
| `C3.4-fix2-07` (integration with the astrology client) | `D-088(1a)`, §6.8 | unit | Real `HttpAstrologyClient` with a fake HTTP transport that times out, refuses the connection, or returns 503 | User confirms | The client raises `AstrologyError`; the turn sends the graceful fallback and does not crash. |
| `C3.4-fix2-08` | `D-088(1a)`, turn queue retry (`D-025`) | unit | `goal_guided` `PENDING_CONFIRM`; chart call raises `RuntimeError` | The turn is processed by `claim_and_process_next()` | The turn is not marked `completed`; no confirmation success message is sent; no `FOR UPDATE` lock stays held; the error is logged with `turn_id` or `trace_id`. |
| `C3.4-fix2-09` (restart and retry) | `D-025`, `CHG-003#4` | integration | Real Postgres; the turn in `08` has failed | The lease expires and the turn is claimed again with a healthy astrology fake | Before the retry the stored profile is still `pending_confirm` with `kundli_id` NULL; the retry confirms it and moves to `PROBING`. The in-memory store cannot prove this because it has no rollback. |
| `C3.4-fix2-10` | `CHG-003#4`, `D-088(1b)` | integration | Real Postgres, state as in `01` | `"Confirm"` turn | Persisted `probing_state_json.worry` is empty; profile `confirmed`; stage `probing`. |
| `C3.4-fix2-11` (still works) | `CHG-003#4`, `CHG-003#6`, `D-088(2)`, `Stays the same` | unit | Existing locked tests | Run `test_c3_2_07`, `09`, `10`, `12`, `test_c3_4_fix1_01`, `02`, `10`, `test_3_2a_6`, and part (a) of `test_c3_2_06` | All pass unchanged: saved worry still goes on to probing or reading; a worry during `PENDING_CONFIRM` still gets the ack, exact read-back and both buttons with `require_cta=True`; age guard and legacy flows unchanged. |
| `C3.4-fix2-12` | `D-088(1c)`, `verify.md` (LOW: ruff) | unit | Root `pyproject.toml` | Test reads `[tool.ruff] exclude`; then run `uv run ruff check .` and `uv run ruff format --check .` | `.claude` is listed and the earlier entries are still listed; both commands exit 0 (today: 18 errors, 3 files to reformat); no file under `.claude/` is modified. |
| `C3.4-fix2-13` (regression gate) | Phase `C3` card, `D-088(3)` | integration | Postgres 18 on `127.0.0.1:5433`, test doubles for all providers | Run conversation-brain unit, contract and integration suites, `lint-imports`, `mypy libs services tools`, `tests_lock.py check` | All pass. Anything that cannot run is reported as not run. |
| `C3.4-fix2-14` | `CHG-003#4`, `CHG-003#6`, §6.8 | human | Local stack, `goal_guided` test user | 1. Send name, birth date, time with AM/PM and place until the read-back with `[Confirm]`/`[Fix]` appears. 2. Run `docker compose stop astrology-kundli`. 3. Tap `[Confirm]`. 4. Run `docker compose start astrology-kundli`. 5. Send `Confirm`. 6. With a second fresh user, send only `career`, complete the details, then type `Confirm`. | Step 3: a polite retry/error message, not silence. Step 5: confirmation succeeds. Step 6: the bot asks what the career worry is, and never treats "Confirm" as the worry. |

## Added after round 1 (`D-091`)

| Case | Source | Level | Given | When | Then |
|---|---|---|---|---|---|
| `C3.4-fix2-15` | `D-091`, `D-089`, `D-090` | unit | Same as `01` | `"Ji, sahi hai ji"`, `"ok, thank you"`, `"haan, sab sahi hai"`, `"Ji, theek hai ji"`, `"Haan, confirm kar dijiye"`, `"Haan, bilkul sahi hai"` (parametrized) | Same as `01`: profile confirmed, no `worry` stored, reply is the `D-090` copy, no reading starts. |
| `C3.4-fix2-16` (still works) | `D-091`, `D-089(2)` | unit | Same as `01` | A confirmation with filler words that also states a worry (parametrized) | Profile confirmed; stored `worry` contains the stated problem; the `D-090` copy is not sent. |

## Added after quality review (`D-092`)

| Case | Source | Level | Given | When | Then |
|---|---|---|---|---|---|
| `C3.4-fix2-17` | `D-092(1)`, `D-091` | unit | `goal_guided`, `PENDING_CONFIRM`; probing state with topic only, nothing saved, or a saved worry | `"ok thank you"`, `"haan ji bilkul"`, `"sab sahi hai"`, `"haan sahi hai 🙏"`, `"ok 👍"` (not read as confirming) | Profile stays `pending_confirm`; read-back with `birth_confirm`/`birth_fix` buttons is sent again; the message is not stored as `worry`; saved topic and worry are unchanged; no reading starts. |
| `C3.4-fix2-18` | `D-092(1)`, `D-090` | unit | Same, with topic only or nothing saved | Emoji-decorated confirmations (`🙏`, skin tone, repeated `👍`, `❤️`) | Profile confirmed; no `worry` stored; reply is the `D-090` copy (topic saved) or the topic question (nothing saved). |
| `C3.4-fix2-19` (still works) | `D-092(2)` boundary, `D-091` | unit | `PENDING_CONFIRM`, nothing saved | Bare or filler-only confirmation | Profile confirmed; no `worry` stored; the topic question is sent. |
| `C3.4-fix2-20` | `D-092(2)`, `D-089(3)`, `CHG-003` clarification 4 | unit | `PENDING_CONFIRM`, nothing saved; also with `probe_count = 2` | A message that confirms and states a worry | Profile confirmed; stored `worry` contains the problem; one reply, not the topic question; same stage and reading calls as with a topic saved. At `probe_count = 2` the reading starts with that worry. |
| `C3.4-fix2-21` (still works) | `D-092(1)`, `D-089(2)` | unit | `PENDING_CONFIRM`, topic saved | Confirmation plus worry ending in an emoji | Worry is stored; the `D-090` copy is not sent. |

## Not covered
- Money: this task touches no hold, spend or credit path.
- The Phase `C3` host gates from `D-088(3)` (`astrology-kundli` DB tests, clean-DB migrations, health checks, `C3.4-fix1-13`) stay at phase level.

## Tests written (locked)

| File | Cases |
|---|---|
| `services/conversation-brain/tests/unit/test_c3_4_fix2_confirm_guard_unit.py` | `01`-`08`, `12`; `15`, `16` added under `D-091` and `17`-`21` under `D-092` (one unlock each, locked again) |
| `services/conversation-brain/tests/integration/test_c3_4_fix2_confirm_guard_integration.py` | `09`, `10` |
| `services/conversation-brain/tests/unit/test_c3_2_goal_guided_readback_unit.py` | `test_c3_2_06` part (b) unlocked and edited per `D-089`, then locked again; used by `11` |

No new test for `11` (existing locked tests), `13` (gate commands) or `14` (human). For `12` the test checks the `pyproject.toml` entry; the two `ruff` commands are run with the gate in `13`.

The messaging gateway sends a button tap with the title as `text` plus `interactive_reply`, so the tap cases use that shape. In `04` the button text shows up in the reading prompt (`User question: Confirm`), and the test asserts on that.

## Open questions

None. See `D-089` and `D-090`.
