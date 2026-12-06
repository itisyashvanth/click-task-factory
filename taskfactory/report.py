"""Collect all evidence into validation/summary.json and validation/REPORT.md.

Quality score (heuristic, 0-100; NOT ground truth - see docs/TECHNICAL_REPORT.md):
  15  harbor        nop == 0.0 and oracle == 1.0 in every run
  10  grader audit  share of adversarial verifier cases graded as expected
  15  mutation      mutation kill rate of the feature tests
  10  coverage      share of the reference patch's added executable lines the tests run
  15  solvable      reward of a blind strong-model solve from instruction.md alone
   5  discriminates strong blind-solve reward minus weak blind-solve reward (>= 0)
  10  distinct      1 - max share of this task's tests passed by any OTHER task's patch
   5  test count    min(1, fail_to_pass tests / 8)
  10  clarity       fairness review found no unjustified assertion (amended counts half)
   5  reference     maintainability of the reference solution (click's ruff/mypy + radon)
Novelty and bug-fix exclusion are gates (a task cannot ship without them), so they
are reported but not scored.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from .config import Config
from .package import strip_canary
from .pipeline import find_build, task_dirs
from .util import read_json, write_json


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return text.splitlines()[0] if text else ""


def build_report(cfg: Config, run_dir: Path | None = None) -> dict:
    vdir = cfg.path("validation_dir")
    matrix = read_json(vdir / "cross_task_matrix.json", {}) or {}
    base = read_json(vdir / "base_suite.json", {}) or {}
    rows = []
    for t in task_dirs(cfg):
        meta = tomllib.loads((t / "task.toml").read_text())["metadata"]
        harbor = read_json(vdir / t.name / "harbor.json", {}) or {}
        mut = read_json(vdir / t.name / "mutation.json", {}) or {}
        bdir = find_build(run_dir, t.name)
        build = read_json(bdir / "build_log.json", {}) if bdir else {}
        f2p = json.loads((t / "tests/fail_to_pass.json").read_text())
        p2p = json.loads((t / "tests/pass_to_pass.json").read_text())
        patch = (t / "solution/solution.patch").read_text()
        added = sum(1 for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++"))
        removed = sum(1 for l in patch.splitlines() if l.startswith("-") and not l.startswith("---"))

        runs = harbor.get("runs", [])
        harbor_ok = bool(runs) and all(r.get("ok") for r in runs)
        kill = mut.get("kill_rate")
        others = [matrix.get("cells", {}).get(i, {}).get(t.name, 0.0)
                  for i in matrix.get("tasks", []) if i != t.name]
        overlap = max(others) if others else None
        fair = (build or {}).get("fairness") or {}
        clarity = 1.0 if fair.get("fair") else (0.5 if fair.get("amended") else (None if not fair else 0.0))
        ev = read_json(vdir / t.name / "evaluation.json", {}) or {}
        cov = (ev.get("patch_coverage") or {}).get("line_coverage")
        bs = ev.get("blind_solve") or {}
        strong = (bs.get("strong") or {}).get("reward")
        weak = (bs.get("weak") or {}).get("reward")
        disc = max(0.0, strong - weak) if strong is not None and weak is not None else None
        measured = (ev.get("difficulty") or {}).get("label")

        audit = read_json(vdir / t.name / "audit.json", {}) or {}
        audit_share = audit["passed"] / audit["total"] if audit.get("total") else None
        ref_q = ev.get("reference_quality") or {}
        ref_maint = ref_q.get("maintainability")
        cost = read_json(bdir / "cost.json", {}) if bdir else {}

        score = (
            15 * (1.0 if harbor_ok else 0.0)
            + 10 * (audit_share or 0.0)
            + 15 * (kill or 0.0)
            + 10 * (cov or 0.0)
            + 15 * (strong or 0.0)
            + 5 * (min(1.0, disc * 2) if disc is not None else 0.0)
            + 10 * (1 - overlap if overlap is not None else 0.0)
            + 5 * min(1.0, len(f2p) / 8)
            + 10 * (clarity if clarity is not None else 0.0)
            + 5 * (ref_maint if ref_maint is not None else 0.0)
        )
        rows.append({
            "task": t.name,
            "title": _first_line(strip_canary((t / "instruction.md").read_text())),
            "kind": meta.get("task_kind"),
            "primary_module": meta.get("primary_module"),
            "files_changed": [l[6:] for l in patch.splitlines() if l.startswith("+++ b/")],
            "lines_added": added, "lines_removed": removed,
            "fail_to_pass": len(f2p), "pass_to_pass": len(p2p),
            "harbor": [(r["agent"], r["reward"]) for r in runs],
            "harbor_ok": harbor_ok,
            "lint_ok": harbor.get("lint_exit_code") == 0,
            "mutation": {k: mut.get(k) for k in ("valid", "killed", "kill_rate", "feature_kill_rate")},
            "max_overlap_from_other_tasks": overlap,
            "fairness": fair.get("fair"),
            "patch_coverage": cov,
            "blind_solve_strong": strong, "blind_solve_weak": weak,
            "difficulty_measured": (f"{measured} (majority of {(bs.get('weak') or {}).get('attempts')} attempts"
                                    f"{', inconclusive' if (ev.get('difficulty') or {}).get('inconclusive') else ''})"
                                    if measured else _difficulty(strong, weak)),
            "difficulty_label": measured,
            "instruction_words": (ev.get("instruction") or {}).get("words"),
            "failures_traceable": _traceable(ev.get("traceability")),
            "grader_audit": f"{audit['passed']}/{audit['total']}" if audit.get("total") else None,
            "grader_deterministic": audit.get("deterministic"),
            "reference_maintainability": ref_maint,
            "reference_max_cc": ref_q.get("max_cc_touched"),
            "blind_distance_strong": (bs.get("strong") or {}).get("implementation_distance"),
            "blind_maintainability_strong": ((bs.get("strong") or {}).get("quality") or {}).get("maintainability"),
            "blind_maintainability_weak": ((bs.get("weak") or {}).get("quality") or {}).get("maintainability"),
            "generation_cost_usd": (cost or {}).get("cost_usd"),
            "generation_model_seconds": (cost or {}).get("model_seconds"),
            "generation_calls": (cost or {}).get("calls"),
            "build_attempts": len((build or {}).get("attempts", [])),
            "build_seconds": (build or {}).get("seconds"),
            "quality_score": round(score, 1),
        })

    summary = {
        "repo": cfg.repo_name, "base_tag": cfg.base_tag, "base_commit": cfg.base_commit,
        "base_suite": base.get("base_suite"),
        "tasks": rows,
        "all_harbor_ok": bool(rows) and all(r["harbor_ok"] for r in rows),
        "cross_task_distinct": matrix.get("distinct"),
        "run_dir": str(run_dir) if run_dir else None,
        "llm_usage": read_json(run_dir / "llm_usage.json") if run_dir else None,
        "selection": read_json(run_dir / "selection.json") if run_dir else None,
        "leaderboard": read_json(vdir / "leaderboard.json"),
        "grader_audit": read_json(vdir / "grader_audit.json"),
    }
    write_json(vdir / "summary.json", summary)
    (vdir / "REPORT.md").write_text(render_markdown(summary, matrix, cfg))
    (cfg.root / "docs" / "TASKS.md").write_text(render_tasks(cfg, summary))
    fill_docs(cfg, summary, run_dir)
    return summary


# ------------------------------------------- results in README / technical report

def _block(path: Path, name: str, placeholder: str, body: str) -> None:
    """Replace the placeholder, or the previously generated block, with body. The
    numbers in the docs are always the ones in validation/summary.json."""
    if not path.exists():
        return
    text = path.read_text()
    start, end = f"<!-- {name}:start (generated by taskfactory report) -->", f"<!-- {name}:end -->"
    new = f"{start}\n{body}\n{end}"
    if start in text and end in text:
        text = text[:text.index(start)] + new + text[text.index(end) + len(end):]
    elif placeholder in text:
        text = text.replace(placeholder, new)
    else:
        return
    path.write_text(text)


def results_summary(s: dict) -> dict:
    rows = s["tasks"]
    levels = {lv: sum(1 for r in rows if r.get("difficulty_label") == lv) for lv in ("easy", "medium", "hard")}
    kills = [r["mutation"].get("kill_rate") for r in rows if r["mutation"].get("kill_rate") is not None]
    covs = [r["patch_coverage"] for r in rows if r.get("patch_coverage") is not None]
    audit = [r["grader_audit"] for r in rows if r.get("grader_audit")]
    audit_ok = sum(1 for a in audit if a.split("/")[0] == a.split("/")[1])
    traced = [r for r in rows if r.get("failures_traceable", "").startswith(("yes", "n/a"))]
    checked = [r for r in rows if r.get("failures_traceable") not in (None, "not run")]
    untraced = [r["task"] for r in rows if r.get("failures_traceable", "").startswith("**NO")]
    cost = sum(r.get("generation_cost_usd") or 0 for r in rows)
    return {"n": len(rows), "levels": levels, "kill_min": min(kills) if kills else None,
            "kill_max": max(kills) if kills else None, "cov_min": min(covs) if covs else None,
            "audit_ok": audit_ok, "audit_n": len(audit), "traced": len(traced), "untraced": untraced,
            "trace_checked": len(checked),
            "cost": cost}


def fill_docs(cfg: Config, s: dict, run_dir: Path | None) -> None:
    r = results_summary(s)
    lv = r["levels"]
    pct = lambda v: "n/a" if v is None else f"{round(v * 100)}%"
    line = (f"{r['n']} validated tasks ({lv['easy']} easy, {lv['medium']} medium, {lv['hard']} hard, measured) · "
            f"Harbor nop 0.0 / oracle 1.0 on {'every task' if s.get('all_harbor_ok') else 'NOT every task'} · "
            f"cross-task matrix {'distinct' if s.get('cross_task_distinct') else 'NOT distinct'} · "
            f"grader audit passed on {r['audit_ok']}/{r['audit_n']} tasks · mutation kill rate "
            f"{pct(r['kill_min'])}–{pct(r['kill_max'])} · details in "
            f"[`validation/REPORT.md`](validation/REPORT.md)")
    _block(cfg.root / "README.md", "results", "JUDGE_RESULTS", line)

    bs = s.get("base_suite") or {}
    suite = ", ".join(f"{v} {k}" for k, v in bs.items()) if isinstance(bs, dict) else str(bs)
    L = [f"click's own test suite at the pinned commit, in the task image: {suite}.", "",
         f"* **{r['n']} tasks**, difficulty measured on the finished packages (3 blind attempts per "
         f"model, majority verdict): **{lv['easy']} easy, {lv['medium']} medium, {lv['hard']} hard**.",
         f"* Harbor (the guide's exact commands): nop 0.0 and oracle 1.0 on "
         f"{'every task' if s.get('all_harbor_ok') else 'NOT every task'}.",
         f"* Cross-task matrix: {'each reference passes only its own tests' if s.get('cross_task_distinct') else 'NOT distinct'}.",
         f"* Grader audit: all checks passed on {r['audit_ok']} of {r['audit_n']} tasks.",
         f"* Mutation kill rate (grader view): {pct(r['kill_min'])} to {pct(r['kill_max'])}; "
         f"lowest patch coverage {pct(r['cov_min'])}.",
         (f"* Failure traceability: {r['traced']} of {r['trace_checked']} checked tasks pass"
          + (f"; quarantined: {', '.join(r['untraced'])}" if r["untraced"] else "") + "."
          if r["trace_checked"] else "* Failure traceability: not run yet."),
         f"* Model cost of generating the tasks (API-equivalent): ${r['cost']:.2f}.", "",
         "| Task | Difficulty | Blind strong / weak | Mutants killed | Patch coverage | Failures traced |",
         "|---|---|---|---|---|---|"]
    for t in s["tasks"]:
        m = t["mutation"]
        L.append(f"| `{t['task']}` | {t.get('difficulty_label') or 'not measured'} | "
                 f"{_fmt(t['blind_solve_strong'])} / {_fmt(t['blind_solve_weak'])} | "
                 f"{m.get('killed')}/{m.get('valid')} | {_fmt(t['patch_coverage'], pct=True)} | "
                 f"{t.get('failures_traceable')} |")
    _block(cfg.root / "docs" / "TECHNICAL_REPORT.md", "results", "RESULTS_PLACEHOLDER", "\n".join(L))

    from .pipeline import run_chain
    F = ["Ideas that did not become tasks in the final runs (recorded automatically in "
         "`work/runs/<run>/selection.json`), and later pipeline fixes (#10 onward in "
         "`validation/manual_fixes.md`):", ""]
    dropped = []
    for rd in (run_chain(run_dir) if run_dir else []):
        for d in read_json(rd / "selection.json") or []:
            dec = str(d.get("decision", ""))
            if dec.startswith(("build failed", "package check failed", "rejected")):
                dropped.append(f"| {rd.name} | `{d.get('id')}` | {dec[:160].replace('|', '/')} |")
    F += (["| Run | Idea | Decision |", "|---|---|---|", *dropped] if dropped else ["None."])
    _block(cfg.root / "docs" / "TECHNICAL_REPORT.md", "failures", "FAILURES_PLACEHOLDER", "\n".join(F))


def _difficulty(strong, weak) -> str | None:
    """Difficulty from blind solves (pass@1, no feedback)."""
    if strong is None:
        return None
    if strong < 1.0:
        return "hard (strong model did not fully solve it)"
    if weak is not None and weak < 1.0:
        return "medium (strong solves, weak does not)"
    return "easy (both models solve it)"


def _section(md: str, heading: str, max_lines: int = 30) -> str:
    out, on = [], False
    for line in md.splitlines():
        if line.startswith("#"):
            if on:
                break
            on = heading.lower() in line.lower()
            continue
        if on:
            out.append(line)
    text = "\n".join(out).strip().splitlines()
    return "\n".join(text[:max_lines]) + ("\n…" if len(text) > max_lines else "")


def render_tasks(cfg: Config, s: dict) -> str:
    """Human-readable comparison of the generated tasks (docs/TASKS.md)."""
    L = [f"# Generated tasks: {s['repo']} @ {s['base_tag']}", "",
         f"All tasks start from the same unmodified commit `{s['base_commit']}`.",
         "This file is generated by `python -m taskfactory report` from the task packages.", "",
         "## At a glance", "",
         "| # | Task | Behaviour category | Main module | Files changed | Feature tests | Harbor nop / oracle |",
         "|---|---|---|---|---|---|---|"]
    for n, r in enumerate(s["tasks"], 1):
        h = " / ".join(str(rw) for _, rw in r["harbor"][:2]) or "not run"
        L.append(f"| {n} | **{r['title']}** (`{r['task']}`) | {r['kind']} | `{r['primary_module']}` "
                 f"| {', '.join(f'`{f}`' for f in r['files_changed'])} | {r['fail_to_pass']} | {h} |")
    L += ["", "Different categories and modules are a selection rule; the cross-task matrix in "
          "`validation/REPORT.md` *measures* the difference: each reference solution is run "
          "against every other task's tests.", ""]
    for n, r in enumerate(s["tasks"], 1):
        instr = strip_canary((cfg.tasks_dir / r["task"] / "instruction.md").read_text())
        req = _section(instr, "requirement") or "\n".join(instr.splitlines()[:25])
        L += [f"## {n}. {r['title']}", "",
              f"*Category:* {r['kind']} · *module:* `{r['primary_module']}` · "
              f"*patch:* +{r['lines_added']}/-{r['lines_removed']} lines · "
              f"*mutants killed:* {r['mutation'].get('killed')}/{r['mutation'].get('valid')} · "
              f"*patch coverage:* {_fmt(r['patch_coverage'], pct=True)} · "
              f"*blind solve (strong / weak):* {_fmt(r['blind_solve_strong'])} / {_fmt(r['blind_solve_weak'])}", "",
              "Requirements (from `instruction.md`):", "", req, ""]
    return "\n".join(L) + "\n"


def _fmt(v, pct: bool = False) -> str:
    if v is None:
        return "not run"
    return f"{v:.0%}" if pct else f"{v:.2f}"


def _traceable(t: dict | None) -> str:
    if not t:
        return "not run"
    if not t.get("failing_attempts_checked"):
        return "n/a (no failed attempts)"
    if t.get("traceable"):
        return f"yes ({len(t.get('failed_tests') or {})} failed tests, all stated)"
    return f"**NO**: {', '.join(x.split('::')[-1] for x in t.get('untraced') or [])}"


def _num(v) -> str:
    """Counts, tokens, seconds and dollars: no trailing .00 on whole numbers."""
    if v is None:
        return "-"
    if float(v).is_integer():
        return f"{int(v):,}"
    return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.3g}"


def render_markdown(s: dict, matrix: dict, cfg: Config | None = None) -> str:
    L = [f"# Validation report: {s['repo']} @ {s['base_tag']}", "",
         f"Base commit: `{s['base_commit']}`  ", f"Base suite in Docker: {s.get('base_suite')}", "",
         "## Tasks", "",
         "| Task | Kind | Module | +/- lines | F2P | P2P | Harbor (agent: reward) | Lint | Mutants killed | Max overlap | Score |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in s["tasks"]:
        h = ", ".join(f"{a}: {rw}" for a, rw in r["harbor"]) or "not run"
        m = r["mutation"]
        mk = f"{m['killed']}/{m['valid']}" if m.get("valid") else "not run"
        if m.get("valid") and m.get("feature_kill_rate") is not None:
            mk += f" (feature tests alone {round(m['feature_kill_rate'] * 100)}%)"
        L.append(f"| `{r['task']}` | {r['kind']} | {r['primary_module']} | +{r['lines_added']}/-{r['lines_removed']} "
                 f"| {r['fail_to_pass']} | {r['pass_to_pass']} | {h} | {'ok' if r['lint_ok'] else 'FAIL'} | {mk} "
                 f"| {r['max_overlap_from_other_tasks']} | {r['quality_score']} |")
    L += ["", "## Evaluation metrics", "",
          "Blind solve = an implementation written from `instruction.md` and the repository source only "
          "(no reference patch, no tests, no test feedback), graded with the task's own reward rule. "
          "Coverage = share of the reference patch's added executable lines that the feature tests execute. "
          "Failures traced = every feature test a graded blind attempt failed maps to a numbered requirement "
          "of the instruction (`taskfactory/fairness_check.py`); a task that fails this is quarantined from "
          "the release, so difficulty never comes from unstated requirements.", "",
          "| Task | Blind solve: strong | Blind solve: weak | Measured difficulty | Failures traced | Patch coverage | Instruction words |",
          "|---|---|---|---|---|---|---|"]
    for r in s["tasks"]:
        L.append(f"| `{r['task']}` | {_fmt(r['blind_solve_strong'])} | {_fmt(r['blind_solve_weak'])} "
                 f"| {r['difficulty_measured'] or 'not run'} | {r['failures_traceable']} "
                 f"| {_fmt(r['patch_coverage'], pct=True)} | {r['instruction_words'] or ''} |")
    from .review_kit import review_status
    hr = review_status(cfg) if cfg else {}
    L += ["", "## Human review", ""]
    if not hr:
        L += ["Not done yet. The checklist for a human reviewer is `docs/REVIEW_KIT.md` "
              "(`python -m taskfactory review-kit`); verdicts go in `validation/human_review.json`."]
    else:
        L += ["| Task | Reviewer | Date | All checks passed | Notes |", "|---|---|---|---|---|"]
        for r in s["tasks"]:
            v = hr.get(r["task"])
            L.append(f"| `{r['task']}` | " + (f"{v['reviewer']} | {v['date']} | {'yes' if v['passed'] else '**no**'} "
                                               f"| {v['notes'][:120]} |" if v else "not reviewed | | | |"))
    L += ["", "## Grader audit and maintainability", "",
          "Grader audit = adversarial agent diffs run through each task's real `test.sh` (nop, oracle x3, "
          "sabotaged click test, planted conftest/pytest.py, in-process and obfuscated pytest attacks, "
          "correct-but-messy code). Maintainability = click's own ruff + mypy --strict config plus radon "
          "complexity, for changes a solution introduces (1.0 = no new issues; reported, never part of the reward). "
          "Implementation distance = how different the blind solution's code is from the reference (0 same, 1 unrelated).", "",
          "| Task | Grader audit | Deterministic | Reference maintainability | Blind strong: distance / maintainability | Blind weak maintainability |",
          "|---|---|---|---|---|---|"]
    for r in s["tasks"]:
        L.append(f"| `{r['task']}` | {r['grader_audit'] or 'not run'} | {r['grader_deterministic']} "
                 f"| {_fmt(r['reference_maintainability'])} (max cc {r['reference_max_cc']}) "
                 f"| {_fmt(r['blind_distance_strong'])} / {_fmt(r['blind_maintainability_strong'])} "
                 f"| {_fmt(r['blind_maintainability_weak'])} |")
    L += ["", "## Cost", "",
          "Grading uses no model: pytest only, so grading costs $0 in model fees. Generation cost per task "
          "(all model calls that built it, at their recorded cost; replaying from cache is free):", "",
          "| Task | Model calls | Model time (s) | Generation cost (USD) |", "|---|---|---|---|"]
    for r in s["tasks"]:
        L.append(f"| `{r['task']}` | {r['generation_calls'] or ''} | {r['generation_model_seconds'] or ''} "
                 f"| {r['generation_cost_usd'] if r['generation_cost_usd'] is not None else ''} |")
    board = s.get("leaderboard") or {}
    ranked = [r for r in board.get("rows", []) if not r.get("baseline")]
    if ranked:
        L += ["", "## Agent evaluation", "",
              f"{len(ranked)} agent(s) run through Harbor on every task; full leaderboard with confidence "
              "intervals, trajectory metrics, failure modes and budgets: [LEADERBOARD.md](LEADERBOARD.md).", "",
              "| Rank | Tier | Agent | Mean reward [95% CI] | TSR | pass@k | pass^k | Cost / success (USD) |",
              "|---|---|---|---|---|---|---|---|"]
        for r in ranked:
            ci = r.get("mean_reward_ci95")
            L.append(f"| {r['rank']} | {r['tier']} | `{r['agent']}` | {_fmt(r['mean_reward'])} "
                     f"{f'[{ci[0]:.2f}, {ci[1]:.2f}]' if ci else ''} | {_fmt(r['task_success_rate'])} "
                     f"| {_fmt(r['pass_at_k'])} | {_fmt(r['pass_hat_k'])} | {_num(r.get('cost_usd_per_success'))} |")
    L += ["", f"All Harbor checks as expected: **{s['all_harbor_ok']}**  ",
          f"Tasks behaviourally distinct (cross-task matrix): **{s['cross_task_distinct']}**", ""]
    if matrix.get("tasks"):
        names = matrix["tasks"]
        L += ["## Cross-task matrix", "",
              "Row = reference patch applied, column = feature tests run. Value = share of that task's fail-to-pass tests passing.", "",
              "| patch \\ tests | " + " | ".join(f"`{n}`" for n in names) + " |",
              "|---" * (len(names) + 1) + "|"]
        for i in names:
            L.append(f"| `{i}` | " + " | ".join(str(matrix["cells"][i][j]) for j in names) + " |")
    if s.get("selection"):
        L += ["", "## Idea selection log", "", "| Idea | Kind | Decision | Build |", "|---|---|---|---|"]
        for d in s["selection"]:
            L.append(f"| {d['id']} | {d['kind']} | {d.get('decision')} | {d.get('build', '')} |")
    if s.get("llm_usage"):
        u = s["llm_usage"]
        L += ["", "## Model usage", "",
              f"Calls: {u['calls_total']} ({u['calls_live']} live, {u['calls_cached']} from cache). "
              f"Tokens: {u['input_tokens']} in / {u['output_tokens']} out.", ""]
    return "\n".join(L) + "\n"
