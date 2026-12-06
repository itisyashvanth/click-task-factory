# SnypScore

**Benchmark tasks for AI coding agents, generated from real code and proven by execution.**
Innodata AI Hackathon, Track 1.

Team: Makkena Venkat Praheesh · N. Sanjana Reddy · Namitesh Naidu · Sai Yashvanth Kanakam

SnypScore reads a real open-source project, **pallets/click** at release **8.5.1**
(commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`), and produces ready-to-run
**Harbor 0.25.x** feature-development tasks. No task is written by hand, and no task ships
until running code has proven it sound.

## Why we built it

Coding agents are judged by benchmark tasks, and the score is only as good as the tasks.
A useful task needs a realistic request, a reference solution, and tests that are both
**correct** (they pass with a right answer and fail without one) and **fair** (they check
only what the request says).

* **Good tasks are scarce.** Writing one by hand takes an expert hours, so benchmarks stay
  small, go stale, and leak into training data until the scores stop meaning much.
* **Feature work is the hardest to source.** Most real development is adding new behaviour,
  but unlike bug fixes there is no issue or commit history to mine for it.
* **Generated tasks can't be trusted as they are.** Asking a language model to write tasks
  is fast, but a generated task can go wrong in five ways, and any one of them makes the
  score meaningless:

| A generated task can be... | ...so the score means nothing because | How SnypScore catches it |
|---|---|---|
| **Broken**: the reference doesn't pass, or the tests pass without any change | the task measures nothing | Docker runs: tests must fail on the original code, pass with the reference 3 times out of 3, and keep all 2,434 existing click tests passing; Harbor nop = 0.0, oracle = 1.0 |
| **Unfair**: tests demand details the instruction never states | agents fail for guessing wrong, not for coding wrong | tests are written without seeing the reference; a fairness review; every test a blind solver fails must map to a numbered requirement, or the task is quarantined |
| **Weak**: tests miss wrong implementations | agents pass without solving it | mutation testing: small bugs are planted in the reference and the tests must catch them; a cross-task matrix |
| **Gameable**: the grader can be tricked | a cheating agent scores 1.0 | a 9-check grader audit on every task (sabotaged tests, planted `conftest.py`, an in-process pytest attack), hidden canary tests, and `taskfactory verify` |
| **Uncalibrated**: everything trivially easy or impossible | the benchmark can't separate weak and strong agents | measured difficulty: 3 blind attempts each by a weak and a strong model |

**The reason behind SnypScore:** let a model do the fast part, proposing features, writing
instructions, solutions and tests, and let execution decide what ships. Every model
response is cached, so anyone can replay and audit the whole run.

## How it works, with a real case

Here is one task SnypScore built, **"deprecated option names"**, followed from start to finish.

**1. Pick real code.** The pipeline clones click at the pinned commit and runs its own test
suite in Docker. Those 2,434 existing tests become the safety net: no task may break them.

**2. Propose a feature.** Claude Opus 5.5 reads click's source and proposes new features. Ideas click
already has are thrown out (for example *command aliases* was rejected for that reason).
This one survived: let an option keep accepting old spellings such as `--old-name` while
warning that they are deprecated, and hide them from help, completion and "Did you mean"
suggestions.

**3. Write and review the instructions.** The model writes `instruction.md`, the only file
an agent will ever see, plus a numbered list of 30 requirements. Claude Haiku 5.5, as a second model, reviews
the instructions for anything vague or missing before tests are written.

**4. Build the answer key.** Claude Opus 5.5 implements the feature in `src/click/core.py` and
`src/click/parser.py`. The change is applied as search/replace edits and saved with
`git diff` as `solution.patch`, never typed as a diff.

**5. Write hidden tests, blind.** A separate Claude Opus 5.5 call writes `test_feature.py`
from the instructions alone, without ever seeing the answer key: 17 tests, each mapped to the
requirements it checks.

**6. Let Docker decide.** In a network-isolated container:

* all 17 tests **fail** on the original click and **pass** with the answer key, 3 runs out of 3;
* all 2,434 existing click tests still pass.

Then mutation testing, the fairness review and the 9-check grader audit run on it. A task
that fails any check is repaired or dropped; it never ships.

**7. Measure the difficulty.** A weak model (Claude Haiku 5.5) and a strong model (Claude Opus 5.5)
each try the task 3 times from the instructions alone. The weak model solved about 6% of the tests; the strong model didn't
solve it reliably. The rule is: the weak model solves it, **easy**; only the strong one,
**medium**; neither, **hard**. So this task is labelled **hard**.

**8. Package it.** The result is a standard Harbor task:

```
deprecated-option-names/
├── instruction.md          what the agent sees
├── task.toml               metadata, pinned commit, difficulty
├── environment/Dockerfile  pinned image with click at the base commit
├── solution/solve.sh       applies the answer key (solution.patch)
└── tests/test.sh           the grader: hidden tests + click's existing tests
```

**How an agent is scored on it.** The agent reads `instruction.md` and edits click inside
Docker. Its changes are captured as a diff and graded in a fresh container. The score is the
share of the 17 hidden tests it passes, from 0 to 1. If it breaks any existing click test,
or tampers with the grader (a hidden canary test passes, or test-runner internals are
touched), it scores 0.

The whole pipeline:

```
analyze ─► ideate ─► gates ─► spec ─► critique ─► implement ─┐
 (AST)     (model)  (bug-fix,  (model)  (model)     (model,    │
                     novelty,                        git diff) │
                     diversity)                                ▼
report ◄─ matrix ◄─ mutation ◄─ harbor nop/oracle ◄─ package ◄─ fairness ◄─ validate/repair ◄─ tests
                                                                 (model)     (Docker, --network none)  (model, blind to patch)
```

## Tech stack

| Part | What we use |
|---|---|
| Language | Python 3.13 for the pipeline; tasks run on `python:3.12-slim` |
| Isolation | Docker, with pinned image digests and no network during grading |
| Task format | Harbor 0.25 |
| Testing | pytest, mutation testing, coverage |
| Solutions | git: reference solutions are real `git diff` patches |
| Structured model output | Pydantic schemas validate every model response |
| Models | Claude Opus 5.5 (ideas, instructions, answer keys, tests, repair, fairness review; strong blind solver) and Claude Haiku 5.5 (instruction review; weak blind solver), called through the headless Claude Code CLI or the Anthropic SDK; every response cached for replay |
| Development assistant | Claude Code helped write the pipeline code |
| Demo video | Remotion (React/TypeScript) and Kokoro text-to-speech |

## For judges: where everything is

| Required deliverable | Where |
|---|---|
| 1. Runnable source code | [`taskfactory/`](taskfactory/), run with `make factory` (see [Run](#run)) |
| 2. Sample task packages (count and difficulty in Results below) | [`tasks/click-8.5.1/`](tasks/click-8.5.1/), compared side by side in [`docs/TASKS.md`](docs/TASKS.md) |
| 3. Validation evidence | [`validation/REPORT.md`](validation/REPORT.md): Harbor nop/oracle, lint, mutation testing, cross-task matrix. Raw Harbor logs are in `validation/harbor_jobs/`; failures and fixes are in [`validation/manual_fixes.md`](validation/manual_fixes.md) |
| 4. Technical explanation | [`docs/TECHNICAL_REPORT.md`](docs/TECHNICAL_REPORT.md) (design, models used, limitations), [`docs/REQUIREMENTS_TRACE.md`](docs/REQUIREMENTS_TRACE.md) (each guide requirement → evidence) |
| 5. Demo video | [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) |
| Benchmark use | [`docs/EVAL_PROTOCOL.md`](docs/EVAL_PROTOCOL.md) (fixed procedure, what makes a result valid), [`docs/DATASET_CARD.md`](docs/DATASET_CARD.md) |

**Results:** in progress: the first 5 tasks are fully validated (see [`validation/REPORT.md`](validation/REPORT.md)); the extended set is still being built and validated, and this line is regenerated from the evidence when it finishes.

**Check it yourself with only Docker installed** (no model access needed):

```bash
scripts/judge_run.sh validate   # re-runs harbor lint + nop/oracle, mutation, matrix, report on the shipped tasks
scripts/judge_run.sh replay     # re-runs the whole pipeline from the committed model responses (cache/llm/)
```

```
analyze ─► ideate ─► gates ─► spec ─► critique ─► implement ─┐
 (AST)     (model)  (bug-fix,  (model)  (model)     (model,    │
                     novelty,                        git diff) │
                     diversity)                                ▼
report ◄─ matrix ◄─ mutation ◄─ harbor nop/oracle ◄─ package ◄─ fairness ◄─ validate/repair ◄─ tests
                                                                 (model)     (Docker, --network none)  (model, blind to patch)
```

* The model **proposes**; deterministic code and Docker **decide** what ships.
* Reference patches are built by `git diff` from search/replace edits, never typed as diffs.
* Feature tests are written from the instruction **without seeing the patch**.
* `fail_to_pass.json` / `pass_to_pass.json` come from **real test runs** (3 repeats), not from the model.
* Every task is checked with the guide's exact Harbor commands, mutation testing, and a cross-task matrix that proves the tasks are behaviourally distinct.

## Requirements

| Tool | Version used |
|---|---|
| Docker (daemon running) | 29.6.1 |
| Python | 3.13 (pipeline), tasks use `python:3.12-slim` |
| Harbor | 0.25.0 (`pip install "harbor==0.25.*"`) |
| git | any recent |
| Model access | **either** the Claude Code CLI signed in to a Claude plan (default), **or** an Anthropic API key, **or** nothing at all (replay mode, from the committed cache) |

## Setup

```bash
git clone https://github.com/itisyashvanth/snypscore.git
cd snypscore
make setup          # creates .venv and installs requirements.txt
cp .env.example .env
make doctor         # checks Docker, Harbor 0.25, git, model backend
make test           # unit tests of the factory itself
```

## Run

```bash
make factory        # full pipeline: prepare -> generate -> harbor -> mutation -> matrix -> audit -> evaluate -> report
make validate       # re-check the shipped tasks only (no generation)
make replay         # full pipeline from cached model responses: no credentials needed
```

Stages: `python -m taskfactory <command>`

| Command | What it does |
|---|---|
| `doctor` | checks Docker, Harbor 0.25, git, model backend |
| `prepare` | clones click at the pinned commit, builds the task image, runs click's suite in Docker |
| `generate` | ideate → gates → spec → critique → implement → tests → validate/repair → polish reference → strengthen tests → fact-check → fairness → requirement map → package |
| `extend` | grows an existing task set toward the difficulty targets in `[difficulty].targets` (demanding ideas, hardening toward a goal level, measured labels): `extend --run-id run7 --base-runs run6 --add 7` |
| `package` | re-renders the task packages from a run's saved build outputs, including the runs it extends (no model calls) |
| `harbor` | the guide's exact nop/oracle commands for every task |
| `mutate`, `matrix` | mutation testing; cross-task matrix |
| `audit` | attacks every task's verifier with adversarial solutions (nop, oracle ×3, sabotaged tests, planted files, in-process pytest attacks, messy-but-correct code) |
| `evaluate` | blind solves (strong/weak model, 3 attempts each), patch coverage, maintainability, implementation distance, failure traceability |
| `agents` | runs every agent in `config/agents.toml` through Harbor, analyses their trajectories, and ranks them (see below) |
| `leaderboard` | rebuilds `validation/LEADERBOARD.md` from saved agent results |
| `verify <job>` | re-grades a submitted Harbor run from scratch: task checksums, the agent's own diff re-graded offline, claimed vs re-graded reward |
| `release` | versioned public release with a checksum and environment manifest; hidden-split and quarantined (untraceable) tasks are withheld |
| `report` | `validation/REPORT.md`, `validation/summary.json`, `docs/TASKS.md` |
| `review-kit` | `docs/REVIEW_KIT.md`: one checklist per task for a human reviewer (requirements, test → requirement map, pre-flagged strings); verdicts in `validation/human_review.json` appear in the report |
| `run` / `validate` | everything / everything except generation |

### Evaluate and rank your own agents

List the agents in [`config/agents.toml`](config/agents.toml), as many as you have. Each one is a
Harbor built-in (`claude-code`, `codex`, `aider`, `gemini-cli`, `goose`, `openhands`, ...), your own
agent class as an import path (`my_agents.reviewer:ReviewerAgent`; a working example is in
[`example_agents/explorer.py`](example_agents/explorer.py)), or an ACP agent (`acp:<agent>`).

```bash
python -m taskfactory agents                         # every agent in the roster, 3 attempts per task
python -m taskfactory agents --only codex,aider      # a subset
python -m taskfactory leaderboard                    # rebuild the leaderboard from saved results
```

The result is [`validation/LEADERBOARD.md`](validation/LEADERBOARD.md): agents ranked by mean reward
with 95% confidence intervals, grouped into tiers that can't be told apart with this many tasks.
Each agent gets TSR, pass@k and pass^k, requirements met, maintainability, integrity violations,
cost per solved task, budget compliance, trajectory metrics, failure modes and per-task results.
Harbor's `nop` and `oracle` agents run as floor and ceiling baselines, to check the scale is
calibrated.

**Fair to every model.** The tasks form a measured difficulty ladder (easy / medium / hard, from
3 independent blind solves each by a weak and a strong model, majority verdict; tasks the weak model finds trivial are automatically
hardened with explicit extra requirements). Every agent runs under identical, fingerprinted
conditions, scoring is executed tests only (no model judges any agent), and the leaderboard shows
each agent's score per difficulty level and flags agents from the same model family as the task
generator. See "Fair for every model" in the technical report.

Credentials come from `.env` or the environment, never from the roster or the command line. On a
Claude plan, create a token with `claude setup-token` and add it to `.env` yourself as
`CLAUDE_CODE_OAUTH_TOKEN=...` (`ANTHROPIC_API_KEY` works too). An agent whose credentials are
missing is listed as skipped, not scored as a failure. To evaluate agents on **your own codebase**,
point `config/factory.toml` `[repo]` at it and run `make factory` first.

**What each verifier reports.** `reward.txt` is the guide's reward and nothing else. Next to it,
`metrics.json` gives which requirements were met, the maintainability of the solution (click's own
ruff and mypy configuration plus radon complexity), and whether tampering was detected
(hidden canary tests and a scan for test-runner internals).

Validate one task by hand, exactly as the guide specifies:

```bash
harbor run -p tasks/click-8.5.1/<task> -a nop    -k 1 -o /tmp/out --no-delete -y   # expect 0.0
harbor run -p tasks/click-8.5.1/<task> -a oracle -k 1 -o /tmp/out --no-delete -y   # expect 1.0
```

### Model backends

Set in `config/factory.toml` (`[models].backend`) or with `TF_LLM_BACKEND`:

* `claude-code` (default): headless `claude -p --json-schema …` with no tools, no settings and no MCP, run in an empty directory. Uses the Claude Code login.
* `anthropic-api`: the official `anthropic` Python SDK with `ANTHROPIC_API_KEY`.

Both send the same prompts and JSON schema, and both results are validated against the same Pydantic models. Every response is cached in `cache/llm/`. `TF_LLM_MODE=replay` re-runs the pipeline from that cache without contacting any model.

## Layout

```
config/factory.toml        repo, base commit, models, limits
taskfactory/               the pipeline (see docs/TECHNICAL_REPORT.md)
  templates/               Dockerfile, test.sh, compute_reward.py, tf_report.py, solve.sh
tasks/click-8.5.1/<task>/  generated Harbor task packages
validation/                evidence: Harbor jobs, mutation, matrix, REPORT.md, summary.json
work/runs/<run-id>/        per-run logs: ideas, selection decisions, build attempts, model usage
cache/llm/                 recorded model responses (for replay)
docs/                      requirements trace, technical report, demo script
```

## Task package format (Harbor 0.25.x)

```
<task>/
├── instruction.md            the only file the evaluated agent sees
├── task.toml                 [metadata] repo, base_commit (40-char), license, ...
├── environment/Dockerfile    clones upstream click at base_commit, installs it + pytest
├── solution/
│   ├── solution.patch        reference implementation (git diff)
│   └── solve.sh              oracle: git apply solution.patch
└── tests/
    ├── test.sh               verifier entry point (offline)
    ├── test_feature.py       new feature tests
    ├── fail_to_pass.json     feature test ids (fail on base, pass with solution)
    ├── pass_to_pass.json     existing click test ids that must keep passing
    ├── compute_reward.py     the guide's reward rule -> /logs/verifier/reward.txt
    ├── tf_report.py          tiny pytest plugin recording per-test outcomes
    └── pytest.ini
```

The verifier runs in a **separate** fresh container. A collect hook captures the
agent's changes as a git diff, and `test.sh` applies it to a clean checkout, so an
agent can't tamper with the grading environment.
