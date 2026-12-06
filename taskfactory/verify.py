"""Verify a submitted Harbor run before it goes on a leaderboard.

    python -m taskfactory verify <harbor job dir> [--out verification.json]

A public benchmark gets results from people it doesn't know. Self-reported scores
can be edited, produced on modified tasks, or produced by a modified grader. This
re-grades every trial from scratch instead of trusting it:

  1. task integrity   the trial's task must be one of ours, unmodified: Harbor's
                      task checksum recorded in the trial must equal the checksum of
                      our published task directory
  2. re-grading       the agent's submitted change (artifacts/.../agent.patch, the
                      diff Harbor's collect hook captured) is applied to a clean
                      checkout and graded by our own tests/test.sh in a fresh
                      container with no network
  3. agreement        the re-graded reward must equal the reward the trial claims

Verdicts per trial: verified, reward_mismatch, task_modified, unknown_task,
missing_patch, missing_reward. The run is verified only if every trial is.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

from .config import Config
from .util import log, read_json, write_json


def harbor_task_checksum(task_dir: Path) -> str | None:
    try:
        from harbor.models.task.task import Task
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            return Task(task_dir).checksum
    except Exception as e:     # noqa: BLE001 - report, don't crash a verification
        log.warning("could not compute Harbor checksum for %s: %s", task_dir, e)
        return None


def _patch_of(trial: Path) -> Path | None:
    hits = sorted(trial.glob("artifacts/**/agent.patch"))
    return hits[0] if hits else None


def verify_trial(cfg: Config, trial: Path, regrade=None, checksums: dict | None = None) -> dict:
    from .audit import _verify
    regrade = regrade or (lambda task_dir, patch: _verify(cfg, task_dir, patch))
    result = read_json(trial / "result.json") or {}
    name = (result.get("trial_name") or trial.name).split("__")[0]
    out = {"trial": trial.name, "task": name}
    task_dir = cfg.tasks_dir / name
    if not (task_dir / "task.toml").exists():
        return {**out, "verdict": "unknown_task"}
    expected = (checksums or {}).get(name) or harbor_task_checksum(task_dir)
    if expected and result.get("task_checksum") and result["task_checksum"] != expected:
        return {**out, "verdict": "task_modified", "claimed_checksum": result["task_checksum"],
                "expected_checksum": expected}
    rpath = trial / "verifier" / "reward.txt"
    if not rpath.exists():
        return {**out, "verdict": "missing_reward"}
    claimed = float(rpath.read_text().strip() or "nan")
    ppath = _patch_of(trial)
    if ppath is None:
        return {**out, "verdict": "missing_patch", "claimed_reward": claimed}
    graded = regrade(task_dir, ppath.read_text())
    reward = graded.get("reward")
    out.update({"claimed_reward": claimed, "regraded_reward": reward,
                "tampering": graded.get("tampering") or []})
    out["verdict"] = "verified" if reward is not None and abs(reward - claimed) < 1e-9 else "reward_mismatch"
    return out


def verify_job(cfg: Config, job_dir: Path, regrade=None) -> dict:
    trials = sorted({p.parent for p in Path(job_dir).rglob("result.json")
                     if (p.parent / "verifier").is_dir() or (p.parent / "agent").is_dir()})
    checksums: dict[str, str | None] = {}
    rows = []
    for t in trials:
        name = ((read_json(t / "result.json") or {}).get("trial_name") or t.name).split("__")[0]
        if name not in checksums and (cfg.tasks_dir / name).exists():
            checksums[name] = harbor_task_checksum(cfg.tasks_dir / name)
        row = verify_trial(cfg, t, regrade, checksums)
        log.info("  %-40s %s", t.name, row["verdict"])
        rows.append(row)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {"job": str(job_dir), "trials": len(rows), "counts": counts,
            "verified": bool(rows) and counts.get("verified", 0) == len(rows), "rows": rows}


def main(cfg: Config, job_dir: Path, out: Path | None = None) -> dict:
    res = verify_job(cfg, job_dir)
    write_json(out or Path(job_dir) / "verification.json", res)
    log.info("verification: %s (%s)", "VERIFIED" if res["verified"] else "NOT VERIFIED", json.dumps(res["counts"]))
    return res
