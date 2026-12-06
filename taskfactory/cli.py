"""Command-line interface.

    python -m taskfactory doctor      # check Docker, Harbor, git, credentials
    python -m taskfactory prepare     # clone + pin repo, build image, run base suite
    python -m taskfactory generate    # ideate -> select -> build -> package 5 tasks
    python -m taskfactory extend --run-id run7 --base-runs run6 --add 7
                                      # grow the task set toward [difficulty.targets]
    python -m taskfactory package     # re-render task packages from a run's build outputs (no model)
    python -m taskfactory audit       # attack every task's verifier with adversarial solutions
    python -m taskfactory agents      # run every agent in config/agents.toml through Harbor + leaderboard
    python -m taskfactory leaderboard # rebuild validation/LEADERBOARD.md from saved agent results
    python -m taskfactory verify JOB  # re-grade a submitted Harbor run from scratch (anti-cheating)
    python -m taskfactory release     # versioned public release + manifest (hidden split withheld)
    python -m taskfactory harbor      # nop + oracle for every task (guide's commands)
    python -m taskfactory mutate      # mutation testing
    python -m taskfactory matrix      # cross-task distinctness matrix
    python -m taskfactory evaluate    # blind solve (strong/weak model), patch coverage, instruction size
    python -m taskfactory report      # validation/summary.json + REPORT.md
    python -m taskfactory review-kit  # docs/REVIEW_KIT.md: one checklist per task for a human reviewer
    python -m taskfactory run         # all of the above, in order
    python -m taskfactory validate    # harbor + mutate + matrix + report on existing tasks
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from .config import load_config
from .util import log, run, setup_logging


def _load_env(root: Path) -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(root / ".env", override=False)


def doctor(cfg) -> int:
    from . import docker_env, harbor_run

    checks = []
    checks.append(("docker daemon", docker_env.docker_available()))
    hb = run([harbor_run.harbor_bin(), "--version"], check=False)
    checks.append((f"harbor ({(hb.stdout or hb.stderr).strip()[:40]})", hb.returncode == 0 and "0.25" in (hb.stdout + hb.stderr)))
    checks.append(("git", shutil.which("git") is not None))
    mode = os.environ.get("TF_LLM_MODE", "auto")
    backend = (os.environ.get("TF_LLM_BACKEND") or cfg.raw["models"].get("backend", "claude-code")).lower()
    if backend == "claude-code":
        cc = run([shutil.which("claude") or str(Path.home() / ".local/bin/claude"), "--version"], check=False)
        ok = cc.returncode == 0
        checks.append((f"model backend claude-code ({cc.stdout.strip()[:30]}; mode={mode})", ok or mode == "replay"))
    else:
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
        checks.append((f"model backend anthropic-api key (mode={mode})", has_key or mode == "replay"))
    for name, ok in checks:
        print(f"  [{'ok' if ok else '!!'}] {name}")
    return 0 if all(ok for _, ok in checks) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="taskfactory")
    ap.add_argument("command", choices=["doctor", "prepare", "generate", "harbor", "mutate",
                                        "matrix", "evaluate", "audit", "agents", "leaderboard", "verify", "release",
                                        "package", "report", "run", "validate", "extend", "review-kit"])
    ap.add_argument("target", nargs="?", default=None, help="verify: Harbor job directory to re-grade")
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--run-id", default=None, help="reuse/name a run directory under work/runs/")
    ap.add_argument("--repeats", type=int, default=1, help="Harbor nop/oracle repetitions per task")
    ap.add_argument("--no-solvers", action="store_true", help="evaluate: skip the blind-solve model runs")
    ap.add_argument("--agents", type=Path, default=None, help="agents: roster file (default config/agents.toml)")
    ap.add_argument("--only", default=None, help="agents: comma-separated agent names to run (default: all)")
    ap.add_argument("--attempts", type=int, default=None, help="agents: attempts per task (default: from the roster)")
    ap.add_argument("--base-runs", default=None, help="extend: comma-separated runs whose tasks are kept")
    ap.add_argument("--add", type=int, default=None, help="extend: number of new tasks to build")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    cfg = load_config(a.config)
    _load_env(cfg.root)
    from . import pipeline, report
    from .llm import LLM

    rdir = None
    if a.command in ("generate", "run", "report", "package", "extend"):
        rdir = pipeline.run_dir(cfg, a.run_id or (None if a.command not in ("report", "package") else _latest_run(cfg)))
    setup_logging(a.verbose, (rdir or cfg.path("validation_dir")) / f"{a.command}.log")

    if a.command == "doctor":
        return doctor(cfg)
    if a.command in ("prepare", "run"):
        pipeline.prepare(cfg)
    elif a.command in ("validate", "mutate", "matrix", "evaluate", "audit"):
        from .repo import ensure_clone
        ensure_clone(cfg)  # mutation testing needs a local clone at the base commit
    if a.command in ("generate", "run"):
        llm = LLM(cfg.path("cache_dir"), backend=cfg.raw["models"].get("backend"))
        built = pipeline.generate(cfg, llm, rdir)
        log.info("built %d tasks: %s", len(built), [b["name"] for b in built])
    if a.command == "extend":
        if not (a.run_id and a.base_runs and a.add):
            ap.error("extend needs --run-id, --base-runs and --add")
        llm = LLM(cfg.path("cache_dir"), backend=cfg.raw["models"].get("backend"))
        built = pipeline.extend(cfg, llm, rdir, [x.strip() for x in a.base_runs.split(",") if x.strip()], a.add)
        log.info("extend: built %d new tasks: %s", len(built), [(b["name"], b["difficulty"]) for b in built])
        log.info("packaged %d tasks", len(pipeline.package_from_builds(cfg, rdir)))
    if a.command == "package":
        from .repo import ensure_clone
        ensure_clone(cfg)
        log.info("packaged %d tasks from %s", len(pipeline.package_from_builds(cfg, rdir)), rdir)
    if a.command in ("harbor", "run", "validate"):
        log.info("harbor: %s", pipeline.harbor_all(cfg, a.repeats))
    if a.command in ("mutate", "run", "validate"):
        log.info("mutation: %s", pipeline.mutation_all(cfg))
    if a.command in ("matrix", "run", "validate"):
        m = pipeline.matrix_all(cfg)
        log.info("matrix distinct=%s off_diagonal_max=%s", m["distinct"], m["off_diagonal_max"])
    if a.command == "agents":
        from .agents import run_agents
        only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
        log.info("agents: %s", run_agents(cfg, a.agents, only, a.attempts))
    if a.command == "verify":
        if not a.target:
            ap.error("verify needs a Harbor job directory")
        from .verify import main as verify_main
        return 0 if verify_main(cfg, Path(a.target))["verified"] else 2
    if a.command == "review-kit":
        from .review_kit import build_review_kit
        log.info("review kit -> %s", build_review_kit(cfg))
    if a.command == "release":
        from .release import build_release
        log.info("release -> %s", build_release(cfg))
    if a.command in ("agents", "leaderboard"):
        from .leaderboard import build_leaderboard
        b = build_leaderboard(cfg) if a.command == "leaderboard" else None
        log.info("leaderboard -> %s%s", cfg.path("validation_dir") / "LEADERBOARD.md",
                 f" ({len(b['rows'])} rows)" if b else "")
    if a.command in ("audit", "run", "validate"):
        from .audit import audit_all
        log.info("audit: %s", audit_all(cfg))
    if a.command in ("evaluate", "run", "validate"):
        from .evaluate import evaluate_task
        llm = LLM(cfg.path("cache_dir"), backend=cfg.raw["models"].get("backend"))
        for t in pipeline.task_dirs(cfg):
            evaluate_task(cfg, llm, t, solvers=not a.no_solvers)
    if a.command in ("report", "run", "validate"):
        s = report.build_report(cfg, rdir or (cfg.path("work_dir") / "runs" / _latest_run(cfg) if _latest_run(cfg) else None))
        log.info("report: all_harbor_ok=%s distinct=%s -> %s", s["all_harbor_ok"], s["cross_task_distinct"],
                 cfg.path("validation_dir") / "REPORT.md")
    return 0


def _latest_run(cfg) -> str | None:
    d = cfg.path("work_dir") / "runs"
    runs = sorted(p.name for p in d.iterdir() if p.is_dir()) if d.exists() else []
    return runs[-1] if runs else None


if __name__ == "__main__":
    sys.exit(main())
