#!/usr/bin/env python3
"""Print an exact, line-numbered span of a file with a hard size cap. This is the ONLY way agents
should read source in Q&A, so context stays small and every line shown is citable.

    python span.py PATH START [END] [--max 120]
    python span.py PATH --around LINE [--ctx 12]
    python span.py PATH --symbol QUALIFIED_NAME
    python span.py kb:modules/auth.md 30 58          # KB docs use the kb: prefix
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

HARD_MAX = 250


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("start", nargs="?", type=int)
    ap.add_argument("end", nargs="?", type=int)
    ap.add_argument("--repo")
    ap.add_argument("--max", type=int, default=120)
    ap.add_argument("--around", type=int)
    ap.add_argument("--ctx", type=int, default=12)
    ap.add_argument("--symbol")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    path = a.path
    if path.startswith("kb:"):
        full, label = kb_dir(repo) / path[3:], path
    else:
        full, label = Path(repo) / path, path
    if full.name.startswith(".env") and full.name != ".env.example":
        print("ERROR: secrets files are never read")
        return 1
    if not full.is_file():
        print(f"ERROR: file not found: {path}")
        return 1
    lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
    n = len(lines)
    start, end = a.start, a.end
    if a.symbol:
        syms = [s for s in load_jsonl(kb_dir(repo) / "index" / "symbols.jsonl") if s["path"] == path and (s["qname"] == a.symbol or s["name"] == a.symbol)]
        if not syms:
            print(f"ERROR: symbol {a.symbol!r} not found in {path} (try outline.py {path})")
            return 1
        if len(syms) > 1:
            print("note: multiple matches, showing first:", ", ".join(f"{s['qname']}@L{s['start']}" for s in syms))
        start, end = syms[0]["start"], syms[0]["end"]
    elif a.around:
        start, end = max(1, a.around - a.ctx), min(n, a.around + a.ctx)
    if start is None:
        start = 1
    if end is None:
        end = min(n, start + a.max - 1)
    if start < 1 or start > n:
        print(f"ERROR: start {start} out of range (file has {n} lines)")
        return 1
    end = min(end, n)
    cap = min(a.max, HARD_MAX)
    trunc = end - start + 1 > cap
    if trunc:
        end = start + cap - 1
    print(f"{label}:{start}-{end}  (file has {n} lines)")
    w = len(str(end))
    for i in range(start, end + 1):
        print(f"{i:>{w}}| {lines[i - 1][:240]}")
    if trunc:
        print(f"[truncated at the {cap}-line cap; next span starts at line {end + 1}. Read only if needed.]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
