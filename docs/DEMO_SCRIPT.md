# Walkthrough video script (≈8 minutes)

Goal: show the **factory working end to end**, not five pre-made folders.
Record the terminal at a readable font size. Use `make replay` for the live
segment if time is short (same pipeline, cached model answers), and say so on camera.

| Time | Show | Say |
|---|---|---|
| 0:00 | README "The problem we solve" table | "Coding agents are judged on benchmarks, and good tasks are scarce: a human needs hours per task, and model-written tasks can be broken, unfair, weak, gameable or badly calibrated. This table is the whole project: each of those five faults, and the check that catches it." |
| 0:20 | README diagram | "This is SnypScore, a task factory. It reads pallets/click at release 8.5.1 and produces Harbor tasks automatically. The model proposes; Docker and deterministic checks decide what ships." |
| 0:30 | `make doctor` | "Docker, Harbor 0.25, git and the model backend are checked first." |
| 0:45 | `cat config/factory.toml` | "One repo, one pinned commit. Note the annotated-tag trap: we record the commit, cf19179e…, not the tag object." |
| 1:00 | `python -m taskfactory prepare` | "The task environment is built from upstream at that exact commit. All 2,434 existing click tests pass in Docker with networking off." |
| 1:30 | `python -m taskfactory generate` (or `make replay`) with the log scrolling | "The model sees an AST map of click's API and proposes ideas. Scripts then reject bug fixes, reject anything that already exists in click or upstream main, and pick ideas of different kinds in different modules." Open `work/runs/<run>/selection.json`. |
| 2:30 | One build log: `work/runs/<run>/builds/<task>/build_log.json` | "For each idea: a spec, then a second model critiques it for ambiguity. The implementation and the tests are written by separate calls, and the test writer never sees the patch. Docker then checks that the tests fail on the original code, pass with the patch three times in a row, and that nothing existing breaks. If not, a repair step fixes whichever side contradicts the instruction. A last fairness check makes sure the instruction states everything the tests assert." |
| 3:30 | `tree tasks/click-8.5.1/<task>` and `cat instruction.md` | "This is the Harbor package. The instruction is the only thing an agent sees." |
| 4:00 | Run the guide's commands live on one task: `harbor run -p … -a nop …` then `-a oracle` | "Nop gives 0.0, oracle gives 1.0. The verifier runs in a fresh container and receives the agent's work only as a git diff." |
| 4:45 | `validation/REPORT.md`, top tables | "Every task: Harbor results, mutation testing (how many deliberately broken implementations the tests catch, docstrings excluded, hangs and broken existing tests counted the way the real grader counts them), and the cross-task matrix: each task's solution passes only its own tests." |
| 5:15 | REPORT.md "Evaluation metrics" | "Difficulty is measured, not guessed: three blind attempts each by a weak and a strong model, majority verdict. Failures traced: every test a solver failed maps to a numbered requirement of the instruction, so a hard task is hard to implement, not hard to guess. Tasks that fail this are quarantined." |
| 5:45 | `config/factory.toml` `[difficulty]`, then `work/runs/run7/built.json` | "`taskfactory extend` grows the set toward a mixed ladder of easy, medium and hard tasks. It aims each new task at the scarcest level and hardens it with explicit requirements until even the strong model fails. If it doesn't get there, the task ships with the level it actually measured." |
| 6:15 | `validation/grader_audit.json` | "We attack every verifier: sabotaged tests, planted conftest files, an agent that rewrites pytest's results from inside click. Building this audit found a real hole, which is now closed twice over." |
| 6:45 | `config/agents.toml`, `validation/LEADERBOARD.md` | "Any agent, any model, plugged in with no special setup: same tasks, same attempts, same budgets, same verifier. Results carry a fingerprint of those conditions and only matching results are ranked, in tiers with confidence intervals. `taskfactory verify` re-grades a submitted run from scratch, so a faked reward is caught." |
| 7:15 | `release/<dataset>-<version>/MANIFEST.json` | "Releases are versioned: task checksums, the canary string against training contamination, an optional hidden split, and a pinned environment, with the base image locked by digest and every package at an exact version." |
| 7:40 | `docs/TECHNICAL_REPORT.md` limitations, `validation/manual_fixes.md` | "What we did not solve, and every manual intervention, is documented." |
