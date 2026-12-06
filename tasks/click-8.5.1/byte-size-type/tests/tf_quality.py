#!/usr/bin/env python3
"""Maintainability metrics for a change to a git checkout (standalone, no network).

Uses the repository's own tool configuration (pyproject.toml):
  ruff   lint violations          (click pins ruff 0.15.9)
  mypy   type errors, strict      (click pins mypy 1.20.0)
  radon  cyclomatic complexity of the functions the change touches

    tf_quality.py snapshot --files src/click/core.py ... --out before.json   # before applying
    (apply the change)
    tf_quality.py snapshot --out after.json                                  # files = changed files
    tf_quality.py compare --before before.json --after after.json --out quality.json

These numbers are reported next to the reward; they never change it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CC_LIMIT = 10  # functions above this are "complex" (radon grade C or worse starts at 11)


def sh(cmd: list[str], cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def changed_files(repo: str) -> list[str]:
    tracked = sh(["git", "diff", "--name-only", "HEAD"], repo).stdout.split()
    untracked = sh(["git", "ls-files", "--others", "--exclude-standard"], repo).stdout.split()
    return sorted({f for f in tracked + untracked if f.startswith("src/") and f.endswith(".py")})


def added_lines(repo: str) -> dict[str, set[int]]:
    """Line numbers (in the current files) added or changed relative to HEAD."""
    out: dict[str, set[int]] = {}
    cur = None
    for line in sh(["git", "diff", "-U0", "HEAD"], repo).stdout.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif cur and line.startswith("@@"):
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            start, n = int(m.group(1)), int(m.group(2) or 1)
            out.setdefault(cur, set()).update(range(start, start + n))
    for f in sh(["git", "ls-files", "--others", "--exclude-standard"], repo).stdout.split():
        p = Path(repo, f)
        if p.is_file() and f.endswith(".py"):
            out[f] = set(range(1, len(p.read_text(errors="replace").splitlines()) + 1))
    return out


def ruff(repo: str, files: list[str]) -> dict[str, list[str]]:
    res: dict[str, list[str]] = {f: [] for f in files}
    if not files:
        return res
    p = sh(["ruff", "check", "--no-fix", "--exit-zero", "--output-format", "json", *files], repo)
    for v in json.loads(p.stdout or "[]"):
        rel = str(Path(v["filename"]).resolve().relative_to(Path(repo).resolve()))
        res.setdefault(rel, []).append(v.get("code") or "?")
    return res


def mypy(repo: str) -> dict[str, int]:
    """Strict mypy over the project's configured files; error count per file."""
    p = sh([sys.executable, "-m", "mypy", "--no-error-summary", "--no-pretty",
            "--cache-dir", "/tmp/tf_mypy_cache"], repo)
    counts: dict[str, int] = {}
    for line in p.stdout.splitlines():
        m = re.match(r"^(.+?\.py):\d+(?::\d+)?: error:", line)
        if m:
            counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    return counts


def radon(repo: str, files: list[str]) -> dict[str, list[dict]]:
    res: dict[str, list[dict]] = {f: [] for f in files}
    existing = [f for f in files if Path(repo, f).is_file()]
    if not existing:
        return res
    p = sh([sys.executable, "-m", "radon", "cc", "-j", *existing], repo)
    data = json.loads(p.stdout or "{}")
    for f, blocks in data.items():
        if not isinstance(blocks, list):
            continue
        flat: dict[tuple[str, int], dict] = {}
        for b in blocks:
            # radon lists methods both inside their class block and on their own
            for m in [b, *b.get("methods", [])]:
                if m.get("type") in ("function", "method"):
                    name = f"{m.get('classname')}.{m['name']}" if m.get("classname") else m["name"]
                    flat[(name, m["lineno"])] = {"name": name, "lineno": m["lineno"],
                                                 "endline": m.get("endline", m["lineno"]),
                                                 "cc": m["complexity"]}
        res[f] = list(flat.values())
    return res


def snapshot(repo: str, files: list[str] | None) -> dict:
    files = files if files is not None else changed_files(repo)
    files = [f for f in files if f.endswith(".py")]
    lint, cc, types = ruff(repo, [f for f in files if Path(repo, f).is_file()]), radon(repo, files), mypy(repo)
    return {"files": files,
            "lint": {f: lint.get(f, []) for f in files},
            "functions": cc,
            "type_errors": {f: types.get(f, 0) for f in files},
            "type_errors_total": sum(types.values())}


def compare(before: dict, after: dict, added: dict[str, set[int]]) -> dict:
    files = sorted(set(before["files"]) | set(after["files"]))
    lint_new: dict[str, int] = {}
    for f in files:
        b, a = before["lint"].get(f, []), after["lint"].get(f, [])
        for code in set(a):
            d = a.count(code) - b.count(code)
            if d > 0:
                lint_new[code] = lint_new.get(code, 0) + d
    touched = []
    for f in files:
        lines = added.get(f, set())
        base_cc = {fn["name"]: fn["cc"] for fn in before["functions"].get(f, [])}
        for fn in after["functions"].get(f, []):
            if lines & set(range(fn["lineno"], fn["endline"] + 1)):
                touched.append({"file": f, "name": fn["name"], "cc": fn["cc"],
                                "cc_before": base_cc.get(fn["name"])})
    cc_vals = [t["cc"] for t in touched]
    type_new = max(0, after["type_errors_total"] - before["type_errors_total"])
    complex_fns = [t for t in touched if t["cc"] > CC_LIMIT and (t["cc_before"] or 0) < t["cc"]]
    added_n = sum(len(v) for v in added.values())
    # Documented composite (0..1): each issue the change introduces costs 0.1.
    issues = sum(lint_new.values()) + type_new + len(complex_fns)
    return {
        "lint_new": sum(lint_new.values()), "lint_new_by_code": lint_new,
        "type_errors_new": type_new,
        "functions_touched": len(touched),
        "max_cc_touched": max(cc_vals) if cc_vals else 0,
        "mean_cc_touched": round(sum(cc_vals) / len(cc_vals), 2) if cc_vals else 0,
        "complex_functions_introduced": [f"{t['file']}:{t['name']} (cc {t['cc_before']} -> {t['cc']})"
                                         for t in complex_fns][:20],
        "added_lines": added_n,
        "maintainability": round(max(0.0, 1.0 - 0.1 * issues), 2),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot"); s.add_argument("--repo", default="/app")
    s.add_argument("--files", nargs="*"); s.add_argument("--out", required=True)
    c = sub.add_parser("compare"); c.add_argument("--repo", default="/app")
    c.add_argument("--before", required=True); c.add_argument("--after", required=True)
    c.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "snapshot":
        Path(a.out).write_text(json.dumps(snapshot(a.repo, a.files), indent=1))
    else:
        before, after = json.loads(Path(a.before).read_text()), json.loads(Path(a.after).read_text())
        res = compare(before, after, added_lines(a.repo))
        Path(a.out).write_text(json.dumps(res, indent=1))
        print(json.dumps({k: res[k] for k in ("maintainability", "lint_new", "type_errors_new",
                                              "max_cc_touched")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
