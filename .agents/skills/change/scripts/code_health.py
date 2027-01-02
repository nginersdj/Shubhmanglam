#!/usr/bin/env python3
"""Measure code structure so a refactor can be judged by numbers, not by claims.

    code_health.py PATH...                     report
    code_health.py PATH... --json FILE         report and save as a baseline
    code_health.py PATH... --baseline FILE     fail if a number got worse
    code_health.py PATH... --require TARGET    fail if TARGET misses a limit. TARGET is a folder,
                                               a file, or file.py::Class.method. Repeatable.
                                               --allow KEY excepts one finding (file.py::name).

Exit 0 pass, 1 failed a gate, 2 could not measure.

"unused" and "test only" are candidates, not proof: a name can be reached by a string
built at run time. See references/lld-rules.md before deleting anything.
"""

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))
MAX_FILE_LINES, MAX_FUNCTION_LINES, MAX_COMPLEXITY = 400, 50, 10
SOURCE_DIRS = ("services", "libs", "tools", "tests", "infra")
SKIP_DIRS = {".venv", "__pycache__", ".git", "node_modules", "alembic", ".mypy_cache"}
TITLES = {
    "big_file": f"Files over {MAX_FILE_LINES} lines",
    "long_function": f"Functions over {MAX_FUNCTION_LINES} lines",
    "complex": f"Functions with complexity over {MAX_COMPLEXITY}",
    "stub_class": "Classes that add nothing",
    "noop": "Functions that ignore their input and do nothing",
    "duplicate": "Identical function bodies",
    "unused": "Names nothing refers to",
    "test_only": "Names only tests refer to",
}
# A limit on a file named by --require. "unused" and "test_only" need a human's proof.
REQUIRED = ("big_file", "long_function", "complex", "stub_class", "noop", "duplicate")


def python_files(path):
    if os.path.isfile(path):
        yield path
        return
    for folder, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(folder, name)


def rel(path):
    return os.path.relpath(os.path.realpath(path), ROOT).replace(os.sep, "/")


def is_test(path):
    parts = rel(path).split("/")
    return "tests" in parts or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def parse(path):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return text, ast.parse(text, filename=path)


def body_of(node):
    """The body without its docstring."""
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        if isinstance(body[0].value.value, str):
            return body[1:]
    return body


def dotted(node):
    return ast.unparse(node).split("[")[0]


def walk_definitions(tree, prefix=""):
    """Yield (qualified name, node, enclosing class or None)."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = prefix + node.name
            yield name, node, tree if isinstance(tree, ast.ClassDef) else None
            yield from walk_definitions(node, name + ".")
        else:
            yield from walk_definitions(node, prefix)


def is_interface(cls):
    bases = [dotted(base).split(".")[-1] for base in cls.bases]
    return any(b in ("Protocol", "ABC") for b in bases)


def is_stub_class(cls):
    """A subclass that is empty, or whose only code passes constants to its parent."""
    bases = [dotted(base).split(".")[-1] for base in cls.bases]
    if not bases or cls.decorator_list or is_interface(cls):
        return False
    # Marker subclasses are normal for errors, enums, ORM and schema bases.
    if any(re.search(r"(Error|Exception|Enum|Base|Model|Schema)$", n) for n in [cls.name, *bases]):
        return False
    body = [n for n in body_of(cls) if not isinstance(n, ast.Pass)]
    if not body:
        return True
    if len(body) != 1 or getattr(body[0], "name", "") != "__init__":
        return False
    calls = body_of(body[0])
    if len(calls) != 1 or not isinstance(calls[0], ast.Expr):
        return False
    call = calls[0].value
    if not (isinstance(call, ast.Call) and ast.unparse(call.func) == "super().__init__"):
        return False
    return all(isinstance(a, ast.Constant) for a in [*call.args, *[k.value for k in call.keywords]])


def is_noop(node, owner):
    """Takes arguments, uses none of them, and only passes or returns a fixed value."""
    if node.decorator_list or node.name.startswith("__") or (owner and is_interface(owner)):
        return False
    params = {a.arg for a in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]}
    params -= {"self", "cls"}
    body = body_of(node)
    if not params or len(body) > 1:
        return False
    used = {n.id for stmt in body for n in ast.walk(stmt) if isinstance(n, ast.Name)}
    if params & used:
        return False
    if not body or isinstance(body[0], ast.Pass):
        return True
    return isinstance(body[0], ast.Return)


def references(files):
    """Count how often each identifier is mentioned, split by production and test code."""
    production, tests = Counter(), Counter()
    for path in files:
        try:
            _, tree = parse(path)
        except (SyntaxError, UnicodeDecodeError):
            continue
        seen = tests if is_test(path) else production
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                seen[node.id] += 1
            elif isinstance(node, ast.Attribute):
                seen[node.attr] += 1
            elif isinstance(node, ast.alias):
                seen[node.name.split(".")[-1]] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                seen.update(re.findall(r"[A-Za-z_]\w+", node.value) if len(node.value) < 200 else [])
    # Entrypoints and wiring also live outside Python.
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS | {"docs", "prds", ".agents", ".claude", ".codebase-kb"}]
        for name in names:
            if name.endswith((".toml", ".yml", ".yaml", ".ini", ".sh")) or name in ("Dockerfile", "Makefile"):
                with open(os.path.join(folder, name), encoding="utf-8", errors="ignore") as handle:
                    production.update(re.findall(r"[A-Za-z_]\w+", handle.read()))
    return production, tests


def complexity(files):
    local = os.path.join(ROOT, ".venv", "bin", "ruff")
    ruff = local if os.path.exists(local) else shutil.which("ruff")
    if not ruff:
        raise RuntimeError("ruff not found: run `uv sync` first")
    run = subprocess.run(
        [ruff, "check", "--isolated", "--no-cache", "--select", "C901",
         "--config", f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
         "--output-format", "json", *files],
        capture_output=True, text=True,
    )
    if run.returncode not in (0, 1):
        raise RuntimeError(run.stderr.strip())
    for item in json.loads(run.stdout or "[]"):
        match = re.search(r"`(.+)` is too complex \((\d+) >", item["message"])
        if match:
            yield rel(item["filename"]), match[1], item["location"]["row"], int(match[2])


def measure(paths):
    files = sorted({f for p in paths for f in python_files(p) if not is_test(f)})
    if not files:
        raise RuntimeError("no Python source files under: " + ", ".join(paths))
    everything = [f for d in SOURCE_DIRS for f in python_files(os.path.join(ROOT, d))]
    production, tests = references(everything)

    findings = []  # (kind, key, value, location)
    bodies = defaultdict(list)
    names_by_line = {}
    total = 0
    for path in files:
        text, tree = parse(path)
        name = rel(path)
        lines = text.count("\n")
        total += lines
        if lines > MAX_FILE_LINES:
            findings.append(("big_file", name, lines, name))
        fake = os.path.basename(path).startswith("fake")
        for qualified, node, owner in walk_definitions(tree):
            key, where = f"{name}::{qualified}", f"{name}:{node.lineno}"
            names_by_line[(name, node.lineno)] = qualified
            dunder = node.name.startswith("__")
            if not node.decorator_list and not dunder and not node.name.startswith("test_"):
                if not production[node.name]:
                    findings.append(("test_only" if tests[node.name] else "unused", key, 1, where))
            if isinstance(node, ast.ClassDef):
                if not fake and is_stub_class(node):
                    findings.append(("stub_class", key, 1, where))
                continue
            length = node.end_lineno - node.lineno + 1
            if length > MAX_FUNCTION_LINES:
                findings.append(("long_function", key, length, where))
            if not fake and is_noop(node, owner):
                findings.append(("noop", key, 1, where))
            body = body_of(node)
            if body and body[-1].end_lineno - body[0].lineno >= 5:
                bodies[ast.dump(ast.Module(body=body, type_ignores=[]))].append((key, where))

    for name, function, row, score in complexity(files):
        qualified = names_by_line.get((name, row), function)
        findings.append(("complex", f"{name}::{qualified}", score, f"{name}:{row}"))
    for copies in bodies.values():
        if len(copies) > 1:
            for key, where in copies:
                findings.append(("duplicate", key, len(copies), where))

    return {
        "paths": [rel(p) for p in paths],
        "total_lines": total,
        "files": len(files),
        "findings": {kind: {k: {"value": v, "at": at} for t, k, v, at in findings if t == kind}
                     for kind in TITLES},
    }


def report(result, before=None, top=15):
    old = before or {}
    arrow = lambda was, now: f"{was} -> {now}" if before else str(now)
    print(f"{', '.join(result['paths'])}")
    print(f"source files: {arrow(old.get('files'), result['files'])}, "
          f"lines: {arrow(old.get('total_lines'), result['total_lines'])}")
    for kind, title in TITLES.items():
        items = result["findings"][kind]
        print(f"\n{title}: {arrow(len(old.get('findings', {}).get(kind, {})), len(items))}")
        ranked = sorted(items.items(), key=lambda kv: (-kv[1]["value"], kv[0]))
        for key, item in ranked[:top]:
            print(f"  {item['value']:>5}  {key.split('::')[-1]}  ({item['at']})")
        if len(ranked) > top:
            print(f"  ... {len(ranked) - top} more (--top 0 lists all)")


def gate(result, before, required, allowed):
    failures = []
    if before:
        for kind, items in result["findings"].items():
            old = before["findings"].get(kind, {})
            if len(items) > len(old):
                failures.append(f"{TITLES[kind]}: {len(old)} -> {len(items)}")
            for key, item in items.items():
                if key in old and item["value"] > old[key]["value"]:
                    failures.append(f"worse: {key} {old[key]['value']} -> {item['value']}")
    for target in required:
        path, _, function = target.partition("::")
        full = path if os.path.exists(path) else os.path.join(ROOT, path)
        if not os.path.exists(full):
            # A typo must not pass. A target removed on purpose is dropped from the command.
            failures.append(f"target not found: {path}")
            continue
        wanted = rel(full) + (f"::{function}" if function else "")
        if function and function not in {q for q, _, _ in walk_definitions(parse(full)[1])}:
            # Splitting or deleting it is a fine outcome, but a typo looks the same: say so.
            print(f"NOTE: {function} is not in {path}; check this is intended")
        for kind in REQUIRED:
            for key, item in result["findings"][kind].items():
                inside = key == wanted or key.startswith(wanted + ("." if function else "/"))
                if not function:
                    inside = inside or key.startswith(wanted + "::")
                if inside and key not in allowed:
                    failures.append(f"target missed: {TITLES[kind]}: {key} ({item['value']})")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--json")
    parser.add_argument("--baseline")
    parser.add_argument("--require", action="append", default=[])
    parser.add_argument("--allow", action="append", default=[])
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()
    try:
        before = None
        if args.baseline:
            with open(args.baseline, encoding="utf-8") as handle:
                before = json.load(handle)
        result = measure(args.paths)
        if before and before["paths"] != result["paths"]:
            raise RuntimeError(f"baseline measured {before['paths']}, this run measures {result['paths']}")
    except (OSError, RuntimeError, SyntaxError, ValueError) as error:
        print(f"ERROR: {error}")
        return 2
    report(result, before, args.top or 10**9)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=1, sort_keys=True)
    failures = gate(result, before, args.require, set(args.allow))
    for failure in failures:
        print("FAIL:", failure)
    if before or args.require:
        print("FAILED" if failures else "PASSED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
