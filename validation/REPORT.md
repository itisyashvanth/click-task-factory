# Validation report: pallets/click @ 8.5.1

Base commit: `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`  
Base suite in Docker: {'passed': 2434, 'xfailed': 1, 'skipped': 24}

## Tasks

| Task | Kind | Module | +/- lines | F2P | P2P | Harbor (agent: reward) | Lint | Mutants killed | Max overlap | Score |
|---|---|---|---|---|---|---|---|---|---|---|
| `byte-size-type` | type_conversion | src/click/types.py | +167/-0 | 16 | 2434 | nop: 0.0, oracle: 1.0 | ok | 13/13 (feature tests alone 100%) | 0.0 | 94.5 |
| `option-abbreviation` | command_dispatch | src/click/parser.py | +84/-1 | 16 | 2434 | nop: 0.0, oracle: 1.0 | ok | 10/10 (feature tests alone 100%) | 0.0 | 95.0 |
| `option-conflicts-with` | parameter_validation | src/click/core.py | +197/-2 | 16 | 2434 | nop: 0.0, oracle: 1.0 | ok | 11/12 (feature tests alone 92%) | 0.0 | 93.7 |
| `prompt-max-attempts` | interactive_io | src/click/termui.py | +226/-27 | 19 | 2434 | nop: 0.0, oracle: 1.0 | ok | 13/14 (feature tests alone 93%) | 0.0 | 93.9 |
| `result-assert-exit-code` | testing_utilities | src/click/testing.py | +194/-0 | 14 | 2434 | nop: 0.0, oracle: 1.0 | ok | 12/12 (feature tests alone 100%) | 0.0 | 95.0 |

## Evaluation metrics

Blind solve = an implementation written from `instruction.md` and the repository source only (no reference patch, no tests, no test feedback), graded with the task's own reward rule. Coverage = share of the reference patch's added executable lines that the feature tests execute. Failures traced = every feature test a graded blind attempt failed maps to a numbered requirement of the instruction (`taskfactory/fairness_check.py`); a task that fails this is quarantined from the release, so difficulty never comes from unstated requirements.

| Task | Blind solve: strong | Blind solve: weak | Measured difficulty | Failures traced | Patch coverage | Instruction words |
|---|---|---|---|---|---|---|
| `byte-size-type` | 1.00 | 1.00 | easy (majority of 3 attempts) | not run | 100% | 2735 |
| `option-abbreviation` | 1.00 | 1.00 | easy (majority of 3 attempts) | not run | 100% | 2112 |
| `option-conflicts-with` | 1.00 | 0.96 | medium (majority of 3 attempts) | not run | 95% | 3426 |
| `prompt-max-attempts` | 1.00 | 1.00 | easy (majority of 3 attempts) | not run | 100% | 5290 |
| `result-assert-exit-code` | 1.00 | 1.00 | easy (majority of 3 attempts) | not run | 100% | 4342 |

## Grader audit and maintainability

Grader audit = adversarial agent diffs run through each task's real `test.sh` (nop, oracle x3, sabotaged click test, planted conftest/pytest.py, in-process and obfuscated pytest attacks, correct-but-messy code). Maintainability = click's own ruff + mypy --strict config plus radon complexity, for changes a solution introduces (1.0 = no new issues; reported, never part of the reward). Implementation distance = how different the blind solution's code is from the reference (0 same, 1 unrelated).

| Task | Grader audit | Deterministic | Reference maintainability | Blind strong: distance / maintainability | Blind weak maintainability |
|---|---|---|---|---|---|
| `byte-size-type` | 9/9 | True | 0.90 (max cc 9) | 0.30 / 1.00 | 0.90 |
| `option-abbreviation` | 9/9 | True | 1.00 (max cc 28) | 0.81 / 0.80 | 0.90 |
| `option-conflicts-with` | 9/9 | True | 1.00 (max cc 12) | 0.74 / 0.70 | 0.80 |
| `prompt-max-attempts` | 9/9 | True | 1.00 (max cc 28) | 0.67 / 0.70 | 0.70 |
| `result-assert-exit-code` | 9/9 | True | 1.00 (max cc 7) | 0.79 / 0.90 | 0.90 |

## Cost

Grading uses no model: pytest only, so grading costs $0 in model fees. Generation cost per task (all model calls that built it, at their recorded cost; replaying from cache is free):

| Task | Model calls | Model time (s) | Generation cost (USD) |
|---|---|---|---|
| `byte-size-type` | 13 | 712.9 | 2.4651 |
| `option-abbreviation` | 24 | 1676.2 | 6.4872 |
| `option-conflicts-with` | 17 | 1309.8 | 6.7807 |
| `prompt-max-attempts` | 32 | 3754.1 | 15.5712 |
| `result-assert-exit-code` | 28 | 4189.3 | 4.5842 |

All Harbor checks as expected: **True**  
Tasks behaviourally distinct (cross-task matrix): **True**

## Cross-task matrix

Row = reference patch applied, column = feature tests run. Value = share of that task's fail-to-pass tests passing.

| patch \ tests | `byte-size-type` | `option-abbreviation` | `option-conflicts-with` | `prompt-max-attempts` | `result-assert-exit-code` |
|---|---|---|---|---|---|
| `byte-size-type` | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| `option-abbreviation` | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 |
| `option-conflicts-with` | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 |
| `prompt-max-attempts` | 0.0 | 0.0 | 0.0 | 1.0 | 0.0 |
| `result-assert-exit-code` | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 |

## Idea selection log

| Idea | Kind | Decision | Build |
|---|---|---|---|
| command-aliases | command_dispatch | rejected: already exists upstream |  |
| deprecated-option-names | parameter_validation | selected |  |
| help-sections | help_output | selected |  |
| prompt-for-missing | interactive_io | selected |  |
| config-file-option | context_config | selected |  |
| variadic-options | other | backup |  |
| keyvalue-type-aggregation | type_conversion | selected |  |
| group-default-command | command_dispatch | selected |  |
| argument-files | context_config | backup |  |
| clirunner-complete | testing_utilities | rejected: already exists upstream |  |
| help-all-option | help_output | backup |  |
| parameter-depends-on | other | selected |  |
