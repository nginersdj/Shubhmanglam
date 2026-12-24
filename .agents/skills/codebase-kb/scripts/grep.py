#!/usr/bin/env python3
"""Capped regex/literal search over the indexed files. Use it to find usages and to PROVE negative claims
("no retry logic exists") — the pattern list you searched goes into the PRD.

    python grep.py PATTERN [--path PREFIX] [-F] [-i] [--max 40] [--kind src|test|config|doc] [-c]
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern")
    ap.add_argument("--repo")
    ap.add_argument("--path", default="")
    ap.add_argument("--kind")
    ap.add_argument("-F", action="store_true", help="fixed string")
    ap.add_argument("-i", action="store_true")
    ap.add_argument("-c", action="store_true", help="only count matches per file")
    ap.add_argument("--max", type=int, default=40)
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    prefix = a.path.replace("\\", "/")
    while prefix.startswith("./"):
        prefix = prefix[2:]
    prefix = prefix.strip("/")
    if prefix == ".":
        prefix = ""
    if prefix == KB_DIRNAME or prefix.startswith(KB_DIRNAME + "/"):
        kb = kb_dir(repo)
        recs = []
        if kb.is_dir():
            for p in sorted(kb.rglob("*.md")):
                rel = p.relative_to(repo).as_posix()
                parts = p.relative_to(kb).parts
                if parts and parts[0] in ("tools", "index", "__pycache__"):
                    continue
                recs.append({"path": rel, "kind": "doc"})
    else:
        recs = load_jsonl(kb_dir(repo) / "index" / "files.jsonl")
        if not recs:
            recs = [r for r in (file_record(repo, p) for p in list_repo_files(repo)) if r]
    pat = re.compile(re.escape(a.pattern) if a.F else a.pattern, re.I if a.i else 0)
    total, shown, files = 0, 0, {}
    for r in recs:
        if prefix and not (r["path"] == prefix or r["path"].startswith(prefix + "/")):
            continue
        if a.kind and r["kind"] != a.kind:
            continue
        try:
            lines = (Path(repo) / r["path"]).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, l in enumerate(lines):
            if pat.search(l):
                total += 1
                files[r["path"]] = files.get(r["path"], 0) + 1
                if not a.c and shown < a.max:
                    print(f"{r['path']}:{i + 1}: {l.strip()[:200]}")
                    shown += 1
    if a.c:
        for p, c in sorted(files.items(), key=lambda kv: -kv[1])[:a.max]:
            print(f"{c:>5}  {p}")
    print(f"-- {total} match(es) in {len(files)} file(s) for /{a.pattern}/" + (f" under {a.path}" if a.path else "") +
          (f"; {total - shown} not shown (narrow with --path)" if not a.c and total > shown else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
