#!/usr/bin/env python3
"""Show the structure of files without their bodies: symbols with exact line ranges.

    python outline.py PATH_OR_DIR [more paths] [--max 150] [--all]
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from symbols import extract_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--repo")
    ap.add_argument("--max", type=int, default=150, help="max output lines (default 150)")
    ap.add_argument("--all", action="store_true", help="include tiny/const/heading symbols too")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    recs = load_jsonl(kb_dir(repo) / "index" / "files.jsonl")
    by_path = {r["path"]: r for r in recs}
    targets = []
    for p in a.paths:
        while p.startswith("./"):
            p = p[2:]
        p = p.rstrip("/")
        if p in by_path:
            targets.append(by_path[p])
        else:
            hit = [r for r in recs if r["path"].startswith(p + "/")] if recs else []
            if not hit and (Path(repo) / p).is_file():
                r = file_record(repo, p)
                hit = [r] if r else []
            elif not hit and (Path(repo) / p).is_dir():
                for rel in list_repo_files(repo):
                    if rel.startswith(p + "/"):
                        r = file_record(repo, rel)
                        if r:
                            hit.append(r)
            targets += hit
    if not targets:
        print("no indexed files match:", " ".join(a.paths))
        return 1
    out = []
    for r in sorted(targets, key=lambda r: r["path"]):
        syms, _ = extract_file(repo, r)
        out.append(f"{r['path']}  [{r['lang']}, {r['lines']} lines, {r['kind']}, {'regex-approx' if r['lang'] != 'python' else 'ast-exact'}]")
        shown = 0
        for s in sorted(syms, key=lambda s: (s["start"], -s["end"])):
            if not a.all and s["kind"] in ("const", "macro", "key", "h3") and r["lines"] > 400:
                continue
            depth = s["qname"].count(".") if s["kind"] in ("method", "async method", "class") and "." in s["qname"] else 0
            for d in s.get("decor", [])[:2]:
                out.append("  " + "  " * depth + f"      {d}")
            rng = f"L{s['start']}-{s['end']}" if s["end"] != s["start"] else f"L{s['start']}"
            doc = f"  # {s['doc']}" if s.get("doc") else ""
            sig = s["sig"] if len(s["sig"]) < 110 else s["sig"][:107] + "..."
            if r["lang"] != "python" and s["kind"] in ("function", "method") and s["sig"]:
                label = f"{s['kind']} {sig}"
            else:
                label = f"{s['kind']} {s['name']}{sig}"
            out.append("  " + "  " * depth + f"{rng:<10} {label}{doc}")
            shown += 1
        if shown == 0:
            out.append("  (no symbols extracted — read with span.py if needed)")
    for ln in out[:a.max]:
        print(ln)
    if len(out) > a.max:
        print(f"... {len(out) - a.max} more lines. Narrow the path or raise --max.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
