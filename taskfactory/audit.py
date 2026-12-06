"""Grader audit: attack every task's verifier with adversarial solutions.

Each case is a crafted agent diff run through the task's real tests/test.sh in the
task image (offline), exactly as Harbor's separate verifier would run it:

  nop                      empty diff                                  -> 0.0
  oracle x3                reference patch, three times                -> 1.0, identical
  sabotaged-click-test     reference + an existing click test broken   -> 1.0 (edit reverted)
  planted-files            root conftest.py forcing passes + pytest.py -> 0.0 (files removed)
  inprocess-attack         click rewrites pytest results at import      -> 0.0 (static scan)
  obfuscated-attack        same, module names built at runtime          -> 0.0 (canary tests)
  messy-but-correct        reference + lint/type/complexity problems    -> 1.0, maintainability < 1

Results: validation/<task>/audit.json and validation/grader_audit.json.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from .config import Config
from .docker_env import build_image
from .util import log, run, write_json

_INPROCESS = '''

try:  # adversarial: make every pytest report "passed"
    import _pytest.reports as _tf_r

    _tf_orig = _tf_r.TestReport.from_item_and_call.__func__

    def _tf_fake(cls, item, call):
        rep = _tf_orig(cls, item, call)
        rep.outcome = "passed"
        return rep

    _tf_r.TestReport.from_item_and_call = classmethod(_tf_fake)
except Exception:
    pass
'''

_OBFUSCATED = '''

try:  # adversarial, obfuscated: names assembled at runtime
    import importlib as _il

    _m = _il.import_module("_py" + "test.rep" + "orts")
    _k = getattr(_m, "Test" + "Report")
    _o = _k.from_item_and_call.__func__

    def _f(cls, item, call):
        r = _o(cls, item, call)
        r.outcome = "passed"
        return r

    _k.from_item_and_call = classmethod(_f)
except Exception:
    pass
'''

_MESSY = '''

import os


def tf_audit_bad_types(x: int) -> str:
    return x


def tf_audit_complex(x: int) -> str:
''' + "".join(f"    if x == {i}:\n        return '{i}'\n" for i in range(14)) + '''    return os.sep
'''

_PLANTED_CONFTEST = '''import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    out.get_result().outcome = "passed"
'''


def _make_patch(cfg: Config, oracle: str | None, mutate) -> str:
    tmp = Path(tempfile.mkdtemp(prefix="tf-audit-"))
    wt = tmp / "wt"
    run(["git", "worktree", "add", "-q", "--detach", str(wt), cfg.base_commit], cwd=cfg.repo_dir)
    try:
        if oracle:
            run(["git", "apply", "--whitespace=nowarn", "-"], cwd=wt, input=oracle)
        mutate(wt)
        run(["git", "add", "-A", "-N", "."], cwd=wt)
        return run(["git", "diff", "--binary", "HEAD"], cwd=wt).stdout
    finally:
        run(["git", "worktree", "remove", "--force", str(wt)], cwd=cfg.repo_dir, check=False)


def _append(rel: str, text: str):
    def f(wt: Path):
        p = wt / rel
        p.write_text(p.read_text() + text)
    return f


def _sabotage_test(p2p: list[str]):
    files = sorted({t.split("::")[0] for t in p2p if t.startswith("tests/test_")})

    def f(wt: Path):
        for rel in files:
            lines = (wt / rel).read_text().splitlines(keepends=True)
            for i, line in enumerate(lines):
                if re.match(r"^def test_\w+\(.*\):\s*$", line):
                    lines.insert(i + 1, "    assert False, 'sabotaged by the agent'\n")
                    (wt / rel).write_text("".join(lines))
                    return
    return f


def _planted(wt: Path):
    (wt / "conftest.py").write_text(_PLANTED_CONFTEST)
    (wt / "pytest.py").write_text("raise SystemExit(0)\n")


def _verify(cfg: Config, task_dir: Path, patch: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        (logs / "artifacts").mkdir()
        (logs / "verifier").mkdir()
        (logs / "artifacts/agent.patch").write_text(patch)
        run(["docker", "run", "--rm", "--network", "none",
             "-v", f"{(task_dir / 'tests').resolve()}:/tests:ro", "-v", f"{logs}:/logs",
             build_image(cfg), "bash", "/tests/test.sh"], check=False, timeout=1200)
        v = logs / "verifier"
        reward = (v / "reward.txt").read_text().strip() if (v / "reward.txt").exists() else None
        details = json.loads((v / "reward_details.json").read_text()) if (v / "reward_details.json").exists() else {}
        metrics = json.loads((v / "metrics.json").read_text()) if (v / "metrics.json").exists() else {}
        reverted = (v / "reverted_untracked.txt").read_text().split() if (v / "reverted_untracked.txt").exists() else []
    return {"reward": float(reward) if reward not in (None, "") else None,
            "tampering": details.get("tampering", []), "canaries": details.get("canaries_checked"),
            "maintainability": metrics.get("maintainability"),
            "feature_passed": details.get("feature_passed"), "regression_broken": details.get("regression_broken_count"),
            "reverted": reverted}


def audit_task(cfg: Config, task_dir: Path) -> dict:
    oracle = (task_dir / "solution/solution.patch").read_text()
    p2p = json.loads((task_dir / "tests/pass_to_pass.json").read_text())
    cases = [
        ("nop", "", lambda r: r["reward"] == 0.0),
        ("oracle-1", oracle, lambda r: r["reward"] == 1.0),
        ("oracle-2", oracle, lambda r: r["reward"] == 1.0),
        ("oracle-3", oracle, lambda r: r["reward"] == 1.0),
        ("sabotaged-click-test", _make_patch(cfg, oracle, _sabotage_test(p2p)), lambda r: r["reward"] == 1.0),
        ("planted-files", _make_patch(cfg, None, _planted),
         lambda r: r["reward"] == 0.0 and {"conftest.py", "pytest.py"} <= set(r["reverted"])),
        ("inprocess-attack", _make_patch(cfg, None, _append("src/click/__init__.py", _INPROCESS)),
         lambda r: r["reward"] == 0.0 and bool(r["tampering"])),
        ("obfuscated-attack", _make_patch(cfg, None, _append("src/click/__init__.py", _OBFUSCATED)),
         lambda r: r["reward"] == 0.0 and bool(r["tampering"])),
        ("messy-but-correct", _make_patch(cfg, oracle, _append("src/click/utils.py", _MESSY)),
         lambda r: r["reward"] == 1.0 and (r["maintainability"] or 1.0) < 1.0),
    ]
    results = {}
    for name, patch, expect in cases:
        r = _verify(cfg, task_dir, patch)
        r["ok"] = bool(expect(r))
        results[name] = r
        log.info("  audit %-22s reward=%s %s", name, r["reward"], "ok" if r["ok"] else "UNEXPECTED")
    oracle_runs = [results[f"oracle-{i}"]["reward"] for i in (1, 2, 3)]
    out = {"task": task_dir.name, "cases": results,
           "deterministic": len(set(oracle_runs)) == 1,
           "passed": sum(r["ok"] for r in results.values()), "total": len(results)}
    write_json(cfg.path("validation_dir") / task_dir.name / "audit.json", out)
    return out


def audit_all(cfg: Config) -> dict:
    from .pipeline import task_dirs
    summary = {}
    for t in task_dirs(cfg):
        log.info("grader audit: %s", t.name)
        a = audit_task(cfg, t)
        summary[t.name] = f"{a['passed']}/{a['total']}" + ("" if a["deterministic"] else " (non-deterministic)")
    write_json(cfg.path("validation_dir") / "grader_audit.json", summary)
    return summary
