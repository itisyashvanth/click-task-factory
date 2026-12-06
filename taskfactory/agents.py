"""Run many coding agents on every task through Harbor and compare them.

    python -m taskfactory agents [--agents config/agents.toml] [--only name1,name2] [--attempts k]

The roster (config/agents.toml) lists any number of agents: Harbor built-ins
(claude-code, codex, aider, gemini-cli, ...), your own agent classes as import
paths ("my_package.module:MyAgent"), or ACP agents ("acp:<agent>"). For each agent:

    harbor run -p <tasks dir> -a <agent> [-m <model>] [--ak k=v ...] -k <attempts>
               -n <concurrency> -o validation/agent_jobs/<agent> -y

Every trial is then analysed from its result, its verifier output and (when the
agent writes one) its ATIF trajectory (taskfactory/trajectory.py), and the
leaderboard (taskfactory/leaderboard.py) ranks the agents with confidence intervals.

Fairness contract: every agent gets the same tasks, the same instruction (Harbor
gives each agent only instruction.md), the same number of attempts, the same
budgets and the same verifier; nothing is tuned per agent. The conditions are
fingerprinted (task files, Harbor version, attempts, budgets) and stored with each
result; the leaderboard ranks only agents that ran under identical conditions.
Scoring is deterministic (tests in Docker), with no model judging any agent.

Credentials come from the environment or .env, never from the command line or the
roster. An agent whose credentials are missing is skipped, not scored as a failure.

Results: validation/agent_jobs/<agent>/       raw Harbor jobs (trajectories included)
         validation/agents/<agent>.json        per-agent trials and summary
         validation/leaderboard.json, validation/LEADERBOARD.md
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import tomllib
from pathlib import Path

from .config import Config
from .harbor_run import harbor_bin
from .trajectory import aggregate, analyze_job
from .util import log, run, write_json

BASELINES = [
    {"name": "baseline-nop", "harbor_agent": "nop", "baseline": "floor"},
    {"name": "baseline-oracle", "harbor_agent": "oracle", "baseline": "ceiling"},
]
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def load_roster(path: Path) -> dict:
    """Read and check config/agents.toml. Returns {"defaults": {...}, "agents": [...]}."""
    raw = tomllib.loads(Path(path).read_text())
    defaults = {"attempts": 3, "concurrency": 4, "include_baselines": True, "timeout_hours": 6,
                **(raw.get("defaults") or {})}
    agents, seen = [], {b["name"] for b in BASELINES}
    for a in raw.get("agent", []):
        name, harbor_agent = a.get("name"), a.get("harbor_agent")
        if not name or not harbor_agent:
            raise ValueError(f"agents.toml: every [[agent]] needs name and harbor_agent: {a}")
        if not _NAME.match(name):
            raise ValueError(f"agents.toml: name {name!r} may only contain letters, digits, - and _")
        if name in seen:
            raise ValueError(f"agents.toml: duplicate or reserved agent name {name!r}")
        if "attempts" in a:
            raise ValueError(f"agents.toml: agent {name!r} sets its own attempts; every agent must get the same "
                             "number (set [defaults].attempts) or the comparison is unfair")
        seen.add(name)
        agents.append({"name": name, "harbor_agent": harbor_agent, "model": a.get("model"),
                       "kwargs": [str(k) for k in a.get("kwargs") or []],
                       "requires_env": [str(r) for r in a.get("requires_env") or []],
                       "attempts": int(defaults["attempts"])})
    return {"defaults": defaults, "agents": agents}


def tasks_fingerprint(tasks_dir: Path) -> str:
    """sha256 over every file of every task package: any change to an instruction,
    test, reference or environment changes it."""
    h = hashlib.sha256()
    for f in sorted(p for p in Path(tasks_dir).rglob("*") if p.is_file()):
        h.update(str(f.relative_to(tasks_dir)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def conditions(cfg: Config, attempts: int, budgets: dict | None) -> dict:
    from importlib.metadata import version
    return {"tasks_sha": tasks_fingerprint(cfg.tasks_dir), "harbor": version("harbor"),
            "attempts": attempts, "budgets": json.dumps(budgets or {}, sort_keys=True)}


def missing_credentials(agent: dict) -> list[str]:
    """Required variables that are not set ("A|B" is satisfied by either). Never returns values."""
    missing = []
    for req in agent.get("requires_env") or []:
        options = [o.strip() for o in req.split("|") if o.strip()]
        if not any((os.environ.get(o) or "").strip() for o in options):
            missing.append(req)
    return missing


def harbor_command(agent: dict, tasks_dir: Path, out: Path, attempts: int, concurrency: int,
                   job_name: str) -> list[str]:
    cmd = [harbor_bin(), "run", "-p", str(tasks_dir), "-a", agent["harbor_agent"]]
    if agent.get("model"):
        cmd += ["-m", agent["model"]]
    for kv in agent.get("kwargs") or []:
        cmd += ["--ak", kv]
    return cmd + ["-k", str(attempts), "-n", str(concurrency), "-o", str(out),
                  "--job-name", job_name, "-y", "-q"]


def _agent_env(cfg: Config, agent: dict) -> dict:
    env = dict(os.environ)
    # custom agents ("pkg.module:Class") are importable from the project root
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(cfg.root), env.get("PYTHONPATH", "")) if p)
    if agent["harbor_agent"] == "claude-code" and (env.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip():
        env["CLAUDE_FORCE_OAUTH"] = "1"     # use the Claude-plan token rather than an API key
    return env


def run_agent(cfg: Config, agent: dict, attempts: int, concurrency: int, timeout_s: int) -> dict:
    out = cfg.path("validation_dir") / "agent_jobs" / agent["name"]
    out.mkdir(parents=True, exist_ok=True)
    job_name = time.strftime("%Y%m%d-%H%M%S")
    cmd = harbor_command(agent, cfg.tasks_dir, out, attempts, concurrency, job_name)
    log.info("agent %s (%s%s): %d attempt(s) per task, %d concurrent", agent["name"], agent["harbor_agent"],
             f", {agent['model']}" if agent.get("model") else "", attempts, concurrency)
    t0 = time.time()
    try:
        proc = run(cmd, check=False, timeout=timeout_s, env=_agent_env(cfg, agent))
        stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        stdout, stderr, code = str(e.stdout or ""), f"timed out after {timeout_s}s", None
    (out / f"harbor_stdout_{job_name}.txt").write_text(stdout[-20000:] + "\n--- stderr ---\n" + stderr[-20000:])
    trials = analyze_job(out / job_name)          # this job only, not earlier runs of the agent
    by_task: dict[str, list[dict]] = {}
    for t in trials:
        by_task.setdefault(t["task"], []).append(t)
    res = {"agent": agent, "command": " ".join(cmd), "job_dir": str(out / job_name), "exit_code": code,
           "seconds": round(time.time() - t0, 1), "trials": by_task}
    if not trials:
        res["error"] = (stderr or stdout)[-800:]
        log.warning("  %s produced no trials (exit %s); see %s", agent["name"], code, out)
    return res


def run_agents(cfg: Config, roster_path: Path | None = None, only: list[str] | None = None,
               attempts: int | None = None) -> dict:
    from .leaderboard import build_leaderboard
    roster = load_roster(roster_path or cfg.root / "config" / "agents.toml")
    d = roster["defaults"]
    agents = list(roster["agents"])
    if d.get("include_baselines"):
        agents = [{**b, "model": None, "kwargs": [], "requires_env": [], "attempts": 1} for b in BASELINES] + agents
    if only:
        unknown = set(only) - {a["name"] for a in agents}
        if unknown:
            raise ValueError(f"--only: unknown agent(s) {sorted(unknown)}")
        agents = [a for a in agents if a["name"] in only]
    budgets = (cfg.raw.get("agents") or {}).get("budgets")
    adir = cfg.path("validation_dir") / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    skipped = {}
    for a in agents:
        miss = missing_credentials(a)
        if miss:
            skipped[a["name"]] = f"missing credentials: {', '.join(miss)}"
            log.warning("agents: skipping %s (%s)", a["name"], skipped[a["name"]])
            continue
        k = 1 if a.get("baseline") else (attempts or a["attempts"])
        res = run_agent(cfg, a, k, int(d["concurrency"]), int(float(d["timeout_hours"]) * 3600))
        res["conditions"] = conditions(cfg, None if a.get("baseline") else k, budgets)
        rewards = {task: [t["reward"] for t in ts] for task, ts in res["trials"].items()}
        res["summary"] = aggregate(rewards, res["trials"], budgets)
        write_json(adir / f"{a['name']}.json", res)
        log.info("  %s: TSR %s, mean reward %s, pass@%d %s, pass^%d %s", a["name"],
                 res["summary"].get("task_success_rate"), res["summary"].get("mean_reward"), k,
                 res["summary"].get("pass_at_k"), k, res["summary"].get("pass_hat_k"))
    board = build_leaderboard(cfg, skipped=skipped)
    return {"ranked": [r["agent"] for r in board["rows"]], "skipped": skipped}
