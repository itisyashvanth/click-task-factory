"""Versioned public release of the benchmark.

    python -m taskfactory release

Writes release/<dataset>-<version>/:
  tasks/<task>/     the public task packages (hidden-split tasks are withheld)
  MANIFEST.json     dataset, version, canary GUID, base commit, Harbor version, and for
                    every task (hidden ones included) its split, difficulty, kind and
                    Harbor checksum. `taskfactory verify` uses the same checksums, so a
                    submission run on a modified task is rejected.

Contamination policy: every file carries the canary GUID; hidden tasks are never
published, so they keep measuring agents after the public tasks have leaked into
training data; a new version (new tasks from a newer base commit) replaces a
leaked one, and leaderboard results are always tied to a version.

Quality gate: a task whose blind solvers failed tests that trace to no stated
requirement (taskfactory/fairness_check.py) is quarantined: listed in the manifest
with the reason, never published, until it is rebuilt.
"""

from __future__ import annotations

import shutil
import tomllib
from importlib.metadata import version
from pathlib import Path

from .config import Config
from .docker_env import environment_pin
from .package import task_split
from .util import read_json, write_json
from .verify import harbor_task_checksum


def build_release(cfg: Config, out_root: Path | None = None) -> Path:
    rel = cfg.raw.get("release") or {}
    name = f"{rel.get('dataset', 'taskfactory')}-{rel.get('version', '0.0.0')}"
    out = (out_root or cfg.root / "release") / name
    if out.exists():
        shutil.rmtree(out)
    (out / "tasks").mkdir(parents=True)
    tasks = []
    for t in sorted(p for p in cfg.tasks_dir.iterdir() if (p / "task.toml").exists()):
        meta = tomllib.loads((t / "task.toml").read_text()).get("metadata", {})
        split = task_split(cfg, t.name)
        trace = (read_json(cfg.path("validation_dir") / t.name / "evaluation.json") or {}).get("traceability")
        if trace is not None and not trace.get("traceable"):
            split = "quarantined"
        tasks.append({"name": t.name, "split": split, "difficulty": meta.get("difficulty"),
                      "failures_traceable": None if trace is None else trace.get("traceable"),
                      "kind": meta.get("task_kind"), "fail_to_pass": meta.get("fail_to_pass_count"),
                      "harbor_checksum": harbor_task_checksum(t)})
        if split == "public":
            shutil.copytree(t, out / "tasks" / t.name)
    write_json(out / "MANIFEST.json", {
        "dataset": rel.get("dataset"), "version": rel.get("version"), "canary_guid": rel.get("canary_guid"),
        "repo": cfg.repo_name, "base_commit": cfg.base_commit, "harbor": version("harbor"),
        "public_tasks": sum(1 for t in tasks if t["split"] == "public"),
        "hidden_tasks": sum(1 for t in tasks if t["split"] == "hidden"),
        "quarantined_tasks": sum(1 for t in tasks if t["split"] == "quarantined"),
        "environment": environment_pin(cfg), "tasks": tasks})
    return out
