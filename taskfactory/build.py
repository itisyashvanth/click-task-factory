"""Stages 4-8 for one idea: spec -> critique -> implement -> tests -> validate -> repair -> fairness.

The implementation and the tests are produced by SEPARATE model calls from the
same instruction (the test writer never sees the patch). Validation in Docker
decides; a repair call may fix either side, using the instruction as the
source of truth.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts
from .analyze import read_source
from .config import Config
from .llm import LLM, LLMError
from .patching import EditError, build_patch, patch_files, worktree
from .schemas import (Critique, FairnessReview, FeatureTests, Idea, Implementation, TestMap,
                      RepairDecision, Spec)
from .util import log, run, write_json
from .validate import Validation, validate_candidate


@dataclass
class BuildResult:
    idea: Idea
    ok: bool = False
    spec: Spec | None = None
    patch: str = ""
    test_code: str = ""
    validation: Validation | None = None
    attempts: list[dict] = field(default_factory=list)
    fairness: dict | None = None
    requirements: dict | None = None
    error: str = ""
    seconds: float = 0.0
    difficulty: str | None = None

    def log_dict(self) -> dict:
        return {
            "idea": self.idea.model_dump(),
            "ok": self.ok,
            "error": self.error,
            "seconds": round(self.seconds, 1),
            "attempts": self.attempts,
            "fairness": self.fairness,
            "difficulty": self.difficulty,
            "fail_to_pass": self.validation.fail_to_pass if self.validation else [],
            "files_changed": patch_files(self.patch) if self.patch else [],
        }


def _source_for(cfg: Config, files: list[str], extra: list[str]) -> str:
    wanted = []
    for f in [*files, *extra]:
        if f and f not in wanted and (cfg.repo_dir / f).is_file():
            wanted.append(f)
    return read_source(cfg, wanted, max_chars=400_000)


def _patched_source(cfg: Config, patch: str) -> str:
    files = [f for f in patch_files(patch) if f.endswith(".py")]
    with worktree(cfg, patch) as wt:
        parts = [f"===== FILE: {f} =====\n{(wt / f).read_text()}\n" for f in files if (wt / f).exists()]
    return "".join(parts)[:400_000]


def write_spec(cfg: Config, llm: LLM, idea: Idea, attempts: list[dict]) -> Spec:
    source = _source_for(cfg, [idea.primary_module], ["src/click/__init__.py"])
    spec = llm.structured(
        stage="spec", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.SPEC.format(idea=idea.model_dump_json(indent=1), source=source),
        output=Spec, effort=cfg.main_effort,
    )
    return review_spec(cfg, llm, spec, source, attempts)


def review_spec(cfg: Config, llm: LLM, spec: Spec, source: str, attempts: list[dict],
                label: str = "critique") -> Spec:
    """The critic model lists ambiguities; the main model revises (at most twice)."""
    for round_ in range(2):
        crit = llm.structured(
            stage="critique", model=cfg.critic_model, system=prompts.SYSTEM_ENGINEER,
            user=prompts.CRITIQUE.format(base_tag=cfg.base_tag, instruction=spec.instruction_markdown,
                                         source=source),
            output=Critique, effort="medium", max_tokens=8000,
        )
        attempts.append({"step": f"{label}-{round_ + 1}", "ok": crit.ok, "is_bug_fix": crit.is_bug_fix, "issues": crit.issues})
        if crit.is_bug_fix:
            raise LLMError("critic classified the task as a bug fix")
        if crit.ok or not crit.issues:
            break
        spec = llm.structured(
            stage="spec-revise", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
            user=prompts.REVISE_SPEC.format(issues="\n".join(f"- {i}" for i in crit.issues),
                                            spec=spec.model_dump_json(indent=1), source=source),
            output=Spec, effort=cfg.main_effort,
        )
    return spec


def implement(cfg: Config, llm: LLM, spec: Spec, idea: Idea, attempts: list[dict]) -> str:
    source = _source_for(cfg, spec.files_to_modify, [idea.primary_module, "src/click/__init__.py"])
    user = prompts.IMPLEMENT.format(instruction=spec.instruction_markdown, source=source)
    last_err = ""
    for i in range(3):
        prompt = user if not last_err else user + f"\n\n=== YOUR PREVIOUS EDITS FAILED TO APPLY ===\n{last_err}\nReturn a corrected full set of edits."
        impl = llm.structured(
            stage="implement", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
            user=prompt, output=Implementation, effort=cfg.main_effort, max_tokens=32000,
        )
        try:
            patch = build_patch(cfg, impl.edits)
            attempts.append({"step": f"implement-{i + 1}", "ok": True, "files": patch_files(patch)})
            return patch
        except EditError as e:
            last_err = str(e)
            attempts.append({"step": f"implement-{i + 1}", "ok": False, "error": last_err[:500]})
    raise EditError(f"could not produce an applicable patch: {last_err}")


def write_tests(cfg: Config, llm: LLM, spec: Spec) -> str:
    behaviours = "\n".join(f"{b.id}: {b.description}" for b in spec.behaviours)
    behaviours += "\nEdge cases:\n" + "\n".join(f"- {e}" for e in spec.edge_cases)
    res = llm.structured(
        stage="testgen", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.TESTGEN.format(instruction=spec.instruction_markdown, behaviours=behaviours),
        output=FeatureTests, effort=cfg.main_effort, max_tokens=24000,
    )
    return res.test_code


def repair(cfg: Config, llm: LLM, spec: Spec, patch: str, tests: str, v: Validation,
           attempts: list[dict]) -> tuple[Spec, str, str]:
    dec = llm.structured(
        stage="repair", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.REPAIR.format(
            instruction=spec.instruction_markdown, patch=patch,
            source=_patched_source(cfg, patch), tests=tests, feedback=v.feedback(),
        ),
        output=RepairDecision, effort=cfg.main_effort, max_tokens=32000,
    )
    amended = bool(dec.instruction_markdown.strip())
    attempts.append({"step": "repair", "fix": dec.fix, "instruction_amended": amended,
                     "diagnosis": dec.diagnosis[:600]})
    if amended:
        # The instruction contradicted the base code or the frozen tests. The
        # change is logged (build_log.json) and re-checked by the fairness pass.
        spec = spec.model_copy(update={"instruction_markdown": dec.instruction_markdown})
    new_patch, new_tests = patch, tests
    if dec.fix in ("patch", "both") and dec.edits:
        new_patch = build_patch(cfg, dec.edits, base_patch=patch)
    if dec.fix in ("tests", "both") and dec.test_code.strip():
        new_tests = dec.test_code
    return spec, new_patch, new_tests


_PATH_RE = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w-]+\.(?:py|md|rst|toml|cfg|txt))(?![\w/])")


def fact_check_paths(cfg: Config, llm: LLM, spec: Spec, patch: str, attempts: list[dict]) -> Spec:
    """Deterministic check: every repository path the instruction names must exist at
    the base commit or be created by the reference patch. Wrong paths (e.g. a
    changelog under the wrong name) are corrected through the amend step."""
    created = set(patch_files(patch))
    bad = []
    for path in sorted(set(_PATH_RE.findall(spec.instruction_markdown))):
        if "/" not in path and not (cfg.repo_dir / path).exists():
            # bare file name: fine if it exists anywhere in the repository
            hits = run(["git", "ls-files", f"*{path}"], cwd=cfg.repo_dir, check=False).stdout.split()
            if hits:
                continue
        if (cfg.repo_dir / path).exists() or path in created or path.startswith(("test_", "tests/")):
            continue
        bad.append(path)
    attempts.append({"step": "fact-check-paths", "ok": not bad, "unknown_paths": bad})
    if not bad:
        return spec
    top = sorted(p.name for p in cfg.repo_dir.iterdir() if not p.name.startswith("."))
    missing = [f"The instruction refers to `{b}`, which does not exist in the repository at the base "
               f"commit and is not created by the change. Correct the reference (top-level entries: "
               f"{', '.join(top)})." for b in bad]
    return llm.structured(
        stage="amend-instruction", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.AMEND_INSTRUCTION.format(missing="\n".join(f"- {m}" for m in missing),
                                              spec=spec.model_dump_json(indent=1)),
        output=Spec, effort=cfg.main_effort,
    )


def map_requirements(cfg: Config, llm: LLM, spec: Spec, tests: str, attempts: list[dict]) -> dict:
    """tests/requirements.json: which requirement each feature test checks.

    The model proposes the mapping; names and ids are checked deterministically
    against the real test functions and the spec's behaviour list."""
    import ast
    names = [n.name for n in ast.parse(tests).body
             if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
    ids = {b.id: b.description for b in spec.behaviours}
    res = llm.structured(
        stage="map-tests", model=cfg.critic_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.MAP_TESTS.format(behaviours="\n".join(f"{k}: {v}" for k, v in ids.items()), tests=tests),
        output=TestMap, effort="medium", max_tokens=8000,
    )
    mapping = {f"test_feature.py::{t.name}": sorted({i for i in t.behaviour_ids if i in ids})
               for t in res.tests if t.name in names}
    unmapped = [n for n in names if not mapping.get(f"test_feature.py::{n}")]
    untested = sorted(set(ids) - {i for v in mapping.values() for i in v})
    attempts.append({"step": "map-tests", "ok": not unmapped, "unmapped_tests": unmapped,
                     "behaviours_without_tests": untested})
    return {"behaviours": [{"id": k, "description": v} for k, v in ids.items()],
            "tests": mapping, "behaviours_without_tests": untested}


def polish_reference(cfg: Config, llm: LLM, spec: Spec, patch: str, tests: str, v: Validation,
                     attempts: list[dict]) -> tuple[str, Validation]:
    """Refactor the reference patch when click's tools find problems it introduces.

    Kept only if the tests still validate, no fail-to-pass test is lost and the
    maintainability score improves. Behaviour is pinned by the validated tests.
    """
    from .evaluate import patch_quality
    q = patch_quality(cfg, patch)
    step = {"step": "polish", "maintainability_before": q.get("maintainability"),
            "lint_new": q.get("lint_new"), "type_errors_new": q.get("type_errors_new"),
            "complex": q.get("complex_functions_introduced")}
    if "error" in q or q.get("maintainability", 1.0) >= 1.0:
        attempts.append({**step, "ok": "error" not in q, "note": q.get("error", "nothing to polish")[:300]})
        return patch, v
    try:
        res = llm.structured(
            stage="polish", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
            user=prompts.POLISH_REFERENCE.format(
                instruction=spec.instruction_markdown, patch=patch,
                source=_patched_source(cfg, patch), report=json.dumps(q, indent=1)),
            output=Implementation, effort=cfg.main_effort, max_tokens=32000,
        )
        new_patch = build_patch(cfg, res.edits, base_patch=patch)
    except (LLMError, EditError) as e:
        attempts.append({**step, "ok": False, "error": str(e)[:300]})
        return patch, v
    nv = validate_candidate(cfg, new_patch, tests)
    lost = sorted(set(v.fail_to_pass) - set(nv.fail_to_pass))
    q2 = patch_quality(cfg, new_patch) if nv.ok and not lost else {}
    better = bool(q2) and q2.get("maintainability", 0) > q["maintainability"]
    attempts.append({**step, "ok": better, "maintainability_after": q2.get("maintainability"),
                     "valid": nv.ok, "lost_tests": lost[:10], "problems": nv.problems})
    log.info("  polish: maintainability %s -> %s, %s", q["maintainability"], q2.get("maintainability"),
             "kept" if better else "rejected")
    return (new_patch, nv) if better else (patch, v)


def strengthen_tests(cfg: Config, llm: LLM, spec: Spec, patch: str, tests: str, v: Validation,
                     attempts: list[dict]) -> tuple[str, Validation]:
    """Coverage-driven test strengthening (one round).

    New tests are kept only if the file still validates (fails at base, passes
    with the reference patch in every run, no existing test broken), no
    fail-to-pass test is lost, and line coverage of the patch goes up. The
    fairness pass that follows checks every assertion against the instruction.
    """
    from .evaluate import patch_coverage
    cov = patch_coverage(cfg, {"patch": patch, "tests": tests})
    step = {"step": "strengthen", "coverage_before": cov["line_coverage"], "uncovered": len(cov["uncovered"])}
    if not cov["uncovered"]:
        attempts.append({**step, "ok": True, "note": "nothing uncovered"})
        return tests, v
    try:
        res = llm.structured(
            stage="strengthen", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
            user=prompts.STRENGTHEN_TESTS.format(instruction=spec.instruction_markdown, tests=tests,
                                                 uncovered="\n".join(cov["uncovered"])),
            output=FeatureTests, effort=cfg.main_effort, max_tokens=32000,
        )
    except LLMError as e:
        attempts.append({**step, "ok": False, "error": str(e)[:300]})
        return tests, v
    nv = validate_candidate(cfg, patch, res.test_code)
    lost = sorted(set(v.fail_to_pass) - set(nv.fail_to_pass))
    after = patch_coverage(cfg, {"patch": patch, "tests": res.test_code})["line_coverage"] if nv.ok else None
    better = nv.ok and not lost and (after or 0) > (cov["line_coverage"] or 0)
    attempts.append({**step, "ok": better, "coverage_after": after, "valid": nv.ok,
                     "f2p_before": len(v.fail_to_pass), "f2p_after": len(nv.fail_to_pass),
                     "lost_tests": lost[:10], "problems": nv.problems})
    log.info("  strengthen: coverage %s -> %s, f2p %d -> %d, %s", cov["line_coverage"], after,
             len(v.fail_to_pass), len(nv.fail_to_pass), "kept" if better else "rejected")
    return (res.test_code, nv) if better else (tests, v)


def fairness_pass(cfg: Config, llm: LLM, spec: Spec, tests: str, attempts: list[dict]) -> tuple[Spec, dict]:
    review = llm.structured(
        stage="fairness", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=prompts.FAIRNESS.format(instruction=spec.instruction_markdown, tests=tests),
        output=FairnessReview, effort="medium", max_tokens=8000,
    )
    info = review.model_dump()
    attempts.append({"step": "fairness", "fair": review.fair, "missing": review.missing_from_instruction})
    if not review.fair and review.missing_from_instruction:
        spec = llm.structured(
            stage="amend-instruction", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
            user=prompts.AMEND_INSTRUCTION.format(
                missing="\n".join(f"- {m}" for m in review.missing_from_instruction),
                spec=spec.model_dump_json(indent=1)),
            output=Spec, effort=cfg.main_effort,
        )
        info["amended"] = True
    return spec, info


def _implement_and_validate(cfg: Config, llm: LLM, r: "BuildResult", idea: Idea, tag: str = "") -> None:
    """Reference patch and blind tests from the instruction, then validate in Docker
    and repair until valid. Raises RuntimeError if it never validates."""
    r.patch = implement(cfg, llm, r.spec, idea, r.attempts)
    r.test_code = write_tests(cfg, llm, r.spec)
    for round_ in range(cfg.max_repair_rounds + 1):
        v = validate_candidate(cfg, r.patch, r.test_code)
        r.attempts.append({"step": f"{tag}validate-{round_ + 1}", "ok": v.ok, "problems": v.problems,
                           "f2p": len(v.fail_to_pass)})
        r.validation = v
        if v.ok:
            return
        if round_ == cfg.max_repair_rounds:
            raise RuntimeError("validation still failing after repairs: " + "; ".join(v.problems))
        try:
            r.spec, r.patch, r.test_code = repair(cfg, llm, r.spec, r.patch, r.test_code, v, r.attempts)
        except EditError as e:
            r.attempts.append({"step": f"{tag}repair", "ok": False, "error": str(e)[:500]})


def _probe(cfg: Config, llm: LLM, r: "BuildResult", idea: Idea, which: str, hints: bool = False) -> dict:
    """k independent blind solves (difficulty.probe_attempts, default 3) from the
    instruction alone, graded by the task's own reward rule and the full click suite.
    which = "weak" (critic model) or "strong". Same calls as the final evaluation."""
    from .evaluate import blind_solve_k
    task = {"instruction": r.spec.instruction_markdown, "tests": r.test_code,
            "f2p": r.validation.fail_to_pass, "p2p": r.validation.pass_to_pass,
            "meta": {"primary_module": idea.primary_module}}
    model, effort = (cfg.critic_model, "high") if which == "weak" else (cfg.main_model, cfg.main_effort)
    res = blind_solve_k(cfg, llm, task, model, effort, which, hints=hints)
    r.attempts.append({"step": f"probe-{which}", **{k: v for k, v in res.items() if k != "patch"}})
    return res


def difficulty_label(weak: float | None, strong: float | None) -> str:
    """Inputs are majority verdicts over k blind attempts per model (1.0 = solved).
    easy: the weak solver solves it; medium: only the strong one does; hard: neither
    does (the reference patch proves it is solvable)."""
    if weak == 1.0:
        return "easy"
    if strong == 1.0:
        return "medium"
    return "hard"


def conclusive(probe: dict | None) -> bool:
    """A probe counts as evidence only if at least one attempt produced an applicable
    patch that was graded. Edits that never applied or a model error say nothing about
    how hard the task is (a tooling failure) and must not make a task look harder."""
    if not probe:
        return False
    if "conclusive" in probe:                       # k-attempt summary
        return probe["conclusive"] > 0
    if probe.get("reward") is None:                 # single attempt (older build logs)
        return False
    return not str(probe.get("error") or "").startswith(("edits never applied", "model error"))


def solved(probe: dict) -> bool:
    """Majority verdict of a k-attempt probe; reward 1.0 for a single attempt."""
    return bool(probe["solved"]) if "solved" in probe else probe.get("reward") == 1.0


def difficulty_from_probes(weak: dict | None, strong: dict | None) -> tuple[str, bool]:
    """(label, inconclusive). easy = the weak model solves it (majority of attempts);
    medium = only the strong model does; hard = the strong model's applied patches
    mostly fail. If the strong probe is inconclusive and the weak one did not solve
    it, the label is medium and marked inconclusive."""
    if conclusive(weak) and solved(weak):
        return "easy", False
    if conclusive(strong):
        return ("medium" if solved(strong) else "hard"), False
    return "medium", True


def harden(cfg: Config, llm: LLM, r: "BuildResult", idea: Idea, allow_easy: bool) -> None:
    """Difficulty calibration. If the weak model solves the task in one blind attempt
    and the run already has its share of easy tasks, extend the feature with explicit
    new requirements and rebuild it through the same spec review, blind tests and
    Docker validation. A hardening round that does not validate is discarded (the
    previous valid task is kept). Sets r.difficulty from the probes."""
    hc = cfg.raw.get("difficulty") or {}
    rounds = int(hc.get("harden_rounds", 2))
    weak = _probe(cfg, llm, r, idea, "weak")
    for i in range(rounds):
        if not (conclusive(weak) and solved(weak)) or allow_easy:
            break
        saved = (r.spec, r.patch, r.test_code, r.validation)
        source = _source_for(cfg, r.spec.files_to_modify, [idea.primary_module, "src/click/__init__.py"])
        try:
            spec = llm.structured(
                stage="harden", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
                user=prompts.HARDEN_SPEC.format(n_new=int(hc.get("new_requirements", 3)),
                                                spec=r.spec.model_dump_json(indent=1),
                                                weak_patch=weak.get("patch") or "(not available)",
                                                source=source),
                output=Spec, effort=cfg.main_effort,
            )
            r.spec = review_spec(cfg, llm, spec, source, r.attempts, label=f"harden{i + 1}-critique")
            _implement_and_validate(cfg, llm, r, idea, tag=f"harden{i + 1}-")
            r.attempts.append({"step": f"harden-{i + 1}", "ok": True, "f2p": len(r.validation.fail_to_pass)})
        except (LLMError, EditError, RuntimeError) as e:
            r.spec, r.patch, r.test_code, r.validation = saved
            r.attempts.append({"step": f"harden-{i + 1}", "ok": False, "error": str(e)[:500],
                               "kept": "previous valid version"})
            break
        weak = _probe(cfg, llm, r, idea, "weak")
    strong = _probe(cfg, llm, r, idea, "strong") if not (conclusive(weak) and solved(weak)) else None
    r.difficulty, inconclusive = difficulty_from_probes(weak, strong)
    r.attempts.append({"step": "difficulty", "label": r.difficulty, "inconclusive": inconclusive,
                       "weak_solve_rate": weak.get("solve_rate"),
                       "strong_solve_rate": (strong or {}).get("solve_rate")})


LEVELS = ("easy", "medium", "hard")


def harden_to(cfg: Config, llm: LLM, r: "BuildResult", idea: Idea, goal: str) -> None:
    """Difficulty targeting (used by `taskfactory extend`). Probe the task; while it is
    easier than `goal` (weak model solves it, or for goal "hard" the strong model solves
    it too), extend the feature with explicit new requirements, using the passing blind
    patch to show what was too easy, and rebuild it through spec review, blind tests and
    Docker validation. At most difficulty.harden_rounds_target rounds; a round that does
    not validate is discarded (the previous valid task is kept). Probes use the same
    edit feedback as the final evaluation (hints=True). Sets r.difficulty."""
    hc = cfg.raw.get("difficulty") or {}
    rounds = int(hc.get("harden_rounds_target", 3))
    target = LEVELS.index(goal)

    def measure():
        weak = _probe(cfg, llm, r, idea, "weak", hints=True)
        strong = None
        if not (conclusive(weak) and solved(weak)):
            strong = _probe(cfg, llm, r, idea, "strong", hints=True)
        return weak, strong

    weak, strong = measure()
    for i in range(rounds):
        label, _ = difficulty_from_probes(weak, strong)
        if LEVELS.index(label) >= target:
            break
        if label == "easy":
            who, passing = "a smaller, faster model", weak.get("patch")
        elif (strong or {}).get("patch") and solved(strong):
            who, passing = "a strong model", strong.get("patch")
        else:
            break                                   # inconclusive: nothing to learn from
        saved = (r.spec, r.patch, r.test_code, r.validation)
        source = _source_for(cfg, r.spec.files_to_modify, [idea.primary_module, "src/click/__init__.py"])
        try:
            spec = llm.structured(
                stage="harden-target", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
                user=prompts.HARDEN_TO_TARGET.format(target=goal, who=who,
                                                     n_new=int(hc.get("new_requirements", 3)),
                                                     spec=r.spec.model_dump_json(indent=1),
                                                     patch=passing or "(not available)", source=source),
                output=Spec, effort=cfg.main_effort,
            )
            r.spec = review_spec(cfg, llm, spec, source, r.attempts, label=f"harden{i + 1}-critique")
            _implement_and_validate(cfg, llm, r, idea, tag=f"harden{i + 1}-")
            r.attempts.append({"step": f"harden-{i + 1}", "ok": True, "goal": goal, "from": label,
                               "f2p": len(r.validation.fail_to_pass)})
        except (LLMError, EditError, RuntimeError) as e:
            r.spec, r.patch, r.test_code, r.validation = saved
            r.attempts.append({"step": f"harden-{i + 1}", "ok": False, "goal": goal, "error": str(e)[:500],
                               "kept": "previous valid version"})
            break
        weak, strong = measure()
    r.difficulty, inconclusive = difficulty_from_probes(weak, strong)
    r.attempts.append({"step": "difficulty", "label": r.difficulty, "goal": goal, "inconclusive": inconclusive,
                       "weak_solve_rate": weak.get("solve_rate"),
                       "strong_solve_rate": (strong or {}).get("solve_rate")})


def build_task(cfg: Config, llm: LLM, idea: Idea, workdir: Path, allow_easy: bool = True,
               goal: str | None = None) -> BuildResult:
    t0 = time.time()
    r = BuildResult(idea=idea)
    try:
        r.spec = write_spec(cfg, llm, idea, r.attempts)
        _implement_and_validate(cfg, llm, r, idea)
        if goal:
            harden_to(cfg, llm, r, idea, goal)
        else:
            harden(cfg, llm, r, idea, allow_easy)
        r.patch, r.validation = polish_reference(cfg, llm, r.spec, r.patch, r.test_code,
                                                 r.validation, r.attempts)
        r.test_code, r.validation = strengthen_tests(cfg, llm, r.spec, r.patch, r.test_code,
                                                     r.validation, r.attempts)
        r.spec = fact_check_paths(cfg, llm, r.spec, r.patch, r.attempts)
        r.spec, r.fairness = fairness_pass(cfg, llm, r.spec, r.test_code, r.attempts)
        r.requirements = map_requirements(cfg, llm, r.spec, r.test_code, r.attempts)
        r.ok = True
    except (LLMError, EditError, RuntimeError) as e:
        r.error = str(e)[:2000]
        log.warning("idea %s failed: %s", idea.id, r.error[:300])
    finally:
        r.seconds = time.time() - t0
        workdir.mkdir(parents=True, exist_ok=True)
        write_json(workdir / "build_log.json", r.log_dict())
        if r.spec:
            (workdir / "spec.json").write_text(r.spec.model_dump_json(indent=1))
        if r.patch:
            (workdir / "solution.patch").write_text(r.patch)
        if r.test_code:
            (workdir / "test_feature.py").write_text(r.test_code)
        if r.requirements:
            write_json(workdir / "requirements.json", r.requirements)
        if r.validation:
            write_json(workdir / "validation.json", {k: v for k, v in r.validation.to_dict().items()
                                                     if not k.startswith(("feature_output", "regression_output"))})
    return r
