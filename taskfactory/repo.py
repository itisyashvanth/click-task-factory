"""Clone the target repository and pin it to the base commit."""

from __future__ import annotations

from pathlib import Path

from .config import Config
from .util import log, run


def ensure_clone(cfg: Config) -> Path:
    """Clone (if needed), fetch, and check out the base commit. Returns the repo path."""
    repo = cfg.repo_dir
    if not (repo / ".git").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        log.info("cloning %s", cfg.repo_url)
        run(["git", "clone", "-q", cfg.repo_url, str(repo)], timeout=600)
    run(["git", "fetch", "-q", "--tags", "origin"], cwd=repo, timeout=600, check=False)
    run(["git", "checkout", "-q", "--detach", cfg.base_commit], cwd=repo)
    verify_base(cfg)
    return repo


def verify_base(cfg: Config) -> dict:
    """Check that HEAD is the base commit, the tree is clean, and the tag matches."""
    repo = cfg.repo_dir
    head = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    tag_commit = run(
        ["git", "rev-parse", f"{cfg.base_tag}^{{commit}}"], cwd=repo, check=False
    ).stdout.strip()
    dirty = run(["git", "status", "--porcelain"], cwd=repo).stdout.strip()
    info = {
        "head": head,
        "base_commit": cfg.base_commit,
        "tag": cfg.base_tag,
        "tag_commit": tag_commit,
        "clean": not dirty,
    }
    if head != cfg.base_commit:
        raise RuntimeError(f"HEAD {head} != base_commit {cfg.base_commit}")
    if tag_commit and tag_commit != cfg.base_commit:
        raise RuntimeError(f"tag {cfg.base_tag} -> {tag_commit}, expected {cfg.base_commit}")
    if dirty:
        raise RuntimeError(f"working tree is not clean:\n{dirty}")
    return info


def upstream_ref(cfg: Config) -> str:
    """Newest upstream branch to check novelty against."""
    repo = cfg.repo_dir
    for ref in ("origin/main", "origin/master", "origin/stable"):
        if run(["git", "rev-parse", "--verify", "-q", ref], cwd=repo, check=False).returncode == 0:
            return ref
    return "HEAD"


def git_grep_count(cfg: Config, pattern: str, ref: str, paths: list[str]) -> int:
    proc = run(
        ["git", "grep", "-c", "-i", "-E", pattern, ref, "--", *paths],
        cwd=cfg.repo_dir,
        check=False,
    )
    total = 0
    for line in proc.stdout.splitlines():
        try:
            total += int(line.rsplit(":", 1)[1])
        except (IndexError, ValueError):
            pass
    return total
