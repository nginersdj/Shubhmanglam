#!/usr/bin/env python3
"""Retrieve POINTERS (not content) for a question: PRD sections, symbols, and files that match.
Then read only what you need with span.py. Output is capped so it can't flood the context.

    python search.py "how are refresh tokens validated" [--k 6] [--scope all|docs|symbols|files]
"""
import argparse, json, os, re, sqlite3, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

STOP = {"the", "a", "an", "is", "are", "of", "to", "in", "on", "for", "and", "or", "how", "what", "where", "does", "do", "it",
        "this", "that", "with", "which", "when", "why", "who", "by", "from", "as", "be", "can", "i", "me", "my", "about", "used", "use"}


def terms(q):
    toks = []
    for raw in re.findall(r"[A-Za-z_][\w.]*|\d+", q):
        for part in {raw, *raw.split(".")}:
            if not part:
                continue
            toks.append(part)
            toks.extend(split_identifiers(part).split())
    out, seen = [], set()
    for t in toks:
        t = t.lower()
        if t in STOP or len(t) < 2 or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out[:14]


def fts_query(ts):
    return " OR ".join('"' + t.replace('"', "") + '"' for t in ts)


def stale_flag(manifest, repo, doc_id):
    d = manifest.get("docs", {}).get(doc_id)
    if not d:
        return " [not in manifest: run index.py]"
    changed = 0
    for f, h in d["files"].items():
        p = Path(repo) / f
        if not p.is_file() or sha1_file(p) != h:
            changed += 1
    return f" [STALE: {changed} covered file(s) changed since this doc was written]" if changed else ""


def refresh(repo, kb):
    """Re-index symbols when code changed since the last index, so line numbers are current."""
    known = {r["path"]: r["sha1"] for r in load_jsonl(kb / "index" / "files.jsonl")}
    now = {}
    for rel in list_repo_files(repo):
        r = file_record(repo, rel)
        if r:
            now[rel] = r["sha1"]
    if now == known:
        return
    for cmd in (["scan.py", "--list-only"], ["symbols.py", "build"], ["index.py"]):
        subprocess.run([sys.executable, str(Path(__file__).parent / cmd[0]), *cmd[1:], "--repo", str(repo)],
                       check=True, stdout=subprocess.DEVNULL)
    print("(code changed: index refreshed)")


def glossary_terms(kb, question):
    """Lines '- user word, other => code words' add the right-hand words to the search."""
    p = kb / "glossary.md"
    extra = []
    if p.is_file():
        low = f" {' '.join(terms(question))} "
        for line in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"- (.+?) => (.+)$", line)
            if m and any(terms(a) and f" {' '.join(terms(a))} " in low for a in m.group(1).split(",")):
                extra += terms(m.group(2))
    return extra


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--repo")
    ap.add_argument("--k", type=int, default=6)
    ap.add_argument("--scope", default="all", choices=["all", "docs", "symbols", "files"])
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    dbp = kb / "index" / "kb.sqlite"
    if not dbp.exists():
        print("No index yet. Run: python .codebase-kb/tools/index.py")
        return 1
    refresh(repo, kb)
    ts = list(dict.fromkeys(terms(a.query) + glossary_terms(kb, a.query)))[:24]
    if not ts:
        print("query has no searchable terms")
        return 1
    q = fts_query(ts)
    db = sqlite3.connect(dbp)
    manifest = json.loads((kb / "manifest.json").read_text()) if (kb / "manifest.json").exists() else {}
    print(f"terms: {', '.join(ts)}")
    k = min(a.k, 12)
    if a.scope in ("all", "docs"):
        rows = db.execute("SELECT doc, heading, start, end, bm25(sec, 0, 6, 0, 0, 1, 0.6) r, snippet(sec, 4, '«', '»', ' … ', 14) "
                          "FROM sec WHERE sec MATCH ? ORDER BY r LIMIT ?", (q, k)).fetchall()
        print("\nPRD SECTIONS (read with: span.py kb:<doc> START END)")
        if not rows:
            print("  (none)")
        flagged = {}
        for doc, head, st, en, r, snip in rows:
            did = doc[:-3]
            flagged.setdefault(did, stale_flag(manifest, repo, did))
            print(f"  kb:{doc}:{st}-{en}  § {head}{flagged[did]}")
            flat = re.sub(r"\s+", " ", snip)
            print(f"      {flat[:150]}")
    if a.scope in ("all", "docs"):
        rows = db.execute("SELECT path, heading, start, end, bm25(spec, 0, 6, 0, 0, 1, 0.6) r FROM spec "
                          "WHERE spec MATCH ? ORDER BY r LIMIT ?", (q, min(k, 4))).fetchall()
        print("\nSPEC SECTIONS (what should happen; read with: span.py PATH START END)")
        for path, head, st, en, _ in rows:
            print(f"  {path}:{st}-{en}  § {head}")
    if a.scope in ("all", "symbols"):
        rows = db.execute("SELECT kind, qname, path, start, end, sig, bm25(sym, 8, 6, 0, 0, 0, 0, 2, 2, 1) r FROM sym WHERE sym MATCH ? "
                          "ORDER BY r LIMIT ?", (q, k * 6)).fetchall()
        # prefer implementation over tests (tests are still shown, just after the code they exercise)
        rows = sorted(rows, key=lambda x: x[6] + (1.5 if is_test_path(x[2]) else 0))[:k]
        print("\nSYMBOLS (read with: span.py PATH START END  or  span.py PATH --symbol NAME)")
        if not rows:
            print("  (none)")
        for kind, qn, path, st, en, sig, _ in rows:
            print(f"  {path}:{st}-{en}  {kind} {qn}{(' ' + sig[:70]) if sig and not sig.startswith(('def', 'func', 'fn', 'function', 'public', 'private')) else ''}")
    if a.scope in ("all", "files"):
        rows = db.execute("SELECT path, kind, lines, bm25(fil, 6, 0, 0, 0, 1) r FROM fil WHERE fil MATCH ? ORDER BY r LIMIT ?", (q, min(k, 5))).fetchall()
        print("\nFILES")
        if not rows:
            print("  (none)")
        for path, kind, lines, _ in rows:
            print(f"  {path}  ({kind}, {lines} lines)")
    print("\nIf nothing relevant matched, try different words (identifiers, error strings) or grep.py before concluding it is absent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
