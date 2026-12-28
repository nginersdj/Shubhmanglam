# PRD template (reverse-engineered from code)

A PRD here is a **description of what the code does**, written so a reader can answer questions without
opening the source. It is not a wish list. Every block (paragraph, bullet, table row) carries a citation
`[path:START-END]` pointing at the tightest lines that prove it. `verify.py` enforces this.

## Writing rules (why each exists)

- **One claim per bullet, one citation per claim.** Dense bullets make it impossible to tell which line proves what.
- **Cite tight ranges** (a function, a branch, a dict literal), not whole files. Wide cites let wrong claims hide.
- **Backtick only things that literally appear in the cited lines** — identifiers, literals, flags, paths. The verifier
  checks every backticked token against the cited lines. Don't backtick prose words.
- **Describe behaviour, not intent.** "Retries 3 times on `TimeoutError`" is observable. "To improve reliability" is a
  guess unless a comment says so — then cite the comment: `Comment states: "..."`.
- **Say what you could not determine.** Start the block with `UNKNOWN:` (e.g. runtime values, reflection, generated code,
  behaviour of third-party libraries).
- **Prove absence.** `NOT_IN_CODE: no rate limiting in this module. searched: grep "rate|throttle|limit" --path src/api`
  — run the grep with `grep.py` first and list the patterns.
- **Library behaviour is not code behaviour.** Don't state what `requests.get` does; state that the code calls it with
  these arguments [cite]. If the library's semantics matter, mark `UNKNOWN: external library behaviour`.
- **Never fill a section with plausible content.** Omit a section that doesn't apply, or write `NOT_IN_CODE:`.
- **Keep each doc under ~300 lines.** If a module needs more, split it by file group (`modules/auth-session.md`).

## Front matter (required)

```yaml
---
doc: modules/<slug>            # same as the path under .codebase-kb/ without .md
title: <Human title>
kind: module                   # module | overview | cross-cutting | gaps
covers:                        # globs/dirs/files this doc describes; used for staleness + coverage
  - src/auth/
verified: false                # stamped true by verify.py --stamp after mechanical + semantic review
---
```

## Module PRD body

```markdown
# <Title>

## 1. Purpose
What this code area does, in 1-3 sentences, built only from what the code (and its docstrings/comments) says. [cite]

## 2. Responsibilities and behaviour
One bullet per distinct behaviour, phrased as observable requirements ("The module ..."). [cite each]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `login` | function | `(user, password) -> Token` | Validates credentials against ... | [src/auth/login.py:42-77] |
(Functions/classes/endpoints/CLI commands/events other modules or users can call. Use outline.py for the list.)

## 4. Data and state
Models, schemas, tables, caches, files it reads/writes; field names and types as declared. [cite]

## 5. Key flows
Numbered steps for each important path, one citation per step. Include error branches that exist. [cite]

## 6. Dependencies
- Internal: modules it imports/calls (from deps.py, confirmed by a cite to the import line). [cite]
- External: third-party packages/services it uses, and for what call. [cite]

## 7. Configuration
Env vars, flags, settings keys, defaults — exact names and default values. [cite]

## 8. Errors and edge cases handled
Exceptions raised/caught, validation, fallbacks, retries, as implemented. [cite]

## 9. Tests
Which test files exercise this area and which behaviours they assert (names of tests). [cite]

## 10. Unknowns and gaps
UNKNOWN: / NOT_IN_CODE: items that a reader might assume but the code does not settle.
```

## Overview PRD (`00-overview.md`) body

1. System purpose (from README/package metadata + entry points) 2. Architecture map: table of modules → one-line
responsibility → doc link (cite entry points/imports) 3. Main runtime flows end-to-end 4. Tech stack from manifests
5. How to build/run/test (only commands present in Makefile/scripts/CI/README) 6. Pointers to cross-cutting docs.

## Cross-cutting docs (create only those that apply)

`cross-cutting/data-model.md` (all entities/tables), `api-surface.md` (every route/command/RPC with method, path,
handler, auth requirement as coded), `config-env.md` (every env var/setting, where read, default),
`build-test-deploy.md`, `auth.md`, `errors-logging.md`. Same rules: tables with a cite per row.
