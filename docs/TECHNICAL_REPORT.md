# Technical report: Coding Task Factory (Innodata AI Hackathon, Track 1)

> Results quoted here come from `validation/summary.json` and `validation/REPORT.md`,
> which the pipeline generates. Section 8 is filled from the final run; anything not yet
> executed is marked as such.

## 0. The problem

Good coding-agent benchmark tasks are scarce: each needs a realistic request, a reference
solution, and tests that are correct and fair, and writing them by hand takes an expert
hours per task. Feature work is hardest to source, because there is no commit history to
mine for it. Model-generated tasks are fast but untrustworthy. They can be **broken**,
**unfair** (tests demand unstated details), **weak** (tests miss wrong code),
**gameable** (the grader can be tricked) or **uncalibrated** (all easy or all
impossible). This factory generates feature tasks and rejects or repairs every one that
shows any of those five faults, using execution rather than a model's opinion. The README
section "The problem we solve" maps each fault to its check. Sections 5, 6, 10 and 11
give the evidence.

## 1. What we built

A reusable pipeline that turns a pinned open-source repository into **Harbor 0.25.x
feature-development tasks**. Each task contains an instruction, a reference patch, hidden
feature tests, the list of existing regression tests, and a Docker environment. Every
task is proven with the guide's validation matrix (nop → 0.0, oracle → 1.0).
The pipeline produces the tasks; nobody hand-writes them. Running it again produces a
new set (new ideas are proposed and re-checked against the same gates).

## 2. Repository and starting commit

| | |
|---|---|
| Repository | `pallets/click` (Python CLI toolkit), test runner `pytest` |
| Release | `8.5.1`, published 2026-11-05 |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Licence | BSD-3-Clause (recorded in every `task.toml`) |
| Existing suite at base, in the task image | 2,434 passed, 24 skipped, 1 xfailed, 0 failed (3/3 identical runs, `--network none`) |

**Why click over zod and jsoncpp:** a small, readable codebase (~12.7k lines, 17
modules); a fast suite (~4 s), so every candidate can be tested many times; a pure-Python
build with minimal Docker risk; and many independent extension points (dispatch,
parameters, types, help, prompts, testing utilities), which makes genuinely different
features possible.

**Annotated-tag trap:** `git ls-remote` lists `57292a92…` for `8.5.1`. That is the *tag
object*. The commit is `cf19179e…` (`git rev-parse 8.5.1^{commit}`). The factory
verifies HEAD, the tag and a clean tree before doing anything (`taskfactory/repo.py`).

## 3. Architecture

```mermaid
flowchart LR
  A[analyze<br/>AST API map] --> B[ideate<br/>model]
  B --> C{gates<br/>bug-fix / novelty / diversity}
  C -->|ordered ideas + backups| D[spec<br/>model]
  D --> E[critique<br/>2nd model]
  E -->|issues| D
  E --> F[implement<br/>model → edits → git diff]
  D --> G[tests<br/>model, blind to patch]
  F --> H{validate in Docker<br/>base vs patch ×3, --network none}
  G --> H
  H -->|fail| R[repair<br/>fix patch or tests vs instruction]
  R --> H
  H -->|ok| S[strengthen tests<br/>coverage-driven]
  S --> I[fairness review<br/>instruction justifies every assertion]
  I --> J[package<br/>Harbor task]
  J --> K[harbor lint + nop/oracle]
  K --> L[mutation testing]
  L --> M[cross-task matrix]
  M --> V[evaluate<br/>blind solve + coverage]
  V --> N[report]
```

| Stage | Module | AI? | What decides |
|---|---|---|---|
| Prepare | `repo.py`, `docker_env.py` | no | clone, pin, build image, base suite must be fully green |
| Analyze | `analyze.py` | no | AST map of public API + changelog (grounds ideation) |
| Ideate | `ideate.py` | yes | model proposes N ideas with kind, module and new public names |
| Gates | `ideate.py` | no | bug-fix filter; novelty grep at base **and** `origin/main` (code, docs, changelog); diversity ordering (distinct kind, then distinct module, Jaccard duplicate filter) |
| Spec + critique | `build.py` | yes (2 models) | the main model writes the instruction; a second, cheaper model lists ambiguities; up to 2 revisions |
| Implement | `build.py`, `patching.py` | yes | the model returns search/replace edits; `git diff` builds the patch; `py_compile`; edits to `tests/` are refused |
| Tests | `build.py` | yes | written **only from the instruction**, never from the patch |
| Validate | `validate.py` | no | Docker: tests must fail on base, pass with the patch in all 3 runs; no existing test may break; ≥ 4 fail-to-pass tests |
| Repair | `build.py` | yes | given the failures, decides whether the patch or the tests contradict the instruction; up to 3 rounds |
| Strengthen | `build.py`, `evaluate.py` | yes | coverage.py finds untested patch lines; added tests are kept only if they validate, lose nothing and raise coverage |
| Fairness | `build.py` | yes | every test assertion must be justified by the instruction; missing details are added to the instruction (tests unchanged) |
| Package | `package.py` | no | writes the Harbor layout and runs static checks |
| Harbor | `harbor_run.py` | no | the guide's exact commands; `harbor lint` |
| Mutation / matrix | `mutate.py` | no | deterministic fault injection; N×N patch-vs-tests matrix |
| Report | `report.py` | no | `validation/REPORT.md`, `summary.json`, `docs/TASKS.md` |

### Task package design (verified against Harbor 0.25.0)

* `environment/Dockerfile` fetches **upstream** click at the base commit (no local files
  are copied), installs it with `pytest==8.4.1`, and asserts `HEAD == base_commit` and a
  clean tree. `less` is installed because click's own pager tests need it.
* `solution/solve.sh` runs `git apply` on `solution/solution.patch`.
* `tests/test.sh` runs click's suite and the feature tests **offline**. A ~40-line pytest
  plugin (`tf_report.py`) records per-test outcomes, and `compute_reward.py` applies the
  guide's rule:
  any `pass_to_pass` test not passing → 0.0; otherwise the share of passing `fail_to_pass`
  tests. Missing tests count as failing. The result goes to `/logs/verifier/reward.txt`.
* **Separate verifier.** `verifier.environment_mode = "separate"`: tests run in a fresh
  container. A `[[verifier.collect]]` hook snapshots the agent's changes
  (`git diff --binary`, new files included) into `/logs/artifacts/agent.patch`, and
  `test.sh` applies it to a clean checkout. An agent therefore can't alter pytest,
  conftest files or site-packages to influence grading. Before grading, `test.sh` also reverts any agent change to click's
  existing tests and pytest configuration (`tests/`, `pyproject.toml`, `conftest.py`
  files, ...) and deletes new files outside `src/` and `docs/`, so a planted
  `conftest.py` or `pytest.py` can't influence the result. This was checked in the task
  image with crafted agent diffs: the oracle scores 1.0, the oracle plus a sabotaged
  click test still scores 1.0, and a broken `click.echo` hidden behind a planted
  `conftest.py`/`pytest.py` scores 0.0. A missing snapshot gives a null
  reward (environment fault) rather than a silent 0.
* `task.toml`: `[metadata].base_commit` (40 hex), `repo`, `repo_url`, `base_tag`,
  `license`, `task_kind`, counts. Harbor 0.25 rejects an unknown top-level `base_commit`
  key (`harbor lint`: `unknown-config-field`), so the hash lives in `[metadata]` and is
  repeated in a header comment.

## 4. Task variation strategy

Variation is enforced at three levels:

1. **By construction.** Every idea carries a behaviour category (`command_dispatch`,
   `parameter_validation`, `type_conversion`, `help_output`, `interactive_io`,
   `context_config`, `testing_utilities`) and a primary module. The selector takes an
   unseen category first, then an unseen module, and rejects near-duplicate summaries.
2. **By review.** The spec critic and the fairness review keep each instruction precise,
   so two tasks can't collapse into the same behaviour under different names.
3. **By measurement.** The **cross-task matrix** applies each task's reference patch
   and runs every other task's feature tests. Genuinely different tasks score 1.0 on the
   diagonal and 0.0 elsewhere. Renaming or rewording can't pass this check.

## 5. How reference answers and tests are kept honest

* **Independent derivation.** The patch and the tests come from separate model calls
  that share only the instruction. When they disagree, the repair step must say *which
  side contradicts the instruction*, and fixes that side.
* **Grounded review.** The spec critic and reviser see the same source as the spec
  writer and must check every claim about the current code against it. The existing
  click tests are treated as frozen: the spec may not require output that they compare
  exactly. If validation still shows the *instruction* contradicts the code or those
  tests, the repair step may correct the instruction (logged as `instruction_amended`
  and re-checked by the fairness pass). Both rules came from a real failure in run 2
  (see section 9).
* **Coverage-driven strengthening.** After a task validates, coverage.py finds the
  reference patch's added lines that no test executes. The test writer is shown those
  lines with the instruction and asked to test the *specified behaviour* behind them.
  The new file is kept only if it still validates (fails at base, passes with the
  patch 3×, no regressions), loses no fail-to-pass test, and raises coverage. This
  is the one step where the test writer sees part of the reference solution; the
  fairness review that follows and the blind-solve metric (section 10) guard against
  tests that only fit the reference.
* **Lists from execution.** `fail_to_pass` = feature tests that don't pass at base and
  pass with the patch in **all 3** runs. `pass_to_pass` = click tests that pass at base
  and in every patched run. The model never writes these lists.
* **Bug fixes are excluded** three times: the ideation rules, a keyword gate
  (`fix|bug|incorrect|crash|regression|broken`), and the critic's `is_bug_fix` verdict.
  Structurally, a feature test can only be fail-to-pass because the behaviour doesn't
  exist yet.
* **Novelty** is checked against the base commit *and* the newest upstream branch,
  including docs and changelog. The check is deliberately conservative: it rejected
  "command aliases" because click's docs describe a do-it-yourself alias recipe.
* **No network in tests.** `test.sh` installs nothing, `check_package` rejects any
  installer or downloader in it, and all factory validation uses `docker run --network
  none`. Harbor 0.25's Docker provider rejects `network_mode = "no-network"`, so we
  enforce this ourselves.
* **Leak check.** The instruction may not mention test names, `fail_to_pass`,
  `test_feature.py` or the patch.

## 6. Mutation testing

`taskfactory/mutate.py` injects one fault at a time into lines **added by the reference
patch**: comparison flips, `and`/`or`, boolean flips, `not` removal, `in`/`not in`,
removed `raise`, `return None`, integer +1, and altered message strings. Docstrings and
comments are never mutated (prose changes no behaviour, so no test could catch them; an
earlier version counted them and understated kill rates). Mutants that don't compile are
discarded. Up to 14 mutants per task, chosen deterministically (seeded) and spread across
operators.

A mutant is *killed* when the real grader would give it less than full reward:

* a fail-to-pass feature test stops passing (`feature_kill_rate` counts only these), or
* the tests hang (a 240 s limit; the Harbor verifier timeout would fail it too), or
* for a mutant the feature tests miss, an existing pass-to-pass click test breaks
  (any such break scores 0). This matters when a reference refactors existing code.

`kill_rate` is the grader's view; `feature_kill_rate` shows how much the new feature tests
catch on their own. Some mutants are *equivalent* (the behaviour doesn't change, e.g.
unreachable code), so a kill rate below 100% doesn't necessarily mean the tests are weak;
survivors are listed per task in `validation/<task>/mutation.json`.

## 7. Models and tools (declared as required by the guide)

| Use | Model / tool |
|---|---|
| Ideation, spec, implementation, tests, repair, fairness | **Claude Opus 5.5** (`claude-opus-5-5`), effort `high` |
| Spec critique | **Claude Haiku 5.5** (`claude-haiku-5-5`), effort `medium` |
| Model access | Headless **Claude Code CLI** (`claude -p --json-schema`, no tools, no settings, no MCP, empty working directory) on the developer's Claude plan. The Anthropic Python SDK backend (`anthropic-api`) is also implemented and selectable |
| Structured output | JSON Schema derived from Pydantic models, closed (`additionalProperties: false`), validated again on receipt; one automatic retry |
| Reproducibility | every response cached in `cache/llm/` keyed by (model, prompts, schema); `TF_LLM_MODE=replay` re-runs with no model access |
| Evaluation framework | Harbor 0.25.0 |
| Containers | Docker 29.6.1, `python:3.12-slim` task images |
| Development assistant | Claude Code was used to write the pipeline code |

**Why these models:** generating a patch needs whole-file context (click's `core.py` is
~3.5k lines), strong code reasoning, and reliable structured output. The critic only
reads an instruction and lists ambiguities, so a cheaper model does the job.

## 8. Results

*(Filled from the final run. See `validation/REPORT.md` for the full tables.)*

*In progress.* The first five tasks are fully validated; their results are in `validation/REPORT.md` and `validation/summary.json`. The extended set (`taskfactory extend`, run 7) is still being built and validated. This section is regenerated from `validation/summary.json` by `taskfactory report` when it finishes.

## 9. Failures found and how they were handled

All issues below were fixed **in the pipeline code**. No generated task file was
hand-edited (see `validation/manual_fixes.md`).

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| 1 | 24 click tests failed in Docker at the base commit | `python:3.12-slim` lacks `less`; `test_echo_via_pager` uses it | install `less` in the task image (environment only; the repo is untouched) |
| 2 | `harbor lint`: `unknown-config-field 'base_commit'` | Harbor 0.25 rejects unknown top-level keys | `[metadata].base_commit` + header comment |
| 3 | Harbor trial error: network policy can't change after start | `verifier.network_mode` differs from the agent environment | removed; offline-ness enforced by our own `--network none` validation |
| 4 | Harbor: `network_mode='no-network' is not supported by EnvironmentType.DOCKER` | provider limitation | same as 3 |
| 5 | First full run: ideation failed schema validation (missing `title`) | our strict-schema converter dropped *fields* named `title` along with schema annotations | converter fixed; regression test added (`tests/test_factory_units.py`) |
| 6 | No Anthropic API key available | the team has a Claude plan, not Console API access | added the `claude-code` backend (headless CLI, same schemas) |
| 7 | Run 2, task 1: a feature test failed with the reference patch | the critic, without source, guessed that `help` is not a `Parameter` argument; the reviser, also without source, wrote that into the instruction | critic and reviser now receive the source and must verify claims against it |
| 8 | Run 2, task 1: 7 existing tests broke (`tests/test_info_dict.py`) | the instruction required a new `to_info_dict()` key, which existing tests compare exactly; repair could not change the instruction | frozen-test rule in all spec prompts; repair may correct the instruction |
| 9 | Review of `test.sh` during debugging | agent diffs could change click's tests/pytest config or plant a root `conftest.py`/`pytest.py` | revert before grading; verified with crafted diffs |

*In progress.* Dropped ideas and builds are logged in `work/runs/<run>/selection.json`; this section is regenerated by `taskfactory report` at the end of the run.

## 10. Evaluation metrics and quality score

Beyond the guide's nop/oracle matrix, `python -m taskfactory evaluate`
(`taskfactory/evaluate.py`) measures every finished task:

| Metric | Question | Method |
|---|---|---|
| **Blind solve, strong** | Is the instruction alone enough, and are the tests free of bias towards the reference implementation? | Claude Opus 5.5 implements the task from `instruction.md` plus the repository source (files named in the instruction, the feature's main module, `__init__.py`). No reference patch, no tests, no test feedback: one submission (pass@1). Edits whose search text doesn't match are retried with that format error only. Graded by the task's own `compute_reward.py` with the full click suite in the task image. |
| **Blind solve, weak** | Does the task separate stronger solvers from weaker ones? | The same, with Claude Haiku 5.5 |
| **Measured difficulty** | | strong < 1.0 → hard; strong = 1.0 and weak < 1.0 → medium; both 1.0 → easy |
| **Patch coverage** | Do the hidden tests exercise the whole feature? | coverage.py (in an image derived from the task image, offline) records which of the reference patch's added executable lines the feature tests run; uncovered lines are listed |
| **Instruction size** | Realistic or over-specified? | words and numbered requirements |

Results are in `validation/<task>/evaluation.json` and in the "Evaluation metrics" table of
`validation/REPORT.md`. The blind solvers are the same model family as the generator,
so a strong solve is evidence the instruction suffices, not proof that an unrelated agent
finds the task easy.

The **quality score** (0–100, `report.py`) combines: Harbor matrix correct (15), grader
audit (10), mutation kill rate (15), patch coverage (10), strong blind solve (15),
strong-minus-weak blind solve (5), distinctness from other tasks (10), test count up to 8
(5), fairness review (10) and reference maintainability (5). Novelty and bug-fix exclusion
are gates every shipped task has passed, so they're reported but not scored. The score is a
**triage aid, not ground truth**: it can't judge how realistic a feature is or how natural
its instruction reads. Human review of `docs/TASKS.md` remains the real quality bar.

## 11. Known weaknesses of agent benchmarks, and how this factory addresses them

| Weakness | What we do | Evidence |
|---|---|---|
| **Narrow focus**: correct but unmaintainable code scores full marks | Every verifier also measures the solution with click's **own** tooling (ruff 0.15.9 and mypy 1.20.0 --strict, as pinned in click's repo, plus radon complexity): new lint violations, new type errors, functions pushed above complexity 10. Reported in `/logs/verifier/metrics.json` next to the reward, never mixed into it (the guide fixes the reward rule). Our own reference solutions go through the same check, and a **polish** step refactors them when they introduce problems (kept only if all tests still pass 3x and the score improves). | Verified with a correct-but-messy solution: reward 1.0, maintainability 0.6 (2 lint, 1 type error, complexity 15). Task 1's reference went from 0.8 to 1.0 after polishing. |
| **Lack of standardization**: benchmark bugs inflate accuracy | One reward script and one verifier template for every task; reproducible image: base image pinned by digest, every Python package at an exact version installed with `--no-deps` (`templates/requirements.lock`; same package set and the same click suite result, 2434 passed, as before pinning), Dockerfile hash in the image tag and in the release manifest; grading is deterministic and offline. The verifier itself is **attacked** for every task (`taskfactory audit`): nop, oracle x3, a sabotaged click test, planted `conftest.py`/`pytest.py`, an in-process pytest attack, an obfuscated version of it, and correct-but-messy code. | While building the audit we found a real hole: a solution that implements nothing but rewrites pytest's results from inside `click/__init__.py` scored **1.0**. Fixed with two independent defences: a static scan for test-runner internals and hidden **canary tests** (random names, must fail). Each defence was verified alone (the obfuscated attack evades the scan and is caught by a canary). `validation/<task>/audit.json`. |
| **High cost and complexity** | Grading uses **no model judge**: pytest only, seconds per run, $0 in model fees. Models are used only to *generate* tasks; every generation call's tokens, time and cost are recorded per task, and the whole pipeline replays from cache for free. | "Cost" table in `validation/REPORT.md`; `work/runs/<run>/builds/<task>/cost.json`. |
| **Missing trajectory analysis** | (1) **Per-requirement diagnostics**: each feature test is mapped to the instruction's requirements (`tests/requirements.json`, checked against the real test functions), so a reward of 0.8 says *which* requirements were missed. (2) `taskfactory agents` runs Harbor's `claude-code` agent and analyses its ATIF trajectory: tool calls by kind, exploration before the first edit, whether it ran the tests and whether the last run passed, repeated commands, errors seen, and edits to test files. | Analyzer tested against Harbor's own ATIF model (`tests/test_factory_units.py`). Agent results appear in the report when the agent run has been done (needs a Claude-plan token, see README). |
| **Subjectivity and bias** | Ground truth is executable: tests derived from the instruction, fail/pass lists from real runs, and no model judge in grading. Bias towards one implementation is measured: independent blind solutions must pass, and we report how *different* their code is from the reference (implementation distance). The fairness review (generation only) checks every assertion is justified by the instruction. | `implementation_distance` and blind-solve rewards per task in `validation/REPORT.md`. |

### Agent evaluation: trajectory, not just the final diff

`taskfactory agents` runs a real agent (Harbor's `claude-code`) on every task, with `--attempts k`,
and `taskfactory/trajectory.py` evaluates each run from its ATIF trajectory, Harbor's standard
record of every step, tool call and tool result:

| Agent-evaluation dimension | Metric in this factory |
|---|---|
| Full execution trajectory (plan, tools, state) | plan stated before the first action, and steps with recorded reasoning; every tool call by kind and name; final workspace state from the verifier (files changed, and files the grader had to remove) |
| Task Success Rate, Tool Call Accuracy | **TSR** = share of attempts with reward 1.0, plus mean reward; **tool-call accuracy** = share of calls that didn't fail, using Harbor's `is_error` flag on the tool result; failed edits counted separately |
| Dynamic, non-deterministic environments | **pass@k** (solved by any of k attempts), **pass^k** (solved by every attempt, i.e. reliability), and reward spread across attempts. The grader itself is shown to be deterministic (oracle ×3 in the grader audit), so variation comes from the agent, not the benchmark. |
| Action correctness, planning, error handling | **read-before-edit** (share of modified files the agent had looked at first); steps of exploration before the first edit; redundant re-reads; **error-recovery rate** (errors followed by a successful retry or a passing test run); whether the last test run passed before submitting |
| Wrong tool use, infinite loops, side effects | shell used to edit files when edit tools exist; **longest streak of identical consecutive calls**, and commands repeated 3+ times; **side effects**: destructive commands (`rm -rf`, `git reset --hard`, ...), network or package installs, edits outside the repository, edits to tests or pytest config, files the grader had to revert |

Beyond those rows, three metrics from NVIDIA's agent-evaluation guidance
("Mastering Agentic Techniques: AI Agent Evaluation") are computed for every agent run:

| Metric | Definition here |
|---|---|
| Trajectory efficiency | mean steps, tool calls, tokens, seconds and cost of *successful* trials, plus tokens and dollars **spent per success** (failed attempts included, i.e. what one solved task really costs) |
| Failure-mode distribution | every trial below 1.0 gets one category: **plan** (ran normally, but the solution was wrong or incomplete: broke existing tests, missed requirements, never tested), **tool** (tool errors it never recovered from, or a loop), **environment** (harness, container or agent process failed: exception, no reward, empty trajectory), **integrity** (tampering detected, test files or pytest config edited, files the grader had to remove) |
| Budget compliance | share of trials within every per-trial limit (tool calls, tokens, seconds, USD; defaults 100 / 2M / 1800 s / $3, set in `config/factory.toml` `[agents.budgets]`), and share **solved within budget** |

The metrics are tested on two synthetic trajectories, one well-behaved and one misbehaving, both
validated against Harbor's own ATIF model, on one example of each failure mode with budget limits, plus the TSR/pass@k arithmetic
(`tests/test_factory_units.py`). Running the agent needs a Claude-plan token
(`claude setup-token`) or an API key. Until that run has been done, the agent tables in
`validation/REPORT.md` stay empty, and no agent numbers are claimed here.

### Fair for every model: difficulty ladder, equal conditions, bias checks

The goal is that any agent, weak or strong, from any provider, plugged in at any time with no
special preparation, gets a correct and comparable score. Five mechanisms make that hold:

1. **Difficulty ladder (generation time).** Every task is probed with 3 independent blind solves
   by the weak model (`claude-haiku-5-5`), then 3 by the strong one (`claude-opus-5-5`), graded by
   the task's own tests. A model "solves" a task when the majority of its graded attempts reach
   reward 1.0, so one lucky or unlucky sample cannot decide the label (with single attempts we saw
   the same task score 0.94 and 1.0 for the weak model). Attempts whose edits never applied, or that
   hit a model error, are tooling failures and are not counted as evidence. easy = the weak model
   solves it; medium = only the strong one does; hard = the strong model's graded attempts mostly
   fail (the validated reference proves it is solvable). The final evaluation re-measures the
   shipped task the same way, and that verdict is the level the leaderboard uses. A run keeps at most
   `max_easy_tasks` easy tasks (default 1). Any other task the weak model solves is **hardened**:
   the main model extends the feature with explicit new requirements (interactions with defaults,
   environment variables, `multiple=True`, prompts, help rendering, precise edge cases and error
   messages), seeing the weak model's passing patch as the example of "too easy". The hardened
   task then goes through the same critic review, blind test writing, Docker validation, polish,
   strengthening and fairness pass. A hardening round that fails validation is discarded and the
   previous valid task is kept. The result is a ladder: weak agents get signal on the easy end
   instead of zero everywhere, and strong agents are separated on the hard end instead of all
   scoring 1.0.

   **Targeted growth (`taskfactory extend`).** The first five tasks measured 4 easy and 1 medium
   on the finished packages: hardening that only reacts to the weak model cannot produce hard
   tasks. `extend` grows the set toward target counts per level (`[difficulty].targets`, e.g.
   3 easy, 4 medium, 5 hard) while keeping every existing task unchanged. Each new task gets the
   scarcest level as its goal; ideas come from a separate prompt for demanding, cross-cutting
   features (Context inheritance, parameter-processing order, chained groups, completion, help
   rendering) away from the areas already covered; and hardening continues past the weak model
   until the strong model fails too, using whichever passing blind patch shows what was too easy
   (at most `harden_rounds_target` rounds). The label is always the measurement: a task built
   for "hard" that the strong model still solves ships as medium.
2. **Hard means deeper, never vaguer, and this is checked on the failures themselves.** The
   hardening prompt forbids hidden requirements and trick wording: every new requirement must be
   explicit and testable, with exact strings. The critic then looks for ambiguities, and the
   fairness pass checks that the tests require nothing the instruction doesn't say. After the
   final evaluation, the **failure traceability check** (`taskfactory/fairness_check.py`) looks at
   what actually went wrong: every feature test that a graded blind attempt failed must map to a
   numbered requirement of the instruction, and the exact messages those tests assert are looked
   up in the instruction. A task whose failures do not trace back to the instruction is
   quarantined from the release. Difficulty comes from the feature, not from guessing.
3. **Equal conditions, enforced.** All agents get the same task files, the same `instruction.md`
   and nothing else, the same attempts, budgets and verifier. Per-agent attempts are refused.
   Each result stores a fingerprint of its conditions (hash of every task file, Harbor version,
   attempts, budgets). The leaderboard ranks only agents whose fingerprints match, and lists the
   rest as "not comparable".
4. **No judge to be biased.** Rewards come only from executing tests in Docker. No model grades
   any agent, so there is no judge-model preference, position bias or verbosity bias. Tests
   accept any correct implementation: blind solves pass with code different from the reference
   (implementation distance), and mutation testing shows the tests check behaviour.
5. **Disclosed generator bias.** One model family wrote the tasks. The leaderboard marks agents
   of that family and, when agents from other families are present, reports the mean-reward gap.
   The bias is measured and disclosed, not assumed away.

The leaderboard also reports each agent's score per difficulty level and flags tasks on which
every agent scores the same (they carry no ranking information).

### Comparing many agents: the leaderboard

`taskfactory agents` runs every agent listed in `config/agents.toml` through Harbor on every task,
k attempts each, in parallel. An agent can be a Harbor built-in (claude-code, codex, aider,
gemini-cli, ...), the user's own agent class (`package.module:Class`; `example_agents/explorer.py`
is a working example that writes an ATIF trajectory), or an ACP agent. `taskfactory/leaderboard.py`
then turns the trials into `validation/LEADERBOARD.md`:

* **Ranking with uncertainty.** Agents are ordered by mean reward, then TSR, then cost per
  success. Each gets a 95% bootstrap confidence interval that resamples tasks (seeded, so it is
  reproducible). Agents are grouped into **tiers**: a new tier starts only when an agent's interval
  lies entirely below the current tier leader's. With few tasks, many agents share a tier, and the
  report says so rather than claiming a winner (it asks for at least 20 tasks to separate agents).
* **Calibration.** Harbor's `nop` (floor) and `oracle` (ceiling) agents run as baselines. The
  leaderboard checks that nop scores 0 and oracle scores 1 on every task, so a broken task or
  grader shows up before any agent is compared.
* **Per agent:** TSR, pass@k, pass^k, requirements met, maintainability of solved attempts,
  integrity violations, cost and tokens per success, budget compliance, tool-call accuracy, error
  recovery, loops, risky side effects, and the failure-mode distribution.
* **Per task:** how many agents solve it. A task every agent solves (or none does) does not
  discriminate.
* **Credentials** stay in the environment or `.env`. An agent whose credentials are missing is
  listed as skipped, never scored as a failure.

Verified end to end on the first five tasks (run 6): the nop and oracle baselines ran through Harbor and scored
0.0 and 1.0 on every task (calibration True). The example custom agent ran 2 attempts per task
through Harbor via its import path; its trajectories were analysed (tool-call accuracy 1.0), and
all 10 attempts were classified as plan failures (no edits), as designed. Unit tests cover roster
parsing and validation, credential checks, the Harbor command, the bootstrap interval, ranking,
tiers and calibration.

What remains hard: code under test runs inside the test process, so a determined
attacker can always try something new. The canaries and the static scan raise the
cost of cheating a lot and make blanket result-faking detectable, but they aren't
a sandbox.

## 12. Limitations and assumptions

* **One repository.** Python-specific pieces (AST analysis, `py_compile`, pytest plugin)
  would need equivalents for zod (TypeScript/vitest) or jsoncpp (C++/ctest). The stage
  structure, gates, Harbor packaging and reward rule carry over.
* **Model dependence.** Ideas and tests reflect the model's view of a "realistic" click
  feature. The novelty grep can miss a feature implemented under different names, and
  can reject ideas whose names merely appear in docs (as with command aliases).
* **Equivalent mutants** cap the achievable kill rate. We report survivors rather than
  tuning tests to kill them.
* **Difficulty is calibrated with blind model solves, not with full agents.** The solvers
  write one implementation from the instruction and source; they don't explore the
  repository or run tests the way an agent in Harbor does. A Harbor run with a real agent
  (e.g. `harbor run -a claude-code`) would complete the picture.
* **Network isolation** of the Harbor verifier relies on the task design (nothing is
  downloaded), because Harbor's Docker provider can't disable networking.
* **Judge environment.** Harbor needs a Docker daemon. `scripts/judge_run.sh` runs the
  factory in a container using the host daemon, with the project mounted at the same path.
