# Limits and failure modes

Know these so the KB is trusted for what it is good at and doubted where it is weak.

- **Static only.** No execution: runtime values, DB contents, feature flags, env values, network responses and
  deployment topology are unknowable. PRDs must mark them `UNKNOWN:`.
- **Dynamic code.** Reflection, `getattr`, decorators that register handlers at import time, metaprogramming, code
  generation, dependency injection containers, string-built SQL/routes: callers and wiring may be invisible to grep and
  to `deps.py`. Mappers should grep for these patterns in the shard and write `UNKNOWN:` for wiring they can't see.
- **Generated / vendored / minified code** is excluded from the index (lockfiles, `vendor/`, `node_modules/`, `dist/`,
  files >1 MB or minified). Questions about it get "not in the indexed files".
- **Symbol extraction.** Python: exact (AST). Other languages: regex + brace matching; end lines can be off for
  unusual formatting, nested/anonymous functions are missed, macros/templates confuse C/C++ detection. Citations are
  still checked against real line counts, and verifiers read the lines, so an approximate range only costs
  precision, not correctness.
- **Import graph.** Heuristic path resolution (aliases like `@/utils`, monorepo workspaces, Go modules, Python
  namespace packages may not resolve). Treat `deps.py` as a lead; confirm with `grep.py`.
- **verify.py cannot judge meaning.** It proves citations exist and named things appear in the cited lines. A claim
  can pass and still overstate. That's why kb-verifier exists, and why large docs are sampled — the retriever's
  confirm-in-code step is the final backstop.
- **Staleness.** Docs are hashes of the files they were written from. `stale.py` detects drift; it can't tell whether
  a change affects a claim, so stale docs are re-mapped, not patched.
- **Multi-repo / monorepo.** Run per repo or per package root (`init_kb.py <package-dir>`), so shard budgets and
  citations stay relative to a root.
- **Non-code knowledge** (tickets, design intent, incident history) isn't in the repo, so it isn't in the KB.
