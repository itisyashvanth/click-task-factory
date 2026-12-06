"""Build the task environment image and run test suites inside it.

The image built here comes from the exact Dockerfile shipped in every task's
``environment/`` folder, so local validation and Harbor see the same environment.
Validation containers run with ``--network none``.
"""

from __future__ import annotations

import shutil
import subprocess
import uuid
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .config import QUALITY_TOOLS, TEMPLATES, Config
from .util import log, read_json, run


def render_dockerfile(cfg: Config) -> str:
    return (TEMPLATES / "Dockerfile.tmpl").read_text().format(
        repo_name=cfg.repo_name,
        repo_url=cfg.repo_url,
        base_tag=cfg.base_tag,
        base_commit=cfg.base_commit,
        python_image=cfg.python_image,
        pytest_version=cfg.pytest_version,
        quality_tools=" ".join(f'"{t}"' for t in QUALITY_TOOLS),
        locked_packages=" ".join(f'"{p}"' for p in locked_packages()),
    )


def locked_packages() -> list[str]:
    """Exact package pins of the task image (templates/requirements.lock)."""
    f = TEMPLATES / "requirements.lock"
    if not f.exists():
        return []
    return [l.strip() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")]


def environment_pin(cfg: Config) -> dict:
    """What makes the task environment reproducible, for the release manifest."""
    import hashlib
    df = render_dockerfile(cfg)
    return {
        "base_image": cfg.python_image,
        "base_image_pinned_by_digest": "@sha256:" in cfg.python_image,
        "python_packages": locked_packages(),
        "python_packages_locked": "{locked_packages}" in (TEMPLATES / "Dockerfile.tmpl").read_text(),
        "dockerfile_sha256": hashlib.sha256(df.encode()).hexdigest(),
        "image_tag": cfg.image_tag,
        "not_pinned": "Debian packages (git, ca-certificates, less) come from the base image's "
                      "release via apt; their patch versions can differ between builds.",
    }


def docker_available() -> bool:
    return run(["docker", "info"], check=False, timeout=30).returncode == 0


def build_image(cfg: Config, force: bool = False) -> str:
    tag = cfg.image_tag
    exists = run(["docker", "image", "inspect", tag], check=False).returncode == 0
    if exists and not force:
        return tag
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Dockerfile").write_text(render_dockerfile(cfg))
        log.info("building image %s", tag)
        run(["docker", "build", "-q", "-t", tag, tmp], timeout=1800)
    return tag


# Script executed inside the validation container.
_RUNNER = r"""#!/bin/bash
set -u
cd /app
if [ -s /tf/in/solution.patch ]; then
  if ! git apply --whitespace=nowarn /tf/in/solution.patch 2> /tf/out/apply_error.txt; then
    echo APPLY_FAILED > /tf/out/status.txt
    exit 0
  fi
fi
export PYTHONPATH=/tf/in
export PYTHONDONTWRITEBYTECODE=1
if [ "${TF_SKIP_REGRESSION:-0}" != "1" ]; then
  python -m pytest tests -p tf_report --tf-out=/tf/out/regression.json \
      -p no:cacheprovider -q -rN > /tf/out/regression_output.txt 2>&1
fi
if [ -s /tf/in/test_feature.py ]; then
  cd /tf/in
  python -m pytest test_feature.py -c /tf/in/pytest.ini --rootdir=/tf/in \
      -p tf_report --tf-out=/tf/out/feature.json \
      -p no:cacheprovider -q -rA > /tf/out/feature_output.txt 2>&1
fi
echo OK > /tf/out/status.txt
"""


@dataclass
class SuiteResult:
    status: str  # OK | APPLY_FAILED | CRASH | TIMEOUT
    regression: dict[str, str] = field(default_factory=dict)
    feature: dict[str, str] = field(default_factory=dict)
    apply_error: str = ""
    regression_output: str = ""
    feature_output: str = ""

    def passed(self, which: str) -> set[str]:
        d = self.regression if which == "regression" else self.feature
        return {k for k, v in d.items() if v == "passed"}


def run_suite(
    cfg: Config,
    patch: str | None = None,
    feature_test: str | None = None,
    skip_regression: bool = False,
    timeout: int = 900,
) -> SuiteResult:
    """Apply ``patch`` (optional) to the pristine repo and run the test suites."""
    image = build_image(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "in").mkdir()
        (tmp_path / "out").mkdir()
        (tmp_path / "in" / "solution.patch").write_text(patch or "")
        (tmp_path / "in" / "test_feature.py").write_text(feature_test or "")
        shutil.copy(TEMPLATES / "tf_report.py", tmp_path / "in" / "tf_report.py")
        shutil.copy(TEMPLATES / "pytest.ini", tmp_path / "in" / "pytest.ini")
        (tmp_path / "in" / "runner.sh").write_text(_RUNNER)
        name = f"tf-suite-{uuid.uuid4().hex[:12]}"
        cmd = [
            "docker", "run", "--rm", "--name", name, "--network", "none",
            "-v", f"{tmp_path}:/tf",
            "-e", f"TF_SKIP_REGRESSION={1 if skip_regression else 0}",
            image, "bash", "/tf/in/runner.sh",
        ]
        try:
            proc = run(cmd, check=False, timeout=timeout)
        except subprocess.TimeoutExpired:
            # killing the docker client does not stop the container: stop it explicitly
            run(["docker", "kill", name], check=False, timeout=60)
            return SuiteResult(status="TIMEOUT", regression={}, feature={}, apply_error="",
                               regression_output="", feature_output=f"[suite timed out after {timeout}s]")
        out = tmp_path / "out"
        status = (out / "status.txt").read_text().strip() if (out / "status.txt").exists() else "CRASH"
        res = SuiteResult(
            status=status,
            regression=read_json(out / "regression.json", {}) or {},
            feature=read_json(out / "feature.json", {}) or {},
            apply_error=_read(out / "apply_error.txt"),
            regression_output=_read(out / "regression_output.txt")[-6000:],
            feature_output=_read(out / "feature_output.txt")[-8000:],
        )
        if status == "CRASH":
            res.feature_output += f"\n[docker exit {proc.returncode}]\n{proc.stderr[-3000:]}"
        return res


def _read(p: Path) -> str:
    try:
        return p.read_text()
    except OSError:
        return ""
