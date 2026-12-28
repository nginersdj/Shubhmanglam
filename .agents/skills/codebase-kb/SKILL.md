---
name: codebase-kb
description: >-
  Builds a citation-backed knowledge base of this repository once, keeps it current, and answers questions from it
  so source files are not loaded wholesale. Use this skill whenever the user asks to index, document, map or
  understand the codebase, to build or refresh the knowledge base, or asks how something works, where something is
  defined or used, how services call each other, why something happens, or what a change would break - even if they
  never say "knowledge base", and whenever a .codebase-kb/ folder exists. Do not use it to write or fix code.
---

# codebase-kb

Turns the repository into small, verified, searchable documents in `.codebase-kb/`, then answers by retrieving only
the lines that matter. Two goals drive every choice:

1. **Context stays small.** Code is read by scripts and isolated subagents, never pasted into this conversation.
2. **Answers contain only what the code supports.** Claims cite `[path:START-END]`; a script rejects bad citations
   and invented names; a second agent checks meaning; unknowns are stated as unknown.

Run commands from the repo root. `<skill>` is `.agents/skills/codebase-kb`.

## Pick the mode
| Situation | Mode |
|---|---|
| No `.codebase-kb/manifest.json` (never built, or interrupted) | BUILD |
| The user asks about the code and the knowledge base exists | ASK (never rebuild just to answer) |
| The user asks to refresh, or `stale.py` / `pending.py` list work | BUILD again: it only redoes what is pending |
| The user wants it to update itself on push | STAY CURRENT |

## BUILD
1. Prepare (no model cost, safe to repeat):
   ```bash
   python3 <skill>/scripts/init_kb.py .
   python3 .codebase-kb/tools/symbols.py build
   python3 .codebase-kb/tools/index.py
   python3 .codebase-kb/tools/pending.py
   ```
2. Tell the user how many shards are pending, that each takes a writer and a checker agent, and that the checker may
   send work back. A measured 1,400-line shard cost about 170k new tokens
   plus 1M cached, and most shards are larger, so ask the user to check `agy usage`. Ask before starting, and offer a trial on one small shard first (`only`: `["shared"]`).
3. Start the workflow with `run_workflow`, passing the **absolute** path of
   [build_workflow.py](./scripts/build_workflow.py):
   `run_workflow(ScriptPath=..., Description="Build codebase knowledge base", Args={"parallel": 4})`
   It maps and verifies every pending shard, retries rejections, then writes the overview, cross-cutting docs, gaps
   and glossary. It resumes: after an interruption, run it again. For a trial add `"only": ["shared"]`; to spend less,
   add `"model": "flash"` (cheaper, and likely less accurate).
4. Report in at most 10 lines: docs verified, shards still pending and why, top gaps, and how to ask a question.
   Never hide pending or unverified shards.

If `run_workflow` is unavailable, do the same by hand: for each id from `pending.py`, `invoke_subagent` `kb-mapper`
("Document shard <id> following .codebase-kb/PRD-TEMPLATE.md."), then `kb-verifier` on its doc, 3-4 shards at a time,
running `index.py` after each batch; finish with `kb-synthesizer` and verify its docs. Workflows and permissions:
[antigravity.md](./references/antigravity.md).

## STAY CURRENT (after every git push)
`python3 <skill>/scripts/init_kb.py . && python3 <skill>/scripts/install_hook.py .` adds a `pre-push` hook; `--uninstall`
removes it. After a push, [on_push.py](./scripts/on_push.py) runs in the background without delaying it: records the
commits in `history.md`, has `kb-updater` (`kb-mapper` for new code) rewrite the docs the push made stale, then has
`kb-verifier` check them. It does nothing until the knowledge base is built.
- At most 3 shards per push; the rest wait for the next one. `config.json` `"on_push": {"max_shards": 5, "model": "flash"}`.
- Log: `.codebase-kb/index/push.log`. Skip one push: `KB_ON_PUSH=0 git push`. Preview without model calls:
  `python3 .codebase-kb/tools/on_push.py --dry-run --run <old-sha> <new-sha>`.
- It reads the working tree, spends Antigravity quota, and leaves `.codebase-kb/` changes uncommitted. Overview and
  cross-cutting docs are not refreshed this way: run BUILD for those.

## ASK
Invoke the `kb-retriever` subagent with the user's question verbatim and relay its answer, citations included.
If it cannot be invoked, follow [kb-retriever.md](./agents/kb-retriever.md) yourself. For impact, cross-module or
"why" questions see [answering-protocol.md](./references/answering-protocol.md). Questions work before the build too
(symbols and specs are searchable after step 1), but say that no verified documents exist yet.

## How this repository is mapped
[project-config.json](./assets/project-config.json) is copied to `.codebase-kb/config.json`:
- one shard per service and layer (`entry`, `application`, `domain`, `adapters`), plus `shared`, `eval-cli`,
  `platform`; large layers are split by file;
- `prds/`, `docs/build/` and `data/` are ignored; tests are searchable but not documented;
- `docs/tech/` is searched directly as SPEC SECTIONS rather than re-summarised.

## Tools (`python3 .codebase-kb/tools/<name>`; output is capped)
| Tool | Purpose |
|---|---|
| `search.py "question"` | Pointers to PRD sections, specs, symbols, files; refreshes the index after code changes |
| `span.py PATH S E` / `--symbol Name` / `kb:doc.md S E` | Read an exact line-numbered span |
| `wiring.py [word]` | Which internal client call lands on which service endpoint |
| `outline.py`, `grep.py`, `deps.py` | Structure without bodies; capped search and proof of absence; imports |
| `verify.py`, `index.py` | Citation gate; rebuild search index and manifest (one process at a time) |
| `pending.py`, `stale.py` | Shards still to do; docs that no longer match the code |

## The anti-hallucination contract (applies to every agent and to you)

- **Code is the only source of truth.** Not memory of the framework, the project's public docs, or "how such systems
  usually work". If a fact isn't in a line you read in this session via a tool, it doesn't go in an answer or a PRD.
- **Every claim is cited** with the tightest `[path:START-END]`. Line numbers come from tool output, never estimated.
- **Observed ≠ intended.** State behaviour. State intent only when a comment/docstring says it (and cite it).
- **Unknown is a valid, valuable answer.** Use `UNKNOWN:` (can't be determined from code: runtime data, reflection,
  generated code, third-party internals, deployment) and `NOT_IN_CODE:` + `searched:` (proven absent by grep).
- **Dependencies are black boxes.** Say how the code calls a library, not what the library does.
- **The checks are layered because each layer misses something:** `verify.py` catches missing/invalid citations and
  invented names/values but not wrong meaning; `kb-verifier` catches wrong meaning but samples large docs; the
  retriever re-reads the cited code at answer time, which catches both stale and wrong docs. Keep all three.

## Context-budget rules

- Main conversation never opens source files larger than ~60 lines directly; use `span.py` (capped) or delegate.
- Never `cat` a KB doc; use `search.py` → `span.py kb:<doc> START END`.
- Keep subagent returns short (the agent files cap them). Don't re-read what a subagent already summarized.
- Typical answer cost: 1 search (~25 lines) + 1-2 PRD sections (~40 lines) + 1-3 code spans (~100 lines).

## Honest limits (say these to the user when relevant; details in `references/limits.md`)

Static reading only: runtime behaviour, data contents, config injected at deploy time, reflection/metaprogramming and
generated code can't be known. Non-Python symbol extraction is regex-based (approximate ranges; method nesting
can be wrong in unusual syntax) — the verifier and span reads compensate, but unusual repos may need hand-checking.
Import graphs are heuristic. Files over 1 MB, binaries, lock files and minified bundles are not indexed.
