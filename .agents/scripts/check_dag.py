#!/usr/bin/env python3
"""Validate docs/build/dag.json and print the build waves.

Errors (exit 1): duplicate ids, unknown dependencies, cycles, unknown phases,
missing read files, requirements in any doc under docs/tech that no task covers
or defers.
"""
import json
import os
import re
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REQ = re.compile(r"\bREQ-[A-Z]+-\d+\b")


def overlaps(a, b):
    pairs = ((x.rstrip("/") + "/", y.rstrip("/") + "/") for x in a for y in b)
    return any(x.startswith(y) or y.startswith(x) for x, y in pairs)


def check(dag, specs_text):
    errors = []
    phases = {p["id"] for p in dag["phases"]}
    tasks = {}
    for task in dag["tasks"]:
        if task["id"] in tasks:
            errors.append(f"duplicate task id {task['id']}")
        tasks[task["id"]] = task

    for tid, task in tasks.items():
        if task["phase"] not in phases:
            errors.append(f"{tid}: unknown phase {task['phase']}")
        for dep in task.get("depends_on", []):
            if dep not in tasks:
                errors.append(f"{tid}: unknown dependency {dep}")
        for path in task.get("read", []):
            if not os.path.exists(os.path.join(ROOT, path.split("#")[0])):
                errors.append(f"{tid}: read file not found: {path}")
        if not task.get("folders"):
            errors.append(f"{tid}: no folders listed")

    waves, done, ancestors = [], set(), {}
    while len(done) < len(tasks):
        ready = sorted(t for t in tasks if t not in done
                       and all(d in done or d not in tasks for d in tasks[t].get("depends_on", [])))
        if not ready:
            errors.append("dependency cycle among: " + ", ".join(sorted(set(tasks) - done)))
            break
        for tid in ready:
            deps = [d for d in tasks[tid].get("depends_on", []) if d in tasks]
            ancestors[tid] = set(deps).union(*(ancestors[d] for d in deps))
        waves.append(ready)
        done.update(ready)

    covered = {r for t in tasks.values() for r in t.get("requirements", [])}
    covered |= set(dag.get("deferred_requirements", {}))
    wanted = set(REQ.findall(specs_text))
    if wanted - covered:
        errors.append("requirements with no task: " + ", ".join(sorted(wanted - covered)))
    if covered - wanted:
        errors.append("requirements not found in any spec: " + ", ".join(sorted(covered - wanted)))

    shared = []
    ids = sorted(ancestors)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if a not in ancestors[b] and b not in ancestors[a] \
                    and overlaps(tasks[a].get("folders", []), tasks[b].get("folders", [])):
                shared.append(f"{a} and {b}")
    return errors, waves, shared


def main():
    with open(os.path.join(ROOT, "docs/build/dag.json"), encoding="utf-8") as handle:
        dag = json.load(handle)
    specs = []
    for folder, _, names in os.walk(os.path.join(ROOT, "docs/tech")):
        for name in names:
            if name.endswith(".md"):
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    specs.append(handle.read())
    text = "\n".join(specs)
    errors, waves, shared = check(dag, text)
    if not REQ.search(text):
        print("WARNING: no REQ-XXX-000 ids found in docs/tech, so coverage was not checked")
    for number, wave in enumerate(waves, 1):
        print(f"wave {number}: {', '.join(wave)}")
    if shared:
        print("do NOT run in parallel (shared folders): " + "; ".join(shared))
    for error in errors:
        print("ERROR:", error)
    print("FAILED" if errors else "OK")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
