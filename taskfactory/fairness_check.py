"""Failure traceability: is a task hard because of its instruction, or because of its tests?

A task can look hard for the wrong reason: its tests check something the instruction
never states. Then strong agents "fail" a requirement that was never given, and the
difficulty label measures the test writer, not the agent. This check runs on every
blind-solve attempt that produced a graded patch and did not score 1.0:

* every failed feature test must map to at least one numbered requirement (behaviour)
  of the spec, via tests/requirements.json (`untraced` lists the ones that do not);
* breaking an existing click test is always traceable (the instruction says existing
  tests are frozen);
* string literals asserted by the failed tests (exact messages, help text) are looked
  up in instruction.md; ones that do not appear are listed as warnings (a test may
  build a string from parts, so this alone does not fail the check).

A task is `traceable` when no failed test is untraced. `taskfactory release` keeps
untraceable tasks out of the public set (listed as quarantined in MANIFEST.json), so a
"hard" label always means hard to implement from the instruction.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .util import read_json

_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip()


def asserted_literals(test_source: str) -> dict[str, list[str]]:
    """String constants (>= 12 chars, containing a space) used in each test function's
    assert statements: the exact user-visible strings the test checks."""
    out: dict[str, list[str]] = {}
    try:
        tree = ast.parse(test_source)
    except SyntaxError:
        return out
    for fn in tree.body:
        if not (isinstance(fn, ast.FunctionDef) and fn.name.startswith("test")):
            continue
        lits = []
        for node in ast.walk(fn):
            if isinstance(node, ast.Assert):
                for c in ast.walk(node.test):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str) \
                            and len(c.value) >= 12 and " " in c.value:
                        lits.append(c.value)
        out[f"test_feature.py::{fn.name}"] = sorted(set(lits))
    return out


def check(task_dir: Path, evaluation: dict) -> dict:
    tests = task_dir / "tests"
    req = read_json(tests / "requirements.json") or {}
    mapping = req.get("tests") or {}
    known = {b["id"] for b in req.get("behaviours") or []}
    from .package import strip_canary
    instruction = _norm(strip_canary((task_dir / "instruction.md").read_text()))
    literals = asserted_literals((tests / "test_feature.py").read_text())

    failed: dict[str, int] = {}
    attempts = 0
    for side in ("weak", "strong"):
        for a in ((evaluation.get("blind_solve") or {}).get(side) or {}).get("attempt_details") or []:
            if not a.get("conclusive") or a.get("reward") == 1.0:
                continue
            attempts += 1
            for t in a.get("failed_tests") or []:
                failed[t] = failed.get(t, 0) + 1
    untraced = sorted(t for t in failed if not (set(mapping.get(t) or []) & known))
    missing_literals = {t: [l for l in literals.get(t, []) if _norm(l) not in instruction]
                        for t in failed}
    missing_literals = {t: v for t, v in missing_literals.items() if v}
    return {
        "failing_attempts_checked": attempts,
        "failed_tests": failed,                     # test -> number of attempts that failed it
        "requirements_of_failures": {t: mapping.get(t, []) for t in failed},
        "untraced": untraced,
        "literals_not_in_instruction": missing_literals,
        "traceable": not untraced,
        "rule": "every feature test failed by a graded blind attempt maps to a stated requirement",
    }
