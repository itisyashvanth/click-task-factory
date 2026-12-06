"""Run the two mandatory Harbor validation passes and read back the reward.

Exactly the commands from the participant guide:
    harbor run -p <task_dir> -a nop    -k 1 -o <out_dir> --no-delete -y
    harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y
"""

from __future__ import annotations

import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .util import log, read_json, run

EXPECTED = {"nop": 0.0, "oracle": 1.0}


@dataclass
class HarborResult:
    agent: str
    reward: float | None
    expected: float
    ok: bool
    seconds: float
    job_dir: str
    command: str
    exit_code: int
    details: dict | None = None
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def harbor_bin() -> str:
    exe = shutil.which("harbor") or str(Path(sys.executable).parent / "harbor")
    return exe


def run_harbor(task_dir: Path, agent: str, out_dir: Path, timeout: int = 3600) -> HarborResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    before = {p for p in out_dir.iterdir()} if out_dir.exists() else set()
    cmd = [harbor_bin(), "run", "-p", str(task_dir), "-a", agent, "-k", "1",
           "-o", str(out_dir), "--no-delete", "-y"]
    log.info("harbor %s: %s", agent, task_dir.name)
    t0 = time.time()
    proc = run(cmd, check=False, timeout=timeout)
    secs = time.time() - t0
    new = sorted((p for p in out_dir.iterdir() if p not in before), key=lambda p: p.stat().st_mtime)
    job_dir = new[-1] if new else out_dir
    (job_dir / "harbor_stdout.txt").write_text(proc.stdout[-20000:] + "\n--- stderr ---\n" + proc.stderr[-20000:])

    reward, details = _find_reward(job_dir)
    expected = EXPECTED[agent]
    err = "" if reward is not None else "null reward (no reward.txt found): environment crash?"
    return HarborResult(
        agent=agent,
        reward=reward,
        expected=expected,
        ok=reward is not None and abs(reward - expected) < 1e-9,
        seconds=round(secs, 1),
        job_dir=str(job_dir),
        command=" ".join(cmd),
        exit_code=proc.returncode,
        details=details,
        error=err,
    )


def _find_reward(job_dir: Path) -> tuple[float | None, dict | None]:
    rewards = sorted(job_dir.rglob("verifier/reward.txt"))
    if not rewards:
        return None, None
    txt = rewards[-1].read_text().strip()
    try:
        reward = float(txt)
    except ValueError:
        return None, None
    details = read_json(rewards[-1].parent / "reward_details.json")
    return reward, details
