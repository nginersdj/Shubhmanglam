#!/usr/bin/env python3
"""Import graph queries from index/imports.jsonl (static, heuristic — confirm important edges with grep.py).

    python deps.py PATH_OR_DIR --out        # what does it import (internal files + external names)
    python deps.py PATH_OR_DIR --in         # which files import it
"""
import argparse, os, posixpath, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

JS_EXT = ["", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", "/index.ts", "/index.tsx", "/index.js", "/index.jsx"]


def build_resolver(recs):
    paths = {r["path"] for r in recs}
    py_names = defaultdict(list)
    for p in paths:
        if p.endswith(".py"):
            parts = p[:-3].split("/")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            for i in range(len(parts)):
                py_names[".".join(parts[i:])].append(p)
    dirs = defaultdict(list)
    for p in paths:
        dirs[posixpath.dirname(p)].append(p)

    def resolve(imp):
        src, lang, mod = imp["path"], imp["lang"], imp["module"]
        if lang == "python":
            if imp.get("rel"):
                base = posixpath.dirname(src)
                for _ in range(imp["rel"] - 1):
                    base = posixpath.dirname(base)
                names = imp.get("names") or []
                cands = []
                if mod:
                    t = posixpath.join(base, mod.replace(".", "/"))
                    cands += [t + ".py", t + "/__init__.py"]
                else:
                    for n in names:
                        t = posixpath.join(base, n)
                        cands += [t + ".py", t + "/__init__.py"]
                    cands.append(posixpath.join(base, "__init__.py"))
                return [c for c in cands if c in paths][:3], "internal"
            hit = py_names.get(mod, [])
            if hit:
                return hit[:3], "internal"
            return [], "external"
        if lang in ("javascript", "typescript"):
            if mod.startswith("."):
                t = posixpath.normpath(posixpath.join(posixpath.dirname(src), mod))
                for e in JS_EXT:
                    if t + e in paths:
                        return [t + e], "internal"
                return [], "unresolved-relative"
            return [], "external-or-alias"
        if lang == "go":
            segs = mod.split("/")
            for i in range(len(segs)):
                d = "/".join(segs[i:])
                if d in dirs and d != posixpath.dirname(src):
                    return sorted(dirs[d])[:5], "internal"
            return [], "external"
        if lang in ("c", "cpp"):
            t = posixpath.normpath(posixpath.join(posixpath.dirname(src), mod))
            if t in paths:
                return [t], "internal"
            hit = [p for p in paths if p.endswith("/" + mod) or p == mod]
            return hit[:3], "internal" if hit else "external"
        if lang in ("ruby", "php"):
            t = posixpath.normpath(posixpath.join(posixpath.dirname(src), mod))
            for c in (t, t + ".rb", t + ".php"):
                if c in paths:
                    return [c], "internal"
            return [], "external"
        return [], "unresolved"
    return resolve


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--repo")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--out", action="store_true")
    g.add_argument("--in", dest="inn", action="store_true")
    ap.add_argument("--max", type=int, default=60)
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    recs, imps = load_jsonl(kb / "index" / "files.jsonl"), load_jsonl(kb / "index" / "imports.jsonl")
    if not imps:
        print("no imports index; run symbols.py build")
        return 1
    resolve = build_resolver(recs)
    t = a.target.rstrip("/")
    match = lambda p: p == t or p.startswith(t + "/")
    rows = []
    for im in imps:
        res, cls = resolve(im)
        if a.out and match(im["path"]):
            rows.append((im["path"], im["line"], im["module"], cls, res))
        elif a.inn and any(match(r) for r in res) and not match(im["path"]):
            rows.append((im["path"], im["line"], im["module"], cls, res))
    print(f"# {'imports of' if a.out else 'importers of'} {t} (static analysis; heuristic resolution)")
    if a.out:
        internal = sorted({r for *_, c, res in rows if c == "internal" for r in res})
        external = sorted({m for _, _, m, c, _ in rows if c != "internal"})
        print("internal files:", ", ".join(internal[:a.max]) or "none")
        print("external/unresolved:", ", ".join(external[:a.max]) or "none")
    else:
        grouped = {}
        for path, line, mod, _, _ in rows:
            grouped.setdefault(path, {"lines": [], "mods": set()})
            grouped[path]["lines"].append(str(line))
            grouped[path]["mods"].add(mod)
        for path, g in list(grouped.items())[:a.max]:
            print(f"{path}  lines {','.join(g['lines'][:6])}  (imports {', '.join(sorted(g['mods']))})")
        if len(grouped) > a.max:
            print(f"... {len(grouped) - a.max} more files")
        if not rows:
            print("none found (dynamic imports, aliases and re-exports may be missed; confirm with grep.py)")
    return 0


if __name__ == "__main__":
    import argparse
    sys.exit(main())
