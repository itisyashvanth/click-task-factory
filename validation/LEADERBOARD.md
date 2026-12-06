# Agent leaderboard

0 agent(s) on 5 task(s). Mean reward is the guide's reward averaged over attempts; the 95% interval comes from resampling tasks (bootstrap). Agents in the same **tier** cannot be told apart with this many tasks.

Scale calibration: nop baseline scores 0 on every task: **True**; oracle baseline scores 1 on every task: **True**.

> Only 5 tasks: intervals are wide, so treat the order inside a tier as a tie. Use at least 20 tasks to separate agents.

## Ranking

| Rank | Tier | Agent | Model | Mean reward [95% CI] | TSR [95% CI] | pass@k | pass^k | Requirements met | Maintainability (solved) | Integrity violations | Cost / success (USD) | Within budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| (ceiling) | - | `baseline-oracle` | oracle | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 1.00 | 1.00 | 100% | 0.98 | 0 | - | 100% |
| (floor) | - | `baseline-nop` | nop | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | 0.00 | 0.00 | 0% | - | 0 | - | 100% |

## How they work (from trajectories)

Only for agents that write an ATIF trajectory. Tool-call accuracy = share of tool calls that did not fail; recovery = share of errors followed by a successful retry or a passing test run; loops and risky side effects = number of trials with them.

| Agent | Trials with trajectory | Tool-call accuracy | Error recovery | Loop trials | Risky side-effect trials | Tokens / success | Seconds / success |
|---|---|---|---|---|---|---|---|

## Why attempts failed

plan = ran normally but the solution was wrong or incomplete; tool = unrecovered tool errors or a loop; environment = harness, container or agent process failure; integrity = tampered with tests or grading.

| Agent | Failed attempts | Plan | Tool | Environment | Integrity |
|---|---|---|---|---|---|
| `baseline-oracle` | 0 | 0 | 0 | 0 | 0 |
| `baseline-nop` | 5 | 5 | 0 | 0 | 0 |

## Per task (mean reward)

| Agent | `byte-size-type` | `option-abbreviation` | `option-conflicts-with` | `prompt-max-attempts` | `result-assert-exit-code` |
|---|---|---|---|---|---|
| `baseline-oracle` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `baseline-nop` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| **agents solving it** | 0 | 0 | 0 | 0 | 0 |
