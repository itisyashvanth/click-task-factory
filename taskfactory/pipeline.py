"""End-to-end orchestration of the factory."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import docker_env, harbor_run, package
from .analyze import analyze
from .build import build_task
from .config import Config
from .ideate import generate_ideas, select_ideas
from .llm import LLM, USAGE, usage_cost, usage_summary
from .mutate import cross_task_matrix, mutation_test
from .repo import ensure_clone
from .util import log, read_json, run, write_json
from .validate import base_regression


def run_dir(cfg: Config, run_id: str | None = None) -> Path:
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    d = cfg.path("work_dir") / "runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def prepare(cfg: Config) -> dict:
    """Clone + pin the repo, build the environment image, run the base suite."""
    t0 = time.time()
    if not docker_env.docker_available():
        raise RuntimeError("Docker is not running. Start Docker and retry.")
    ensure_clone(cfg)
    docker_env.build_image(cfg)
    base = base_regression(cfg)
    counts: dict[str, int] = {}
    for v in base.regression.values():
        counts[v] = counts.get(v, 0) + 1
    info = {
        "repo": cfg.repo_name, "base_tag": cfg.base_tag, "base_commit": cfg.base_commit,
        "image": cfg.image_tag, "base_suite": counts, "seconds": round(time.time() - t0, 1),
    }
    write_json(cfg.path("validation_dir") / "base_suite.json", info)
    log.info("base suite at %s: %s", cfg.base_commit[:12], counts)
    return info


def generate(cfg: Config, llm: LLM, rdir: Path) -> list[dict]:
    """Ideate, select, and build until num_tasks tasks are packaged."""
    analysis = analyze(cfg, rdir / "analysis.json")
    ideas = generate_ideas(cfg, llm, analysis)
    write_json(rdir / "ideas.json", [i.model_dump() for i in ideas])
    ordered, decisions = select_ideas(cfg, ideas, cfg.num_tasks)
    write_json(rdir / "selection.json", decisions)

    out_root = cfg.tasks_dir
    if out_root.exists():
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True)

    built: list[dict] = []
    used_kinds: set[str] = set()
    for idea in ordered:
        if len(built) >= cfg.num_tasks:
            break
        log.info("=== building %s (%s)", idea.id, idea.kind)
        first_call = len(USAGE)
        max_easy = int((cfg.raw.get("difficulty") or {}).get("max_easy_tasks", 1))
        res = build_task(cfg, llm, idea, rdir / "builds" / idea.id,
                         allow_easy=sum(1 for b in built if b.get("difficulty") == "easy") < max_easy)
        write_json(rdir / "builds" / idea.id / "cost.json", usage_cost(USAGE[first_call:]))
        _mark(decisions, idea.id, "built" if res.ok else f"build failed: {res.error[:200]}")
        if not res.ok:
            continue
        bundle = package.TaskBundle(
            name=idea.id, title=res.spec.title, kind=idea.kind,
            instruction=res.spec.instruction_markdown, patch=res.patch,
            feature_test=res.test_code, fail_to_pass=res.validation.fail_to_pass,
            pass_to_pass=res.validation.pass_to_pass,
            difficulty=res.difficulty or "medium",
            extra_meta={"primary_module": idea.primary_module},
            requirements=res.requirements,
        )
        tdir = package.write_task(cfg, bundle)
        problems = package.check_package(cfg, tdir)
        if problems:
            log.warning("package check failed for %s: %s", idea.id, problems)
            shutil.rmtree(tdir)
            _mark(decisions, idea.id, f"package check failed: {problems}")
            continue
        used_kinds.add(idea.kind)
        built.append({"name": idea.id, "dir": str(tdir), "kind": idea.kind, "difficulty": res.difficulty,
                      "f2p": len(bundle.fail_to_pass), "p2p": len(bundle.pass_to_pass)})
    write_json(rdir / "selection.json", decisions)
    write_json(rdir / "built.json", built)
    write_json(rdir / "llm_usage.json", usage_summary())
    if len(built) < cfg.num_tasks:
        log.warning("only %d of %d tasks were produced", len(built), cfg.num_tasks)
    return built


def run_chain(rdir: Path) -> list[Path]:
    """The run plus the earlier runs it extends (work/runs/<run>/base_runs.json), oldest first."""
    chain: list[Path] = []
    for name in read_json(rdir / "base_runs.json") or []:
        for r in run_chain(rdir.parent / name):
            if r not in chain:
                chain.append(r)
    return [*chain, rdir]


def find_build(rdir: Path | None, name: str) -> Path | None:
    """Build directory of task `name` in this run or any run it extends."""
    if rdir is None:
        return None
    for r in reversed(run_chain(rdir)):
        if (r / "builds" / name / "build_log.json").exists() and \
                name in {b["name"] for b in read_json(r / "built.json") or []}:
            return r / "builds" / name
    return None


def _levels_of(cfg: Config, rdir: Path) -> dict[str, str]:
    """Difficulty of every task in the chain: the final evaluation's label when it is
    conclusive (validation/<task>/evaluation.json, measured on the finished task),
    else the build-time probes."""
    out = {}
    for r in run_chain(rdir):
        for b in read_json(r / "built.json") or []:
            out[b["name"]] = _final_label(cfg, b["name"],
                                          read_json(r / "builds" / b["name"] / "build_log.json") or {})
    return out


def choose_goal(counts: dict[str, int], targets: dict[str, int]) -> str:
    """The hardest level still below its target (hard first: it is the scarcest)."""
    for level in ("hard", "medium", "easy"):
        if counts.get(level, 0) < int(targets.get(level, 0)):
            return level
    return "hard"


def extend(cfg: Config, llm: LLM, rdir: Path, base_runs: list[str], add: int) -> list[dict]:
    """Grow an existing task set toward the difficulty targets in [difficulty.targets].

    Keeps every task of the base runs unchanged; proposes demanding ideas (IDEATE_HARD)
    away from the areas already covered; builds each with a difficulty goal (the
    scarcest level) and target-driven hardening (build.harden_to). The new builds are
    recorded in this run; `package` then renders the whole chain. Labels are measured,
    never assumed: a task built for "hard" that the strong model solves is "medium"."""
    from .ideate import generate_hard_ideas, jaccard
    rdir.mkdir(parents=True, exist_ok=True)
    write_json(rdir / "base_runs.json", base_runs)
    levels = _levels_of(cfg, rdir)                     # existing tasks of the base runs
    existing_ideas = []
    for r in run_chain(rdir)[:-1]:
        for b in read_json(r / "built.json") or []:
            existing_ideas.append((read_json(r / "builds" / b["name"] / "build_log.json") or {}).get("idea") or {})
    targets = (cfg.raw.get("difficulty") or {}).get("targets") or {"easy": 3, "medium": 4, "hard": 5}
    counts = {lvl: sum(1 for v in levels.values() if v == lvl) for lvl in ("easy", "medium", "hard")}
    log.info("extend: existing ladder %s, targets %s, adding %d", counts, targets, add)

    analysis = analyze(cfg, rdir / "analysis.json")
    avoid = "\n".join(f"- {i.get('title')} ({i.get('primary_module')}): {i.get('summary', '')[:200]}"
                      for i in existing_ideas) or "- (none)"
    ideas = generate_hard_ideas(cfg, llm, analysis, avoid)
    write_json(rdir / "ideas.json", [i.model_dump() for i in ideas])
    fresh = []
    for i in ideas:
        clash = max((jaccard(i.summary, e.get("summary", "")) for e in existing_ideas), default=0.0)
        if i.id in levels or clash > 0.45:
            log.info("extend: skipping %s (overlaps an existing task, jaccard %.2f)", i.id, clash)
            continue
        fresh.append(i)
    ordered, decisions = select_ideas(cfg, fresh, add)
    write_json(rdir / "selection.json", decisions)

    built: list[dict] = []
    for idea in ordered:
        if len(built) >= add:
            break
        goal = choose_goal(counts, targets)
        log.info("=== building %s (%s), goal %s", idea.id, idea.kind, goal)
        first_call = len(USAGE)
        res = build_task(cfg, llm, idea, rdir / "builds" / idea.id, goal=goal)
        write_json(rdir / "builds" / idea.id / "cost.json", usage_cost(USAGE[first_call:]))
        _mark(decisions, idea.id, "built" if res.ok else f"build failed: {res.error[:200]}")
        if not res.ok:
            continue
        counts[res.difficulty] = counts.get(res.difficulty, 0) + 1
        built.append({"name": idea.id, "kind": idea.kind, "difficulty": res.difficulty, "goal": goal,
                      "f2p": len(res.validation.fail_to_pass), "p2p": len(res.validation.pass_to_pass)})
        write_json(rdir / "built.json", built)            # progress survives an interruption
        log.info("extend: %s -> %s (goal %s); ladder now %s", idea.id, res.difficulty, goal, counts)
    write_json(rdir / "selection.json", decisions)
    write_json(rdir / "built.json", built)
    write_json(rdir / "llm_usage.json", usage_summary())
    if len(built) < add:
        log.warning("extend: only %d of %d new tasks were produced", len(built), add)
    return built


def package_from_builds(cfg: Config, rdir: Path) -> list[dict]:
    """Re-render every task package from a run's saved build outputs.

    Deterministic and model-free: instruction, reference patch, tests, the
    fail/pass lists (from Docker runs) and the requirement map all come from
    work/runs/<run>/builds/<task>/. Used when the verifier templates change.
    """
    from .schemas import Idea, Spec
    names = [b["name"] for r in run_chain(rdir) for b in (read_json(r / "built.json") or [])]
    if not names:
        raise RuntimeError(f"no built tasks recorded in {rdir / 'built.json'}")
    if len(set(names)) != len(names):
        raise RuntimeError(f"duplicate task names across runs: {names}")
    out_root = cfg.tasks_dir
    if out_root.exists():
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True)
    done = []
    for name in names:
        b = find_build(rdir, name)
        idea = Idea.model_validate(read_json(b / "build_log.json")["idea"])
        spec = Spec.model_validate_json((b / "spec.json").read_text())
        v = read_json(b / "validation.json")
        blog = read_json(b / "build_log.json") or {}
        bundle = package.TaskBundle(
            name=idea.id, title=spec.title, kind=idea.kind,
            instruction=spec.instruction_markdown, patch=(b / "solution.patch").read_text(),
            feature_test=(b / "test_feature.py").read_text(),
            fail_to_pass=v["fail_to_pass"], pass_to_pass=v["pass_to_pass"],
            difficulty=_final_label(cfg, name, blog),
            extra_meta={"primary_module": idea.primary_module},
            requirements=read_json(b / "requirements.json"),
        )
        tdir = package.write_task(cfg, bundle)
        problems = package.check_package(cfg, tdir)
        if problems:
            raise RuntimeError(f"package check failed for {name}: {problems}")
        done.append({"name": name, "dir": str(tdir)})
        log.info("packaged %s", name)
    return done


def _final_label(cfg: Config, name: str, blog: dict) -> str:
    """The final evaluation's conclusive label, else the build-time probes' label."""
    ev = (read_json(cfg.path("validation_dir") / name / "evaluation.json") or {}).get("difficulty") or {}
    if ev.get("label") and not ev.get("inconclusive"):
        return ev["label"]
    return _label_from_log(blog)


def _label_from_log(blog: dict) -> str:
    """Difficulty from the last recorded weak/strong probes, with the current rule
    (build.difficulty_from_probes), so a rule fix re-labels saved builds without
    model calls."""
    from .build import difficulty_from_probes
    probes = {}
    for a in blog.get("attempts", []):
        if a.get("step") in ("probe-weak", "probe-strong"):
            probes[a["step"]] = a
    if "probe-weak" not in probes:
        return blog.get("difficulty") or "medium"
    return difficulty_from_probes(probes.get("probe-weak"), probes.get("probe-strong"))[0]


def _mark(decisions: list[dict], idea_id: str, status: str) -> None:
    for d in decisions:
        if d["id"] == idea_id:
            d["build"] = status


def task_dirs(cfg: Config) -> list[Path]:
    root = cfg.tasks_dir
    return sorted(p for p in root.iterdir() if (p / "task.toml").exists()) if root.exists() else []


def harbor_all(cfg: Config, repeats: int = 1) -> dict:
    vdir = cfg.path("validation_dir")
    results: dict[str, dict] = {}
    for t in task_dirs(cfg):
        lint = run([harbor_run.harbor_bin(), "lint", str(t)], check=False)
        entry = {
            "lint_exit_code": lint.returncode,
            "lint_output": (lint.stdout + lint.stderr).strip()[-2000:],
            "package_problems": package.check_package(cfg, t),
            "runs": [],
        }
        for k in range(repeats):
            for agent in ("nop", "oracle"):
                r = harbor_run.run_harbor(t, agent, vdir / "harbor_jobs" / t.name)
                entry["runs"].append(r.to_dict())
        entry["ok"] = (all(r["ok"] for r in entry["runs"]) and lint.returncode == 0
                       and not entry["package_problems"])
        results[t.name] = entry
        write_json(vdir / t.name / "harbor.json", entry)
    summary = {
        "tasks": len(results),
        "all_ok": bool(results) and all(e["ok"] for e in results.values()),
        "per_task": {n: [(r["agent"], r["reward"]) for r in e["runs"]] for n, e in results.items()},
    }
    write_json(vdir / "harbor_summary.json", summary)
    return summary


def _load_task(t: Path) -> dict:
    return {
        "patch": (t / "solution/solution.patch").read_text(),
        "tests": (t / "tests/test_feature.py").read_text(),
        "f2p": json.loads((t / "tests/fail_to_pass.json").read_text()),
        "p2p": json.loads((t / "tests/pass_to_pass.json").read_text()),
    }


def mutation_all(cfg: Config) -> dict:
    vdir = cfg.path("validation_dir")
    out = {}
    for t in task_dirs(cfg):
        d = _load_task(t)
        res = mutation_test(cfg, d["patch"], d["tests"], d["f2p"], p2p=d["p2p"])
        write_json(vdir / t.name / "mutation.json", res)
        out[t.name] = {k: res[k] for k in ("valid", "killed", "kill_rate", "feature_kill_rate")}
    write_json(vdir / "mutation_summary.json", out)
    return out


def matrix_all(cfg: Config) -> dict:
    tasks = {t.name: _load_task(t) for t in task_dirs(cfg)}
    res = cross_task_matrix(cfg, tasks)
    write_json(cfg.path("validation_dir") / "cross_task_matrix.json", res)
    return res
