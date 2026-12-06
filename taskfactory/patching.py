"""Apply search/replace edits to a scratch worktree and produce a git patch.

The model never writes a unified diff directly; git builds it, so patches are
always well-formed and always apply to the base commit.
"""

from __future__ import annotations

import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .config import Config
from .schemas import Edit
from .util import run


class EditError(ValueError):
    pass


@contextmanager
def worktree(cfg: Config, patch: str | None = None):
    tmp = Path(tempfile.mkdtemp(prefix="tf-wt-"))
    wt = tmp / "wt"
    run(["git", "worktree", "add", "-q", "--detach", str(wt), cfg.base_commit], cwd=cfg.repo_dir)
    try:
        if patch:
            run(["git", "apply", "--whitespace=nowarn", "-"], cwd=wt, input=patch)
        yield wt
    finally:
        run(["git", "worktree", "remove", "--force", str(wt)], cwd=cfg.repo_dir, check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def _safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if root.resolve() not in p.parents:
        raise EditError(f"path escapes repository: {rel}")
    if rel.startswith("tests/") or "/tests/" in rel:
        raise EditError(f"reference patch must not modify repository tests: {rel}")
    return p


def apply_edits(root: Path, edits: list[Edit], hints: bool = False) -> None:
    for i, e in enumerate(edits, 1):
        p = _safe_path(root, e.path)
        if e.search == "":
            if p.exists():
                raise EditError(f"edit {i}: {e.path} already exists; use a search/replace edit")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(e.replace)
            continue
        if not p.exists():
            raise EditError(f"edit {i}: file {e.path} does not exist")
        text = p.read_text()
        n = text.count(e.search)
        if n != 1:
            snippet = e.search.strip().splitlines()[0][:120] if e.search.strip() else ""
            msg = f"edit {i}: search text occurs {n} times in {e.path} (must be exactly 1): {snippet!r}"
            if hints and n == 0:
                msg += closest_lines(text, e.search)
            elif hints:
                msg += "\n  Add surrounding lines to the search text so it matches one place only."
            raise EditError(msg)
        p.write_text(text.replace(e.search, e.replace, 1))


def closest_lines(text: str, search: str, context: int = 2) -> str:
    """Where the file holds the lines most like the search text, so a model can
    copy the real text. Only file content, nothing about tests."""
    import difflib
    want = [l.strip() for l in search.splitlines() if l.strip()]
    lines = text.splitlines()
    if not want or not lines:
        return ""
    best = (0.0, -1)
    for j, line in enumerate(lines):
        s = line.strip()
        if s:
            r = difflib.SequenceMatcher(None, want[0], s).ratio()
            if r > best[0]:
                best = (r, j)
    r, j = best
    if r < 0.6:
        return ""
    lo, hi = max(0, j - context), min(len(lines), j + len(want) + context)
    shown = "\n".join(f"  {k + 1:5}| {lines[k]}" for k in range(lo, hi))
    return f"\n  The closest text in the file is at line {j + 1}:\n{shown}"


def diff(root: Path) -> str:
    run(["git", "add", "-A"], cwd=root)
    out = run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=root).stdout
    run(["git", "reset", "-q"], cwd=root)
    return out


def build_patch(cfg: Config, edits: list[Edit], base_patch: str | None = None,
                hints: bool = False) -> str:
    """Apply edits (optionally on top of an existing patch) and return the full patch."""
    with worktree(cfg, base_patch) as wt:
        apply_edits(wt, edits, hints)
        patch = diff(wt)
        # Cheap syntax check of every changed Python file.
        for line in patch.splitlines():
            if line.startswith("+++ b/") and line.endswith(".py"):
                rel = line[6:]
                proc = run(["python3", "-m", "py_compile", str(wt / rel)], check=False)
                if proc.returncode != 0:
                    raise EditError(f"syntax error in {rel}:\n{proc.stderr[-1500:]}")
    if not patch.strip():
        raise EditError("the edits produced an empty patch")
    return patch


def patch_files(patch: str) -> list[str]:
    return [l[6:] for l in patch.splitlines() if l.startswith("+++ b/")]
