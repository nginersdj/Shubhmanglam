# Design rules for refactoring

The aim is code that one person can manage: each thing has one obvious place, and nothing exists "for later".

## Contents
1. Limits
2. Keep the structure
3. SOLID, in this repo's terms
4. Bare minimum
5. Proving code is unused

## 1. Limits
| Measure | Limit |
|---|---|
| Function complexity | 10 |
| Function length | 50 lines |
| File length | 400 lines |

`scripts/code_health.py` checks them. An exception needs the user's approval and a reason in `change.md`
(a long table of constants is a fair one). Do not meet a limit by moving lines into a helper with no meaning
of its own (`_part2`), or by packing statements onto one line. Split where a name describes the piece.

## 2. Keep the structure
`api/ application/ domain/ ports/ adapters/ worker/` and the dependency direction in
`docs/tech/01-code-architecture.md` stay. Improve inside them. Propose a move or a new subfolder only when a
folder has become hard to scan (more than about 7 files with clear groups), name the group by feature and use the
same name in every layer (`application/payments/`, `domain/payments/`). The user approves each move.

## 3. SOLID, in this repo's terms

**Single responsibility.** One function does one job. A function with a closure per branch is one function, not
many: move each branch to a module-level function or a method that takes its inputs as arguments.

**Open/closed.** Adding a flow, provider or channel means one new file and one registry line, with no edit to
the code that runs them.

```python
# application/flows/registry.py
FLOWS: dict[str, Flow] = {"goal_guided": GoalGuidedFlow(), "core": CoreStepsFlow()}

# application/flows/goal_guided.py: a Flow is one method
class GoalGuidedFlow:
    async def handle(self, turn: Turn) -> TurnResult | None:  # None: let the next step try
        ...
```

A registry earns its place only where there are, or the user has asked for, several variants.

**Substitution.** A fake behaves like the real adapter: same errors, same duplicate handling. Otherwise tests
prove nothing.

**Interface segregation.** A use case asks for the methods it calls, not a whole client.

**Dependency inversion.** `domain/` imports no database, web or HTTP code; `application/` talks to `ports/`.
`lint-imports` enforces this.

## 4. Bare minimum
Remove or do not write:
- a class that only names itself or passes constants to its parent
- a function that only forwards to another with the same arguments
- a handler that does nothing, kept so a list looks complete
- a `Protocol` unless a real and a test version both implement it
- a class where a function does (no state, one method, one variant)
- parameters, settings and config keys nothing reads
- two copies of one logic; keep one, in the service. `libs/shared/` never takes business rules
- shims that keep an old name alive after a move

## 5. Proving code is unused
A script's "nothing refers to this" is a lead. Before calling something unused, search for each of these and
record the searches:
- direct imports and attribute access, including `__init__.py` re-exports
- the name as a string: `getattr`, registries, JSON or template keys, config values
- framework entry: route and event decorators, Pydantic and SQLAlchemy hooks, Alembic
- `pyproject.toml`, Dockerfiles, compose files, `Makefile`, `.env.example`
- values stored in the database or accepted by an admin API (a flow name, a status string)

List **test only** code separately: a fake used by tests stays (it may move next to the tests), a production
function that only a test calls usually goes, together with that test if the test checks no requirement.

Code reachable through a public API, a stored value or a contract is **not** unused. Removing it changes
behaviour and is a separate change.
