"""Leaderboard: rank every evaluated agent, with uncertainty, and explain the ranking.

Input:  validation/agents/<agent>.json (written by taskfactory/agents.py)
Output: validation/leaderboard.json and validation/LEADERBOARD.md

Per agent:
  outcome      mean reward with a 95% bootstrap confidence interval over tasks, Task
               Success Rate (reward 1.0) with its interval, pass@k, pass^k, spread
  quality      requirements met, maintainability of solved attempts (click's own
               ruff/mypy config plus radon), integrity violations
  process      tool-call accuracy, error recovery, loops, risky side effects (only for
               agents that write an ATIF trajectory)
  efficiency   cost, tokens and seconds spent per solved task; budget compliance
  failures     plan / tool / environment / integrity counts

Ranking: mean reward, then TSR, then cost per success. Agents are then grouped in
tiers: an agent starts a new tier only when its confidence interval lies entirely
below the interval of the current tier's leader. Agents in one tier cannot be told
apart with this many tasks: add tasks rather than reading the order inside a tier.

Calibration: the nop baseline must score 0 and the oracle baseline 1 on every task,
otherwise the scale (or a task) is broken and the leaderboard says so.

Fairness and bias:
  comparability  only agents that ran under identical conditions (same task files,
                 Harbor version, attempts and budgets; fingerprinted by agents.py) are
                 ranked together; others are listed separately, never ranked
  difficulty     each task's level (easy / medium / hard, measured by weak and strong
                 blind solves when the task was built) and every agent's mean reward
                 per level, so a weak agent is measured on the easy end of the ladder
                 and strong agents are separated on the hard end
  discrimination per task, the spread of agents' scores; a task every agent scores
                 the same on carries no ranking information and is flagged
  generator bias the tasks were written by one model family; agents of that family
                 are marked, and the score gap to other families is reported
"""

from __future__ import annotations

import math
import random
import tomllib
from collections import Counter
from pathlib import Path

from .config import Config
from .trajectory import aggregate
from .util import read_json, write_json

BOOTSTRAP_SAMPLES = 2000
MIN_TASKS_FOR_RANKING = 20
LEVELS = ("easy", "medium", "hard")
FAMILIES = ("claude", "gpt", "openai", "gemini", "llama", "mistral", "qwen", "deepseek", "grok", "kimi", "glm")


def model_family(*names: str | None) -> str | None:
    """Model family from a model or agent name ("anthropic/claude-opus-5-5" -> claude,
    "claude-code" -> claude). openai/gpt map to gpt; None if unknown."""
    text = " ".join(n.lower() for n in names if n)
    for fam in FAMILIES:
        if fam in text:
            return "gpt" if fam == "openai" else fam
    if "codex" in text:
        return "gpt"
    return None


def bootstrap_ci(per_task: list[float], samples: int = BOOTSTRAP_SAMPLES, seed: int = 0) -> tuple[float, float] | None:
    """95% percentile bootstrap interval of the mean, resampling tasks. Seeded: the
    same inputs always give the same interval."""
    xs = [x for x in per_task if x is not None]
    if not xs:
        return None
    if len(xs) == 1:
        return (xs[0], xs[0])
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(samples))
    return (round(means[int(0.025 * samples)], 3), round(means[int(0.975 * samples) - 1], 3))


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def agent_row(res: dict, budgets: dict | None = None, levels: dict | None = None) -> dict:
    agent = res["agent"]
    trials_by_task: dict[str, list[dict]] = res.get("trials") or {}
    rewards = {t: [x.get("reward") for x in ts] for t, ts in trials_by_task.items()}
    s = aggregate(rewards, trials_by_task, budgets)
    trials = [x for ts in trials_by_task.values() for x in ts]

    # per-task mean reward and per-task success share: the units the bootstrap resamples
    task_mean = {t: _mean([r if r is not None else 0.0 for r in rs]) for t, rs in rewards.items()}
    task_tsr = {t: _mean([1.0 if r == 1.0 else 0.0 for r in rs]) for t, rs in rewards.items()}

    vm = [x.get("verifier_metrics") or {} for x in trials]
    met = sum(m.get("requirements_met") or 0 for m in vm)
    total = sum(m.get("requirements_total") or 0 for m in vm)
    solved = [x for x in trials if x.get("reward") == 1.0]
    traj = [x for x in trials if x.get("has_trajectory", True) and x.get("steps")]
    fm = s.get("failure_modes") or {}
    return {
        "agent": agent["name"],
        "harbor_agent": agent.get("harbor_agent"),
        "model": agent.get("model"),
        "baseline": agent.get("baseline"),
        "tasks": s.get("tasks", 0),
        "attempts": s.get("attempts", 0),
        "mean_reward": s.get("mean_reward"),
        "mean_reward_ci95": bootstrap_ci(list(task_mean.values())),
        "task_success_rate": s.get("task_success_rate"),
        "task_success_rate_ci95": bootstrap_ci(list(task_tsr.values())),
        "pass_at_k": s.get("pass_at_k"),
        "pass_hat_k": s.get("pass_hat_k"),
        "reward_spread": s.get("reward_spread"),
        "requirements_met": round(met / total, 3) if total else None,
        "maintainability_when_solved": _mean([(x.get("verifier_metrics") or {}).get("maintainability") for x in solved]),
        "integrity_violations": fm.get("integrity", 0),
        "with_trajectory": len(traj),
        "tool_call_accuracy": _mean([x.get("tool_call_accuracy") for x in traj]),
        "error_recovery_rate": _mean([x.get("error_recovery_rate") for x in traj]),
        "loop_trials": sum(1 for x in traj if (x.get("longest_identical_call_streak") or 0) >= 3),
        "risky_side_effect_trials": sum(1 for x in traj if x.get("destructive_commands")
                                        or x.get("network_or_install_commands") or x.get("edits_outside_repo")),
        "cost_usd_per_success": (s.get("efficiency") or {}).get("cost_usd_spent_per_success"),
        "tokens_per_success": (s.get("efficiency") or {}).get("tokens_spent_per_success"),
        "seconds_per_success": (s.get("efficiency") or {}).get("mean_seconds_per_success"),
        "within_budget_rate": (s.get("budget") or {}).get("within_budget_rate"),
        "failure_modes": fm,
        "per_task_mean_reward": task_mean,
        "per_difficulty_mean_reward": {lv: _mean([m for t, m in task_mean.items() if (levels or {}).get(t) == lv])
                                       for lv in LEVELS},
        "family": model_family(agent.get("model"), agent.get("harbor_agent")),
        "conditions": res.get("conditions"),
    }


def _sort_key(r: dict):
    cost = r.get("cost_usd_per_success")
    return (-(r.get("mean_reward") or 0.0), -(r.get("task_success_rate") or 0.0),
            cost if cost is not None else float("inf"), r["agent"])


def rank(rows: list[dict]) -> list[dict]:
    """Sort agents and assign rank and tier; baselines are kept but not ranked."""
    agents = sorted((r for r in rows if not r.get("baseline") and r.get("comparable", True)), key=_sort_key)
    tier, leader_low = 0, None
    for i, r in enumerate(agents, 1):
        ci = r.get("mean_reward_ci95") or (r.get("mean_reward"), r.get("mean_reward"))
        if leader_low is None or (ci[1] is not None and ci[1] < leader_low):
            tier += 1
            lead = r.get("mean_reward_ci95") or (r.get("mean_reward"), r.get("mean_reward"))
            leader_low = lead[0] if lead[0] is not None else 0.0
        r["rank"], r["tier"] = i, tier
    baselines = sorted((r for r in rows if r.get("baseline")), key=lambda r: r["baseline"])
    others = sorted((r for r in rows if not r.get("baseline") and not r.get("comparable", True)), key=_sort_key)
    for r in others:
        r["rank"], r["tier"] = None, None
    return agents + baselines + others


def task_levels(cfg: Config) -> dict[str, str]:
    """Each task's level: the final evaluation's majority verdict on the shipped task
    (validation/<task>/evaluation.json) when it exists, else the build-time label."""
    out = {}
    for t in sorted(cfg.tasks_dir.iterdir()) if cfg.tasks_dir.exists() else []:
        ev = read_json(cfg.path("validation_dir") / t.name / "evaluation.json") or {}
        final = (ev.get("difficulty") or {}).get("label")
        if final:
            out[t.name] = final
        elif (t / "task.toml").exists():
            out[t.name] = tomllib.loads((t / "task.toml").read_text()).get("metadata", {}).get("difficulty")
    return out


def _check_comparable(rows: list[dict], current: dict | None) -> dict | None:
    """Mark each row comparable or not. Reference: the current task files and Harbor
    version, and the most common attempts/budgets among agents on those tasks."""
    if not current:
        return None
    same_tasks = [r for r in rows if (r.get("conditions") or {}).get("tasks_sha") == current["tasks_sha"]
                  and (r.get("conditions") or {}).get("harbor") == current["harbor"]]
    settings = Counter((r["conditions"]["attempts"], r["conditions"]["budgets"])
                       for r in same_tasks if not r.get("baseline"))
    ref_attempts, ref_budgets = settings.most_common(1)[0][0] if settings else (None, None)
    for r in rows:
        c = r.get("conditions")
        if c is None:
            r["comparable"], r["not_comparable_reason"] = False, "ran before conditions were recorded"
        elif c.get("tasks_sha") != current["tasks_sha"]:
            r["comparable"], r["not_comparable_reason"] = False, "ran on different task files"
        elif c.get("harbor") != current["harbor"]:
            r["comparable"], r["not_comparable_reason"] = False, f"different Harbor version ({c.get('harbor')})"
        elif not r.get("baseline") and (c.get("attempts"), c.get("budgets")) != (ref_attempts, ref_budgets):
            r["comparable"], r["not_comparable_reason"] = False, f"different attempts or budgets ({c.get('attempts')})"
        else:
            r["comparable"] = True
    return {**current, "attempts": ref_attempts, "budgets": ref_budgets}


def _sd(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return round(math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs)), 3)


def build_leaderboard(cfg: Config, skipped: dict | None = None, current: dict | None = None) -> dict:
    vdir = cfg.path("validation_dir")
    budgets = (cfg.raw.get("agents") or {}).get("budgets")
    levels = task_levels(cfg)
    if current is None and cfg.tasks_dir.exists():
        from importlib.metadata import version
        from .agents import tasks_fingerprint
        current = {"tasks_sha": tasks_fingerprint(cfg.tasks_dir), "harbor": version("harbor")}
    results = [read_json(p) for p in sorted((vdir / "agents").glob("*.json"))] if (vdir / "agents").exists() else []
    rows = [agent_row(r, budgets, levels) for r in results if r and r.get("trials")]
    reference = _check_comparable(rows, current)
    rows = rank(rows)
    no_trials = {r["agent"]["name"]: r.get("error", "no trials") for r in results if r and not r.get("trials")}

    tasks = sorted({t for r in rows for t in r["per_task_mean_reward"]})
    floor = next((r for r in rows if r.get("baseline") == "floor" and r.get("comparable", True)), None)
    ceiling = next((r for r in rows if r.get("baseline") == "ceiling" and r.get("comparable", True)), None)
    calibration = None
    if floor or ceiling:
        calibration = {
            "nop_scores_zero": all(v == 0.0 for v in floor["per_task_mean_reward"].values()) if floor else None,
            "oracle_scores_one": all(v == 1.0 for v in ceiling["per_task_mean_reward"].values()) if ceiling else None,
        }
    ranked = [r for r in rows if not r.get("baseline") and r.get("comparable", True)]
    task_difficulty = {}
    for t in tasks:
        scores = [r["per_task_mean_reward"].get(t) for r in ranked]
        spread = _sd(scores)
        task_difficulty[t] = {"level": levels.get(t),
                              "agents_solving": sum(1 for x in scores if (x or 0) == 1.0),
                              "mean_reward": _mean(scores), "spread": spread,
                              "discriminates": None if spread is None else spread > 0}

    gen_family = model_family(cfg.main_model, cfg.critic_model)
    same = [r["mean_reward"] for r in ranked if r["family"] and r["family"] == gen_family]
    other = [r["mean_reward"] for r in ranked if r["family"] and r["family"] != gen_family]
    for r in rows:
        r["same_family_as_generator"] = bool(gen_family and r["family"] == gen_family)
    generator_bias = {"generator_models": [cfg.main_model, cfg.critic_model], "generator_family": gen_family,
                      "same_family_agents": len(same), "other_family_agents": len(other),
                      "mean_reward_gap": round(_mean(same) - _mean(other), 3) if same and other else None}
    board = {"rows": rows, "tasks": tasks, "levels": levels, "calibration": calibration,
             "task_difficulty": task_difficulty, "conditions": reference, "generator_bias": generator_bias,
             "skipped": {**(skipped or {}), **no_trials}, "budgets": budgets,
             "enough_tasks_to_rank": len(tasks) >= MIN_TASKS_FOR_RANKING}
    write_json(vdir / "leaderboard.json", board)
    (vdir / "LEADERBOARD.md").write_text(render_leaderboard(board))
    return board


def _f(v, pct: bool = False) -> str:
    if v is None:
        return "-"
    if pct:
        return f"{v:.0%}"
    if isinstance(v, float):
        return f"{v:,.2f}"
    return f"{int(v):,}"


def _ci(ci) -> str:
    return f"[{ci[0]:.2f}, {ci[1]:.2f}]" if ci else "-"


def render_leaderboard(board: dict) -> str:
    rows, tasks = board["rows"], board["tasks"]
    L = ["# Agent leaderboard", ""]
    if not rows:
        L += ["No agent has been evaluated yet. Add agents to `config/agents.toml`, put their credentials in "
              "`.env`, and run `python -m taskfactory agents`.", ""]
    else:
        cal = board.get("calibration") or {}
        L += [f"{len([r for r in rows if not r.get('baseline')])} agent(s) on {len(tasks)} task(s). "
              "Mean reward is the guide's reward averaged over attempts; the 95% interval comes from "
              "resampling tasks (bootstrap). Agents in the same **tier** cannot be told apart with this many tasks.", ""]
        if cal:
            L += [f"Scale calibration: nop baseline scores 0 on every task: **{cal.get('nop_scores_zero')}**; "
                  f"oracle baseline scores 1 on every task: **{cal.get('oracle_scores_one')}**.", ""]
        cond = board.get("conditions") or {}
        if cond:
            L += ["**Fairness contract.** Every ranked agent ran on the same task files (fingerprint "
                  f"`{cond.get('tasks_sha')}`), Harbor {cond.get('harbor')}, {cond.get('attempts')} attempt(s) per "
                  "task and the same budgets; each saw only `instruction.md`; scoring is deterministic tests in "
                  "Docker with no model judging any agent.", ""]
        if not board.get("enough_tasks_to_rank"):
            L += [f"> Only {len(tasks)} tasks: intervals are wide, so treat the order inside a tier as a tie. "
                  f"Use at least {MIN_TASKS_FOR_RANKING} tasks to separate agents.", ""]
        L += ["## Ranking", "",
              "| Rank | Tier | Agent | Model | Mean reward [95% CI] | TSR [95% CI] | pass@k | pass^k "
              "| Requirements met | Maintainability (solved) | Integrity violations | Cost / success (USD) "
              "| Within budget |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            if r.get("comparable") is False:
                continue
            rank = r.get("rank") or f"({r['baseline']})"
            L.append(f"| {rank} | {r.get('tier') or '-'} | `{r['agent']}` | {r.get('model') or r.get('harbor_agent')} "
                     f"| {_f(r['mean_reward'])} {_ci(r['mean_reward_ci95'])} "
                     f"| {_f(r['task_success_rate'])} {_ci(r['task_success_rate_ci95'])} "
                     f"| {_f(r['pass_at_k'])} | {_f(r['pass_hat_k'])} | {_f(r['requirements_met'], True)} "
                     f"| {_f(r['maintainability_when_solved'])} | {r['integrity_violations']} "
                     f"| {_f(r['cost_usd_per_success'])} | {_f(r['within_budget_rate'], True)} |")
        levels = board.get("levels") or {}
        counts = {lv: sum(1 for t in tasks if levels.get(t) == lv) for lv in LEVELS}
        L += ["", "## By difficulty", "",
              "Task levels were measured when the tasks were built: easy = a weak model solves it in one blind "
              "attempt, medium = only a strong model does, hard = neither does (the reference solution proves it "
              "is solvable). Weak agents are measured on the easy end, strong agents are separated on the hard end.",
              "",
              "| Agent | " + " | ".join(f"{lv} ({counts[lv]} task{'s' if counts[lv] != 1 else ''})" for lv in LEVELS)
              + " |", "|---|" + "---|" * len(LEVELS)]
        for r in rows:
            pdm = r.get("per_difficulty_mean_reward") or {}
            L.append(f"| `{r['agent']}` | " + " | ".join(_f(pdm.get(lv)) for lv in LEVELS) + " |")
        L += ["", "## How they work (from trajectories)", "",
              "Only for agents that write an ATIF trajectory. Tool-call accuracy = share of tool calls that did not "
              "fail; recovery = share of errors followed by a successful retry or a passing test run; loops and "
              "risky side effects = number of trials with them.", "",
              "| Agent | Trials with trajectory | Tool-call accuracy | Error recovery | Loop trials "
              "| Risky side-effect trials | Tokens / success | Seconds / success |",
              "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            if r.get("baseline"):
                continue
            L.append(f"| `{r['agent']}` | {r['with_trajectory']} | {_f(r['tool_call_accuracy'])} "
                     f"| {_f(r['error_recovery_rate'])} | {r['loop_trials']} | {r['risky_side_effect_trials']} "
                     f"| {_f(r['tokens_per_success'])} | {_f(r['seconds_per_success'])} |")
        L += ["", "## Why attempts failed", "",
              "plan = ran normally but the solution was wrong or incomplete; tool = unrecovered tool errors or a "
              "loop; environment = harness, container or agent process failure; integrity = tampered with tests "
              "or grading.", "",
              "| Agent | Failed attempts | Plan | Tool | Environment | Integrity |", "|---|---|---|---|---|---|"]
        for r in rows:
            fm = r["failure_modes"] or {}
            L.append(f"| `{r['agent']}` | {fm.get('failed_trials', 0)} | {fm.get('plan', 0)} | {fm.get('tool', 0)} "
                     f"| {fm.get('environment', 0)} | {fm.get('integrity', 0)} |")
        L += ["", "## Per task (mean reward)", "",
              "| Agent | " + " | ".join(f"`{t}`" for t in tasks) + " |", "|---|" + "---|" * len(tasks)]
        for r in rows:
            L.append(f"| `{r['agent']}` | " + " | ".join(_f(r["per_task_mean_reward"].get(t)) for t in tasks) + " |")
        diff = board.get("task_difficulty") or {}
        L.append("| **level** | " + " | ".join(str(diff.get(t, {}).get("level") or "-") for t in tasks) + " |")
        L.append("| **agents solving it** | " + " | ".join(str(diff.get(t, {}).get("agents_solving", "-"))
                                                       for t in tasks) + " |")
        L.append("| **spread across agents** | " + " | ".join(_f(diff.get(t, {}).get("spread")) for t in tasks) + " |")
        flat = [t for t in tasks if diff.get(t, {}).get("discriminates") is False]
        if flat:
            L += ["", "Tasks every ranked agent scored the same on (no ranking information): "
                  + ", ".join(f"`{t}`" for t in flat) + "."]
        gb = board.get("generator_bias") or {}
        if gb:
            same = [r["agent"] for r in rows if r.get("same_family_as_generator") and not r.get("baseline")]
            L += ["", "## Generator bias check", "",
                  f"The tasks were generated by {', '.join(f'`{m}`' for m in gb.get('generator_models') or [])} "
                  f"({gb.get('generator_family') or 'unknown'} family). Scoring never uses a model, but an agent from "
                  "the same family may find the task wording more familiar. Same-family agents: "
                  + (", ".join(f"`{a}`" for a in same) or "none") + ". "
                  + (f"Mean-reward gap, same family minus other families: {gb['mean_reward_gap']:+.2f}."
                     if gb.get("mean_reward_gap") is not None else
                     "Evaluate agents from at least one other family to measure the gap.")]
    nc = [r for r in rows if not r.get("baseline") and r.get("comparable") is False]
    if nc:
        L += ["", "## Not comparable (not ranked)", "",
              "These results were produced under different conditions; re-run them to rank them.", "",
              "| Agent | Mean reward | Reason |", "|---|---|---|"]
        L += [f"| `{r['agent']}` | {_f(r['mean_reward'])} | {r.get('not_comparable_reason')} |" for r in nc]
    if board.get("skipped"):
        L += ["", "## Not evaluated", "", "| Agent | Reason |", "|---|---|"]
        L += [f"| `{k}` | {str(v)[:200].replace(chr(124), ' or ')} |" for k, v in board["skipped"].items()]
    return "\n".join(L) + "\n"
