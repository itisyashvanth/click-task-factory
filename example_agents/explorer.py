"""A minimal custom Harbor agent, to show how your own agent plugs into the leaderboard.

It uses no model: it explores the repository, runs a quick test, makes no edits and
records what it did as an ATIF trajectory (agent/trajectory.json), the format the
leaderboard's trajectory metrics read. Expect reward 0 with failure mode "plan:
made no edits". Replace run() with your own agent loop.

Roster entry (config/agents.toml):

    [[agent]]
    name = "example-explorer"
    harbor_agent = "example_agents.explorer:ExplorerAgent"
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

COMMANDS = [
    "ls src/click",
    "git status --short",
    "python -m pytest tests/test_basic.py -q -p no:cacheprovider 2>&1 | tail -3",
]


class ExplorerAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "example-explorer"

    def version(self) -> str:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        now = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731
        steps = [{"step_id": 1, "timestamp": now(), "source": "user", "message": instruction},
                 {"step_id": 2, "timestamp": now(), "source": "agent",
                  "message": "Plan: 1. look at the package 2. check the working tree 3. run a quick test."}]
        for i, cmd in enumerate(COMMANDS, start=3):
            res = await environment.exec(cmd, cwd="/app", timeout_sec=300)
            out = (res.stdout or "") + (res.stderr or "")
            steps.append({"step_id": i, "timestamp": now(), "source": "agent", "message": "",
                          "tool_calls": [{"tool_call_id": f"call_{i}", "function_name": "Bash",
                                          "arguments": {"command": cmd}}],
                          "observation": {"results": [{"source_call_id": f"call_{i}", "content": out[-4000:],
                                                       "extra": {"tool_result_metadata":
                                                                 {"is_error": res.return_code != 0}}}]}})
        trajectory = {"schema_version": "ATIF-v1.4", "session_id": "example-explorer",
                      "agent": {"name": self.name(), "version": self.version()}, "steps": steps,
                      "final_metrics": {"total_prompt_tokens": 0, "total_completion_tokens": 0,
                                        "total_cost_usd": 0.0}}
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "trajectory.json").write_text(json.dumps(trajectory, indent=1))
