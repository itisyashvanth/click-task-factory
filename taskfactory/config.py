"""Load ``config/factory.toml`` into a typed object."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# click's own pinned tool versions (.pre-commit-config.yaml and uv.lock at the base
# commit), installed in every task image for the maintainability metrics.
QUALITY_TOOLS = ["ruff==0.15.9", "mypy==1.20.0", "radon==6.0.1"]
TEMPLATES = Path(__file__).resolve().parent / "templates"


@dataclass(frozen=True)
class Config:
    raw: dict
    root: Path

    # repo
    @property
    def repo_name(self) -> str: return self.raw["repo"]["name"]
    @property
    def repo_url(self) -> str: return self.raw["repo"]["url"]
    @property
    def base_tag(self) -> str: return self.raw["repo"]["base_tag"]
    @property
    def base_commit(self) -> str: return self.raw["repo"]["base_commit"]
    @property
    def license(self) -> str: return self.raw["repo"]["license"]
    @property
    def source_dir(self) -> str: return self.raw["repo"]["source_dir"]
    @property
    def tests_dir(self) -> str: return self.raw["repo"]["tests_dir"]

    # environment
    @property
    def python_image(self) -> str: return self.raw["environment"]["python_image"]
    @property
    def pytest_version(self) -> str: return self.raw["environment"]["pytest_version"]

    # factory
    @property
    def num_tasks(self) -> int: return int(self.raw["factory"]["num_tasks"])
    @property
    def num_ideas(self) -> int: return int(self.raw["factory"]["num_ideas"])
    @property
    def max_repair_rounds(self) -> int: return int(self.raw["factory"]["max_repair_rounds"])
    @property
    def flaky_reruns(self) -> int: return int(self.raw["factory"]["flaky_reruns"])
    @property
    def task_prefix(self) -> str: return self.raw["factory"]["task_prefix"]

    # models
    @property
    def main_model(self) -> str: return self.raw["models"]["main"]
    @property
    def main_effort(self) -> str: return self.raw["models"].get("main_effort", "high")
    @property
    def critic_model(self) -> str: return self.raw["models"]["critic"]

    # paths
    def path(self, key: str) -> Path:
        return self.root / self.raw["paths"][key]

    @property
    def repo_dir(self) -> Path:
        return self.path("work_dir") / self.repo_name.split("/")[-1]

    @property
    def tasks_dir(self) -> Path:
        return self.path("tasks_dir") / f"{self.repo_name.split('/')[-1]}-{self.base_tag}"

    @property
    def image_tag(self) -> str:
        # The tag includes a hash of the rendered Dockerfile, so a changed
        # environment can never silently reuse a stale image.
        import hashlib
        from .docker_env import render_dockerfile
        short = self.repo_name.split("/")[-1]
        h = hashlib.sha256(render_dockerfile(self).encode()).hexdigest()[:8]
        return f"taskfactory/{short}:{self.base_commit[:12]}-{h}"


def load_config(path: Path | None = None) -> Config:
    path = path or ROOT / "config" / "factory.toml"
    raw = tomllib.loads(path.read_text())
    commit = raw["repo"]["base_commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"base_commit must be a full 40-char hex SHA, got {commit!r}")
    return Config(raw=raw, root=ROOT)
