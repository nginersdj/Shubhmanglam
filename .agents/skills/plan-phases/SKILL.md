---
name: plan-phases
description: Turns docs/tech/BUILD.md and the specs into a checked dependency graph of phases and small tasks under docs/build. Use for "plan the phases", "make the DAG", "order of implementation", "what can run in parallel", or when new requirements or verification fixes change the plan.
---

# Plan phases

`docs/tech/BUILD.md` defines phases and tasks. Derive the DAG from it and keep its task numbers. Do not redesign it. If you think a task is wrong, missing or in the wrong order, say so and ask.

## A new or changed PRD
When a spec has requirements that no task covers, propose new tasks for them in `BUILD.md`'s style, showing where they sit in the order, and add them to `BUILD.md` after approval. When updating an existing `dag.json`, keep task ids and statuses, and propose marking as `stale` any finished task built against something that changed.

## A change request
For `docs/build/changes/CHG-NNN/change.md` with `Status: specs_updated`, this section replaces the stale rule above.
- Add one phase `C<number>` (CHG-001 → `C1`) with tasks `C1.1`, `C1.2`..., also listed under a `## Changes` heading in `BUILD.md`. A `Size: Small` change is one task.
- The phase `depends_on` only the existing phases it builds on.
- Each task's `read` includes the `change.md`. Its `acceptance_tests` include the `CHG-NNN#n` ids it delivers, and every id lands in some task. A change with no new requirement has `requirements: []`.
- `folders` includes the folders of approved tests that must change.
- Finished tasks are not reopened or marked `stale`; the new tasks carry the change.
- Add the phase to `state.json` as `todo`, with its tasks. Leave existing statuses alone.

## A refactor change
Follow the task order in step 5 of the change skill's `references/refactor.md`. The recording task comes first and every other task depends on it. Each hotspot task states its target (the `--require` argument) in the phase card, and carries it in `acceptance_tests` as a `CHG-NNN#n` id. `requirements` is `[]`.

## Read
`BUILD.md`, the requirements inventory if there is one, `contracts/`, and for each task only the service doc sections needed to list its requirements and acceptance tests.

## Splitting
A task must be finishable in one chat with the user approving it once. Split a `BUILD.md` task (`N.M` into `N.Ma`, `N.Mb`) when it has more than about six acceptance tests, several unrelated operations, or a read list too large to hold. Each part must be testable and committable on its own. Show the splits and why before writing them.

Record acceptance tests with the ids the service doc uses. Where they are only numbered, write `<service>#<number>` so they stay unique.

## Write `docs/build/dag.json`
```json
{
  "phases": [{"id": "P1", "title": "<phase title>", "depends_on": ["P0"]}],
  "tasks": [{
    "id": "1.1a", "phase": "P1", "title": "<task title>",
    "depends_on": ["0.1"],
    "folders": ["services/<service>/"],
    "read": ["docs/tech/services/<service>.md", "docs/tech/contracts/ownership.md"],
    "requirements": ["REQ-XXX-001"],
    "acceptance_tests": ["<test id>"]
  }],
  "deferred_requirements": {"REQ-XXX-000": "reason the user approved"}
}
```
Every task's `read` also includes the four documents `BUILD.md` says to always read.

Dependencies are what must exist and be committed before this task can be built and tested. A service that only calls another at runtime, and is tested against a fake, does not depend on it.

Files touched by many tasks (root build and compose files, shared libraries) belong in `folders` of each task that changes them, so the checker does not mark those tasks parallel-safe.

## Phase cards
`docs/build/phases/<id>/card.md`: scope, out of scope, tasks in order, contracts used and produced, test strategy (unit, contract, integration, human), integration points with earlier phases, done criteria.

## Check, then approve
Run `python3 .agents/scripts/check_dag.py`. Fix until it prints `OK`. Never defer a requirement just to make it pass; ask.

Show the user the waves, splits, deferred requirements and parallel-safe pairs. On approval, create `docs/build/state.json` with every task `todo`.

Recommend running tasks one at a time at first. Parallel work needs one git worktree per task and merges by the user.
