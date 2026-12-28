#!/usr/bin/env python3
"""Cross-service HTTP wiring: which endpoint each internal client call lands on. Static, computed on every run.

    python3 wiring.py [WORD ...]        # filter by path, service, handler or file, e.g. wiring.py holds
The client file name gives the target service (orders_client.py -> orders-payments).
"""
import argparse, ast, os, re, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

VERBS = {"get", "post", "put", "patch", "delete"}
# client file name fragment -> service directory
TARGETS = {"orders": "orders-payments", "llm": "llm", "astrology": "astrology-kundli", "voice": "voice-speech",
           "media": "media-storage", "gateway": "messaging-gateway", "brain": "conversation-brain"}


def shape(path):
    return re.sub(r"\{[^}]*\}", "{}", path).rstrip("/")


def literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{x}" for v in node.values)
    return None


def scan(repo):
    routes, calls = [], []
    for rel in list_repo_files(repo):
        if not rel.endswith(".py") or "/tests/" in rel:
            continue
        parts = rel.split("/")
        is_route = parts[0] == "services" and "/api/" in rel
        is_client = "/adapters/clients/" in rel or (parts[0] == "tools" and rel.endswith("client.py"))
        if not (is_route or is_client):
            continue
        try:
            tree = ast.parse((Path(repo) / rel).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        if is_route:
            prefix = {}
            for n in ast.walk(tree):
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "APIRouter":
                    p = next((literal(k.value) for k in n.value.keywords if k.arg == "prefix"), "")
                    prefix.update({t.id: p or "" for t in n.targets if isinstance(t, ast.Name)})
            for n in ast.walk(tree):
                if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for d in n.decorator_list:
                    if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in VERBS and d.args:
                        path = literal(d.args[0])
                        if path is not None:
                            full = prefix.get(getattr(d.func.value, "id", ""), "") + path
                            routes.append((parts[1], d.func.attr.upper(), full, rel, n.lineno, n.name))
        else:
            name = parts[-1]
            target = "llm" if "eval_cli" in rel else next((svc for key, svc in TARGETS.items() if key in name), None)
            inside_fstring = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
            docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
            for n in ast.walk(tree):
                if id(n) in inside_fstring | docstrings:
                    continue
                text = literal(n)
                m = re.search(r"/v\d+/[\w\-./{}]*", text) if text and "\n" not in text else None
                if m:
                    calls.append((target, m.group(0), rel, n.lineno))
    return routes, sorted(set(calls), key=lambda c: (str(c[0]), c[1], c[2], c[3]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words", nargs="*")
    ap.add_argument("--repo")
    ap.add_argument("--max", type=int, default=40)
    a = ap.parse_args()
    routes, calls = scan(resolve_repo(a.repo))
    lines, matched = [], set()
    for svc, verb, path, rel, line, fn in sorted(routes):
        callers = [c for c in calls if c[0] == svc and shape(c[1]) == shape(path)]
        matched.update(callers)
        text = f"{svc}  {verb} {path}  {rel}:{line} {fn}"
        if callers:
            text += "".join(f"\n    <- {c[2]}:{c[3]}" for c in callers)
        elif not a.words:
            continue
        lines.append(text)
    for c in calls:
        if c not in matched:
            lines.append(f"UNMATCHED call {c[1]} -> {c[0] or 'unknown service'}  {c[2]}:{c[3]}")
    words = [w.lower() for w in a.words]
    hits = [t for t in lines if all(w in t.lower() for w in words)]
    print("\n".join(hits[:a.max]) or "no wiring matches")
    if len(hits) > a.max:
        print(f"... {len(hits) - a.max} more; add a filter word")
    print("(static match of client URL strings to route decorators; external callers such as webhooks are not shown)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
