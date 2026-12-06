"""Mutation testing: do the feature tests catch deliberately broken implementations?

Deterministic, no AI. For each task we take the lines ADDED by the reference
patch and apply one small fault at a time (flip a comparison, swap and/or,
negate a boolean, drop a raise, change a return value, off-by-one a number,
alter a message string). Each mutant is run against the feature tests in the
same Docker image. A mutant is KILLED if at least one fail-to-pass test stops
passing. Mutants that do not compile are discarded (not counted).
"""

from __future__ import annotations

import random
import re
from dataclasses import asdict, dataclass

from .config import Config
from .docker_env import run_suite
from .patching import diff, worktree
from .util import log, run

OPERATORS: list[tuple[str, str, str]] = [
    ("eq->ne", r"==", "!="),
    ("ne->eq", r"!=", "=="),
    ("lt->le", r"(?<![<>=-])<(?![<=])", "<="),
    ("gt->ge", r"(?<![<>=-])>(?![>=])", ">="),
    ("le->lt", r"<=", "<"),
    ("ge->gt", r">=", ">"),
    ("and->or", r"\band\b", "or"),
    ("or->and", r"\bor\b", "and"),
    ("true->false", r"\bTrue\b", "False"),
    ("false->true", r"\bFalse\b", "True"),
    ("not-removed", r"\bnot\s+", ""),
    ("in->not-in", r"(?<!not )\bin\b(?=\s)", "not in"),
    ("int+1", r"(?<![\w.])([1-9]\d*)(?![\w.])", None),
    ("string-altered", r"(\"[^\"\n]{3,}\"|'[^'\n]{3,}')", None),
]


@dataclass
class Mutant:
    file: str
    line: int
    operator: str
    original: str
    mutated: str
    status: str = ""          # killed | survived | invalid
    failing_tests: int = 0
    killed_by: str = ""       # feature | existing | timeout


def added_lines(patch: str) -> list[tuple[str, int, str]]:
    """(file, new_line_number, text) for every added line of Python source."""
    out, cur, new_no = [], None, 0
    for line in patch.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:] if line.endswith(".py") else None
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            new_no = int(m.group(1)) if m else 0
        elif cur and line.startswith("+") and not line.startswith("+++"):
            out.append((cur, new_no, line[1:]))
            new_no += 1
        elif cur and not line.startswith("-"):
            new_no += 1
    return out


def _is_code(text: str) -> bool:
    s = text.strip()
    return bool(s) and not s.startswith(("#", '"""', "'''", "import ", "from ", "def ", "class ", "@"))


def docstring_lines(source: str) -> set[int]:
    """Line numbers of bare string statements (docstrings): prose, not behaviour.
    A mutant there ("or" -> "and" in a sentence) can never be caught by any test,
    so counting it would understate the kill rate."""
    import ast
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    out: set[int] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            out.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return out


def non_code_lines(cfg: Config, patch: str) -> dict[str, set[int]]:
    """Docstring lines of every file the patch changes, after the patch is applied."""
    out: dict[str, set[int]] = {}
    with worktree(cfg, patch) as wt:
        for file in {f for f, _, _ in added_lines(patch)}:
            p = wt / file
            if p.is_file():
                out[file] = docstring_lines(p.read_text())
    return out


def candidates(patch: str, skip: dict[str, set[int]] | None = None) -> list[Mutant]:
    muts: list[Mutant] = []
    for file, no, text in added_lines(patch):
        if not _is_code(text) or no in (skip or {}).get(file, set()):
            continue
        s = text.strip()
        if s.startswith("raise "):
            indent = text[: len(text) - len(text.lstrip())]
            muts.append(Mutant(file, no, "raise-removed", text, indent + "pass"))
        if s.startswith("return ") and s != "return None":
            indent = text[: len(text) - len(text.lstrip())]
            muts.append(Mutant(file, no, "return-none", text, indent + "return None"))
        for name, pat, rep in OPERATORS:
            m = re.search(pat, text)
            if not m:
                continue
            if name == "int+1":
                new = text[: m.start()] + str(int(m.group(1)) + 1) + text[m.end():]
            elif name == "string-altered":
                q = m.group(1)
                new = text[: m.start()] + q[0] + "MUTATED " + q[1:] + text[m.end():]
            else:
                new = text[: m.start()] + rep + text[m.end():]
            if new != text:
                muts.append(Mutant(file, no, name, text, new))
    return muts


def mutant_patch(cfg: Config, patch: str, m: Mutant) -> str | None:
    with worktree(cfg, patch) as wt:
        p = wt / m.file
        lines = p.read_text().split("\n")
        if m.line - 1 >= len(lines) or lines[m.line - 1] != m.original:
            return None
        lines[m.line - 1] = m.mutated
        p.write_text("\n".join(lines))
        if run(["python3", "-m", "py_compile", str(p)], check=False).returncode != 0:
            return None
        return diff(wt)


def mutation_test(cfg: Config, patch: str, test_code: str, f2p: list[str], max_mutants: int = 14, seed: int = 7,
                  p2p: list[str] | None = None) -> dict:
    """kill_rate counts what the real grader catches: a fail-to-pass test failing, or
    (for mutants the feature tests miss) an existing pass-to-pass test breaking, which
    also scores 0. feature_kill_rate counts the feature tests alone."""
    pool = candidates(patch, non_code_lines(cfg, patch))
    rng = random.Random(seed)
    # Spread across operators: shuffle, then prefer one per operator first.
    rng.shuffle(pool)
    chosen, seen_ops = [], set()
    for m in pool:
        if m.operator not in seen_ops:
            chosen.append(m)
            seen_ops.add(m.operator)
    for m in pool:
        if len(chosen) >= max_mutants:
            break
        if m not in chosen:
            chosen.append(m)
    chosen = chosen[:max_mutants]

    f2p_set = set(f2p)
    for m in chosen:
        mp = mutant_patch(cfg, patch, m)
        if mp is None:
            m.status = "invalid"
            continue
        res = run_suite(cfg, mp, test_code, skip_regression=True, timeout=240)
        if res.status == "TIMEOUT":       # the mutant hangs the tests: they detect it (standard practice)
            m.status, m.failing_tests, m.killed_by = "killed", len(f2p_set), "timeout"
            continue
        if res.status != "OK":
            m.status = "invalid"
            continue
        passing = res.passed("feature") & f2p_set
        m.failing_tests = len(f2p_set - passing)
        m.status = "killed" if m.failing_tests else "survived"
        m.killed_by = "feature" if m.failing_tests else ""
        if m.status == "survived" and p2p:
            full = run_suite(cfg, mp, test_code, skip_regression=False, timeout=900)
            if full.status == "OK" and set(p2p) - full.passed("regression"):
                m.status, m.killed_by = "killed", "existing"

    valid = [m for m in chosen if m.status in ("killed", "survived")]
    killed = [m for m in valid if m.status == "killed"]
    score = len(killed) / len(valid) if valid else None
    by_feature = [m for m in valid if m.killed_by in ("feature", "timeout")]
    log.info("mutation: %d/%d killed (%d invalid; %d by existing tests)", len(killed), len(valid),
             len(chosen) - len(valid), len(killed) - len(by_feature))
    return {
        "feature_kill_rate": round(len(by_feature) / len(valid), 3) if valid else None,
        "candidates": len(pool),
        "tested": len(chosen),
        "valid": len(valid),
        "killed": len(killed),
        "kill_rate": round(score, 3) if score is not None else None,
        "mutants": [asdict(m) for m in chosen],
    }


def cross_task_matrix(cfg: Config, tasks: dict[str, dict]) -> dict:
    """Run every task's reference patch against every task's feature tests.

    tasks: name -> {"patch": str, "tests": str, "f2p": [...]}
    Cell [i][j] = share of task j's fail-to-pass tests passing with task i's patch.
    Distinct tasks give 1.0 on the diagonal and ~0.0 elsewhere.
    """
    names = sorted(tasks)
    cells: dict[str, dict[str, float]] = {}
    for i in names:
        cells[i] = {}
        for j in names:
            res = run_suite(cfg, tasks[i]["patch"], tasks[j]["tests"], skip_regression=True)
            f2p = set(tasks[j]["f2p"])
            share = len(res.passed("feature") & f2p) / len(f2p) if f2p and res.status == "OK" else 0.0
            cells[i][j] = round(share, 3)
    diag = [cells[n][n] for n in names]
    off = [cells[i][j] for i in names for j in names if i != j]
    return {
        "tasks": names,
        "cells": cells,
        "diagonal_min": min(diag) if diag else None,
        "off_diagonal_max": max(off) if off else None,
        "distinct": bool(diag) and min(diag) == 1.0 and (not off or max(off) == 0.0),
    }
