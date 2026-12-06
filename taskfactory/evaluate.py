"""Evaluation metrics beyond the guide's nop/oracle matrix.

blind solve     k independent implementations (default 3) written from instruction.md
                alone (no reference patch, no tests, no test feedback) by a strong
                and a weak model; mean reward, solve rate and majority verdict. Graded with the task's own reward rule (compute_reward.py) on
                the same Docker image, with the full click suite. Answers: is the
                instruction sufficient, and does the task separate solvers?
patch coverage  share of the reference patch's added executable lines that the
                feature tests execute (coverage.py, in an image derived from the
                task image). Answers: do the hidden tests exercise the whole feature?
instruction     words and requirement count. Answers: realistic or over-specified?

Results: validation/<task>/evaluation.json (one file per task).
"""

from __future__ import annotations

import importlib.util
import json
import re
import tempfile
import tomllib
from pathlib import Path

from . import prompts
from .analyze import read_source
from .config import Config
from .docker_env import build_image, run_suite
from .llm import LLM, LLMError
from .mutate import added_lines
from .package import strip_canary
from .patching import EditError, build_patch
from .schemas import Implementation
from .util import log, read_json, run, write_json

TEMPLATES = Path(__file__).parent / "templates"
COVERAGE_VERSION = "7.10.7"
from .config import QUALITY_TOOLS  # noqa: E402


def _compute_reward():
    spec = importlib.util.spec_from_file_location("tf_compute_reward", TEMPLATES / "compute_reward.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.compute


def _task(task_dir: Path) -> dict:
    t = task_dir
    return {
        "name": t.name,
        "meta": tomllib.loads((t / "task.toml").read_text())["metadata"],
        "instruction": strip_canary((t / "instruction.md").read_text()),   # what agents see
        "patch": (t / "solution/solution.patch").read_text(),
        "tests": (t / "tests/test_feature.py").read_text(),
        "f2p": json.loads((t / "tests/fail_to_pass.json").read_text()),
        "p2p": json.loads((t / "tests/pass_to_pass.json").read_text()),
    }


# ---------------------------------------------------------------- blind solve

def _solver_files(cfg: Config, task: dict) -> list[str]:
    """What an agent would read first: files the instruction names, the main
    module of the feature area, and the package entry point. The reference
    patch's file list is NOT used."""
    named = re.findall(r"src/click/[\w/]+\.py", task["instruction"])
    files = [*named, task["meta"].get("primary_module", ""), "src/click/__init__.py"]
    out = []
    for f in files:
        if f and f not in out and (cfg.repo_dir / f).is_file():
            out.append(f)
    return out


def blind_solve(cfg: Config, llm: LLM, task: dict, model: str, effort: str, label: str,
                sample: int = 0, hints: bool = False) -> dict:
    """One independent blind attempt. sample > 0 marks the prompt as a separate
    attempt, so each sample is a fresh model answer (and cached as its own entry).
    hints: when an edit's search text is not found, show the model the closest real
    lines of that file (what a tool-using agent would see by reading it). Used by the
    final evaluation; build-time probes keep the original feedback so cached runs replay."""
    source = read_source(cfg, _solver_files(cfg, task), max_chars=400_000)
    note, patch = "", None
    for attempt in range(3):
        user = prompts.BLIND_SOLVE.format(instruction=task["instruction"], source=source)
        if sample:
            user += f"\n\n(Independent attempt {sample + 1}.)"
        if note:  # format feedback only (search text not found); never test results
            user += f"\n\n=== YOUR PREVIOUS EDITS COULD NOT BE APPLIED ===\n{note}\n"
        try:
            impl = llm.structured(stage=f"blind-solve-{label}", model=model,
                                  system=prompts.SYSTEM_SOLVER, user=user,
                                  output=Implementation, effort=effort, max_tokens=64000)
            patch = build_patch(cfg, impl.edits, hints=hints)
            break
        except EditError as e:
            note = str(e)[:1500]
        except LLMError as e:
            return {"model": model, "reward": None, "error": f"model error: {str(e)[:300]}"}
    if patch is None:
        return {"model": model, "reward": 0.0, "error": f"edits never applied: {note[:300]}",
                "edit_attempts": 3}
    res = run_suite(cfg, patch, task["tests"])
    if res.status != "OK":
        return {"model": model, "reward": 0.0, "error": res.status, "edit_attempts": attempt + 1}
    d = _compute_reward()(res.regression, res.feature, task["p2p"], task["f2p"])
    return {"model": model, "reward": d["reward"], "edit_attempts": attempt + 1, "patch": patch,
            "feature_passed": d["feature_passed"], "feature_total": d["feature_total"],
            "regression_broken": d["regression_broken_count"],
            "failed_tests": d["feature_failed"][:20],
            "patch_lines": sum(1 for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++"))}


def probe_attempts(cfg: Config) -> int:
    return int((cfg.raw.get("difficulty") or {}).get("probe_attempts", 3))


def _conclusive(res: dict) -> bool:
    """Graded evidence: the patch applied and the tests ran. A model error or edits
    that never applied are tooling failures, not evidence about difficulty."""
    if res.get("reward") is None:
        return False
    return not str(res.get("error") or "").startswith(("edits never applied", "model error"))


def blind_solve_k(cfg: Config, llm: LLM, task: dict, model: str, effort: str, label: str,
                  k: int | None = None, hints: bool = False) -> dict:
    """k independent blind attempts, summarised. solved = a strict majority of the
    conclusive attempts reach reward 1.0 (one lucky or unlucky sample can't decide)."""
    k = k or probe_attempts(cfg)
    runs = [blind_solve(cfg, llm, task, model, effort, label, sample=i, hints=hints) for i in range(k)]
    good = [r for r in runs if _conclusive(r)]
    solves = sum(1 for r in good if r["reward"] == 1.0)
    best = next((r for r in good if r["reward"] == 1.0), good[0] if good else None)
    out = {"model": model, "attempts": k, "conclusive": len(good), "solves": solves,
           "solve_rate": round(solves / len(good), 3) if good else None,
           "reward": round(sum(r["reward"] for r in good) / len(good), 4) if good else None,
           "solved": (2 * solves > len(good)) if good else None,
           "rewards": [r.get("reward") for r in runs],
           "errors": [r["error"][:200] for r in runs if r.get("error")],
           # per attempt, for the fairness check (taskfactory/fairness_check.py)
           "attempt_details": [{"reward": r.get("reward"), "conclusive": _conclusive(r),
                                "failed_tests": r.get("failed_tests", []),
                                "regression_broken": r.get("regression_broken", 0)} for r in runs]}
    if best:
        out["patch"] = best.get("patch")
        for key in ("feature_passed", "feature_total", "regression_broken", "failed_tests", "patch_lines"):
            if key in best:
                out[key] = best[key]
    if not good:
        out["error"] = (runs[0].get("error") or "no conclusive attempt")[:300]
    return out


# ------------------------------------------------------------- patch coverage

_COV_RUNNER = r"""#!/bin/bash
set -u
cd /app
git apply --whitespace=nowarn /tf/in/solution.patch || { echo APPLY_FAILED > /tf/out/status.txt; exit 0; }
cd /tf/in
export PYTHONDONTWRITEBYTECODE=1
python -m coverage run --data-file=/tf/out/.coverage --source=/app/src/click \
    -m pytest test_feature.py -c /tf/in/pytest.ini --rootdir=/tf/in -p no:cacheprovider -q \
    > /tf/out/pytest.txt 2>&1
python -m coverage json --data-file=/tf/out/.coverage -o /tf/out/coverage.json > /dev/null 2>&1
echo OK > /tf/out/status.txt
"""


def coverage_image(cfg: Config) -> str:
    base = build_image(cfg)
    tag = base.replace("taskfactory/click:", "taskfactory/click-coverage:")
    if run(["docker", "image", "inspect", tag], check=False).returncode != 0:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Dockerfile").write_text(
                f"FROM {base}\nRUN pip install --no-cache-dir coverage=={COVERAGE_VERSION}\n")
            log.info("building image %s", tag)
            run(["docker", "build", "-q", "-t", tag, tmp], timeout=1200)
    return tag


def patch_coverage(cfg: Config, task: dict) -> dict:
    image = coverage_image(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        (tp / "in").mkdir(); (tp / "out").mkdir()
        (tp / "in/solution.patch").write_text(task["patch"])
        (tp / "in/test_feature.py").write_text(task["tests"])
        (tp / "in/pytest.ini").write_text((TEMPLATES / "pytest.ini").read_text())
        (tp / "in/run.sh").write_text(_COV_RUNNER)
        run(["docker", "run", "--rm", "--network", "none", "-v", f"{tp}:/tf", image,
             "bash", "/tf/in/run.sh"], check=False, timeout=900)
        cov = read_json(tp / "out/coverage.json", {}) or {}
    files = cov.get("files", {})
    executable = covered = 0
    missed: list[str] = []
    for f, no, text in added_lines(task["patch"]):
        info = files.get(f"/app/{f}") or files.get(f)
        if not info:
            continue
        ex, miss = set(info.get("executed_lines", [])), set(info.get("missing_lines", []))
        if no in ex:
            executable += 1; covered += 1
        elif no in miss:
            executable += 1; missed.append(f"{f}:{no}: {text.strip()[:80]}")
    return {"added_executable_lines": executable, "covered": covered,
            "line_coverage": round(covered / executable, 4) if executable else None,
            "uncovered": missed[:30]}


# ------------------------------------------------------------ maintainability

_QUALITY_RUNNER = r"""#!/bin/bash
set -u
cd /app
FILES=$(git apply --numstat /tf/in/solution.patch 2>/dev/null | awk '$3 ~ /^src\/.*\.py$/ {print $3}')
python /tf/in/tf_quality.py snapshot --files $FILES --out /tf/out/before.json
git apply --whitespace=nowarn /tf/in/solution.patch || { echo APPLY_FAILED > /tf/out/status.txt; exit 0; }
python /tf/in/tf_quality.py snapshot --out /tf/out/after.json
python /tf/in/tf_quality.py compare --before /tf/out/before.json --after /tf/out/after.json --out /tf/out/quality.json
echo OK > /tf/out/status.txt
"""


def quality_image(cfg: Config) -> str:
    base = build_image(cfg)
    tag = base.replace("taskfactory/click:", "taskfactory/click-quality:")
    if run(["docker", "image", "inspect", tag], check=False).returncode != 0:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Dockerfile").write_text(
                f"FROM {base}\nRUN pip install --no-cache-dir {' '.join(QUALITY_TOOLS)}\n")
            log.info("building image %s", tag)
            run(["docker", "build", "-q", "-t", tag, tmp], timeout=1200)
    return tag


def patch_quality(cfg: Config, patch: str) -> dict:
    """Lint, type and complexity changes a patch introduces (click's own tool config)."""
    image = quality_image(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        (tp / "in").mkdir(); (tp / "out").mkdir()
        (tp / "in/solution.patch").write_text(patch)
        (tp / "in/tf_quality.py").write_text((TEMPLATES / "tf_quality.py").read_text())
        (tp / "in/run.sh").write_text(_QUALITY_RUNNER)
        proc = run(["docker", "run", "--rm", "--network", "none", "-v", f"{tp}:/tf", image,
                    "bash", "/tf/in/run.sh"], check=False, timeout=900)
        q = read_json(tp / "out/quality.json")
        if q is None:
            return {"error": (proc.stderr or proc.stdout)[-500:]}
        return q


# ---------------------------------------------------------------- instruction

def instruction_stats(task: dict) -> dict:
    text = task["instruction"]
    return {"words": len(text.split()),
            "numbered_requirements": len(re.findall(r"^\s*\d+\.\s", text, re.M)),
            "feature_tests": len(task["f2p"])}


def _code_lines(patch: str) -> list[str]:
    out = []
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            t = line[1:].strip()
            if t and not t.startswith(("#", '"""', "'''")):
                out.append(t)
    return out


def implementation_distance(patch: str, reference: str) -> float:
    """1 - similarity of the added code lines (difflib ratio). 0 = same code as the
    reference, 1 = nothing in common. A passing solution with a high distance shows the
    tests accept a genuinely different implementation."""
    import difflib
    return round(1 - difflib.SequenceMatcher(None, _code_lines(patch), _code_lines(reference)).ratio(), 3)


# ---------------------------------------------------------------------- entry

def evaluate_task(cfg: Config, llm: LLM, task_dir: Path, solvers: bool = True) -> dict:
    task = _task(task_dir)
    log.info("evaluating %s", task["name"])
    out: dict = {"task": task["name"], "instruction": instruction_stats(task)}
    out["patch_coverage"] = patch_coverage(cfg, task)
    if solvers:
        from .build import difficulty_from_probes
        out["blind_solve"] = {
            "strong": blind_solve_k(cfg, llm, task, cfg.main_model, cfg.main_effort, "strong", hints=True),
            "weak": blind_solve_k(cfg, llm, task, cfg.critic_model, "high", "weak", hints=True),
        }
        label, inconclusive = difficulty_from_probes(out["blind_solve"]["weak"], out["blind_solve"]["strong"])
        out["difficulty"] = {"label": label, "inconclusive": inconclusive,
                             "rule": "majority of k independent blind attempts (weak, then strong)"}
        from .fairness_check import check
        out["traceability"] = check(task_dir, out)
        if not out["traceability"]["traceable"]:
            log.warning("  %s: failed tests not traced to any stated requirement: %s",
                        task["name"], out["traceability"]["untraced"])
    out["reference_quality"] = patch_quality(cfg, task["patch"])
    vdir = cfg.path("validation_dir") / task["name"]
    vdir.mkdir(parents=True, exist_ok=True)
    for label, res in (out.get("blind_solve") or {}).items():
        patch = res.pop("patch", None)
        if patch:
            (vdir / f"blind_solve_{label}.patch").write_text(patch)
            res["implementation_distance"] = implementation_distance(patch, task["patch"])
            res["quality"] = patch_quality(cfg, patch)
    write_json(vdir / "evaluation.json", out)
    bs = out.get("blind_solve", {})
    log.info("  coverage %s, blind solve strong=%s weak=%s", out["patch_coverage"]["line_coverage"],
             bs.get("strong", {}).get("reward"), bs.get("weak", {}).get("reward"))
    return out
