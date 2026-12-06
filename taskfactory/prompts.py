"""Prompt text for every model stage. Kept in one place so it can be reviewed."""

SYSTEM_ENGINEER = """\
You are a senior maintainer of the open-source Python library pallets/click.
You design and implement realistic, well-scoped FEATURES for click, the way a
contributor would in a real pull request. You follow click's existing code
style, naming, type hints and docstring conventions. You never invent APIs that
do not exist at the given commit, and you never rely on network access."""

IDEATE = """\
Below is a map of the click public API at commit {base_commit} (release {base_tag}),
followed by the latest changelog.

Propose {n} candidate FEATURE-DEVELOPMENT tasks for click. Each task will be
given to an AI coding system as a standalone feature request, and graded by
hidden tests.

Hard rules:
- New behaviour or a deliberate change to existing behaviour. NOT bug fixes,
  refactors, performance work, documentation, typing-only changes or deprecations.
- Must NOT already exist in click (check the API map and changelog carefully).
- Implementable in roughly 30-250 changed lines of library code, mostly in
  src/click, by someone who reads the code.
- Fully testable offline with click.testing.CliRunner or direct function calls;
  deterministic; no network, no real credentials, no OS-specific behaviour,
  no timing-sensitive behaviour, no interactive TTY beyond CliRunner input.
- No security-exploit or vulnerability features.
- The behaviour must be precise enough that exact outputs and error messages
  can be specified.

Diversity rules (important): spread the ideas across different `kind`
values and different primary modules. Two ideas that differ only in naming or
wording are duplicates. Aim for at least five distinct kinds.

Fill `new_public_names` with every new keyword argument, function, class or
attribute name the feature introduces (used to verify it is not already present).

=== API MAP ===
{api}

=== CHANGELOG (most recent first, truncated) ===
{changes}
"""

SPEC = """\
Write the complete task instruction for the following click feature. The
instruction is the ONLY thing the implementer will see. It must be precise
enough that hidden tests can check it, yet it must not reveal test code.

Feature idea:
{idea}

Relevant source files at the base commit are provided below.

Requirements for `instruction_markdown`:
- Start with a level-1 title, then a short "Background" paragraph.
- "Requirements": numbered, testable statements of behaviour.
- Specify the public API exactly (names, parameters, defaults, types, where it
  is importable from).
- Specify EXACT user-visible strings: error messages, help text fragments,
  output formats, exit codes. Tests will assert on them.
- "Edge cases": explicit list (empty input, invalid values, interaction with
  existing features such as defaults, environment variables, hidden commands,
  multiple=True, etc. as relevant).
- State what must remain unchanged (backward compatibility).
- The existing test suite (files under tests/) is FROZEN: it cannot be edited
  and every existing test must keep passing. Do not require changes to output
  that existing tests compare exactly (for example the dictionaries returned by
  `to_info_dict()`, existing help/usage text, existing error messages or
  `repr`s). Prefer purely additive behaviour that is off by default.
- Every statement about the CURRENT code (signatures, parameter order, class
  attributes, call order) must be checked against the source below. Quote
  signatures from the source rather than from memory.
- Do NOT mention tests, test files, graders or hidden checks. Do NOT include an
  implementation.
- Plain Markdown, no HTML.

`behaviours`: one entry per numbered requirement/edge case the tests must cover.
`files_to_modify`: repository-relative source files that must change.

=== SOURCE ===
{source}
"""

CRITIQUE = """\
You are reviewing a feature-task instruction for an AI coding benchmark built on
pallets/click at {base_tag}. Answer:
- is_bug_fix: does this ask to FIX broken behaviour rather than add/change behaviour?
- issues: list every ambiguity that would let two competent engineers implement
  observably different behaviour (unspecified messages, ordering, precedence,
  types, defaults, error classes, exit codes). Also flag anything that requires
  network, timing, randomness or platform-specific behaviour.
- ok: true only if there are no blocking issues.

Facts about the current code are checked against the SOURCE below. Do not raise
an issue that guesses about the code ("may not exist", "in some versions"):
look it up in the source. Also flag any requirement that would change output
that existing click tests are likely to compare exactly (e.g. `to_info_dict()`,
existing help text, existing error messages): the existing tests are frozen.

=== INSTRUCTION ===
{instruction}

=== SOURCE AT {base_tag} ===
{source}
"""

REVISE_SPEC = """\
Revise the instruction to resolve every issue listed. Keep the same feature and
scope. Return the full revised spec.

The reviewer did not have perfect knowledge of the code. Before acting on an
issue that makes a claim about the CURRENT code, check it against the SOURCE
below. If the source contradicts the claim, keep the correct statement (and
make it explicit) instead of following the reviewer. Never introduce a
statement about the current code that the source does not support.

=== ISSUES ===
{issues}

=== CURRENT SPEC (JSON) ===
{spec}

=== SOURCE AT THE BASE COMMIT ===
{source}
"""

IMPLEMENT = """\
Implement the following feature in click as a reference solution.

Return search/replace `edits`:
- `search` must be copied EXACTLY from the current file (including indentation)
  and must occur exactly once in that file. Include enough surrounding lines to
  make it unique. Keep each search block small (3-15 lines).
- To create a new file, use an empty `search` and put the whole file in `replace`.
- Only modify library source under src/. Never modify or add files under tests/.
- Follow click's style; add docstrings and a CHANGES.md entry is NOT needed.
- Keep all existing behaviour and all existing tests passing.

=== INSTRUCTION ===
{instruction}

=== SOURCE FILES ===
{source}
"""

TESTGEN = """\
Write hidden acceptance tests for the feature below. You will NOT see the
implementation; write the tests purely from the instruction, as an independent
QA engineer.

Rules for `test_code` (contents of a single file test_feature.py):
- pytest, top-level `def test_...()` functions only (no classes), 8-16 tests.
- Import click at the top (`import click`, `from click.testing import CliRunner`)
  but access any NEW API only inside test functions, so that on the unmodified
  library each test fails individually instead of the whole file failing to import.
- Each test checks one behaviour; together they cover every listed behaviour
  and edge case. Prefer exact assertions on outputs/messages the instruction
  specifies. Do not assert on anything the instruction leaves unspecified.
- Deterministic, offline, no sleeps, no filesystem outside tmp_path, no
  environment leakage (use CliRunner(env=...) or monkeypatch).
- Warnings are treated as errors.
- Must PASS against a correct implementation and FAIL on the unmodified library.
`tests`: map each test name to the behaviour ids it covers.

=== INSTRUCTION ===
{instruction}

=== BEHAVIOURS ===
{behaviours}
"""

REPAIR = """\
A reference implementation and an independent test file were written for the
feature below, but validation failed. Decide whether the IMPLEMENTATION, the
TESTS, or both are wrong *with respect to the instruction* (the instruction is
the source of truth), and fix them.

- If the implementation is wrong: return `edits` to apply ON TOP OF the current
  implementation (search text must match the CURRENT patched files exactly).
- If the tests are wrong (assert something the instruction does not specify,
  wrong expectations, broken setup, passing on the unmodified library): return a
  full replacement `test_code`.
- Never weaken tests to the point that they stop checking the instruction.
- Ground truth, in order: (1) the code at the base commit, (2) the EXISTING
  click tests, which are frozen and must keep passing, (3) the instruction.
  The instruction can therefore be wrong itself: it may state something false
  about the current code (e.g. a wrong signature) or require output that an
  existing test compares exactly. Only in that case, return the full corrected
  instruction in `instruction_markdown`: change the smallest part needed (fix
  the false statement, or drop/reshape the requirement that conflicts with the
  existing tests), keep the feature, and keep the same Markdown structure. Then
  fix the implementation and/or tests to match the corrected instruction.
  Otherwise `instruction_markdown` is the empty string.
- Existing tests under tests/ can never be modified. "Existing tests broken by
  the patch" therefore always means the patch (or the instruction it follows)
  must change.

=== INSTRUCTION ===
{instruction}

=== CURRENT PATCH (unified diff against base) ===
{patch}

=== CURRENT PATCHED SOURCE OF CHANGED FILES ===
{source}

=== CURRENT TESTS ===
{tests}

=== VALIDATION FAILURES ===
{feedback}
"""

FAIRNESS = """\
An AI coding system will receive ONLY the instruction below and will be graded
by the hidden tests below. Check that every assertion in the tests is clearly
justified by the instruction (exact strings, ordering, exception types, exit
codes, defaults). List every unjustified assertion and the detail the
instruction would need to state. `fair` is true only if nothing is missing.

=== INSTRUCTION ===
{instruction}

=== HIDDEN TESTS ===
{tests}
"""

AMEND_INSTRUCTION = """\
The hidden tests assert details that the instruction does not state. Amend the
instruction so that it states each missing detail explicitly, WITHOUT
mentioning tests and without changing the feature. Return the full revised spec.

=== MISSING DETAILS ===
{missing}

=== CURRENT SPEC (JSON) ===
{spec}
"""


# ---------------------------------------------------------------- evaluation only
# Used by taskfactory/evaluate.py to measure the finished tasks. The solver sees
# exactly what a coding agent would: the task instruction and the repository source.

SYSTEM_SOLVER = """\
You are a software engineer working in the pallets/click repository. Implement
the requested change completely and carefully. You get one chance: there is no
feedback after you submit."""

BLIND_SOLVE = """\
Implement this change request in the repository.

Return search/replace `edits`:
- `search` must be copied EXACTLY from the current file (including indentation)
  and must occur exactly once in that file. Keep each search block small.
- To create a new file, use an empty `search` and put the whole file in `replace`.
- Do not modify files under tests/.

=== CHANGE REQUEST ===
{instruction}

=== REPOSITORY SOURCE (selected files) ===
{source}
"""

STRENGTHEN_TESTS = """\
The acceptance tests below are valid, but they never execute some lines of the
reference implementation (listed below). Each uncovered line probably belongs to
a behaviour the instruction specifies but no test checks.

For each uncovered line, find the requirement or edge case in the INSTRUCTION
that it implements, and add tests for that behaviour exactly as the instruction
specifies it. Rules:
- The instruction is the only source of expected values. Never assert an
  implementation detail (private names, internal call order, exact code paths).
- If a line implements nothing the instruction specifies, skip it.
- Keep every existing test unchanged; append the new tests. At most 8 new tests.
- Same rules as before: top-level `def test_...()` functions, access new API only
  inside test functions, deterministic, offline, no environment leakage, warnings
  are errors, must FAIL on the unmodified library and PASS on a correct one.
Return the complete test file in `test_code`, and in `tests` map each test
(old and new) to the behaviour it checks.

=== INSTRUCTION ===
{instruction}

=== CURRENT TESTS ===
{tests}

=== REFERENCE LINES NO TEST EXECUTES (file:line: code) ===
{uncovered}
"""

POLISH_REFERENCE = """\
The reference implementation below is functionally correct (all tests pass), but
click's own tools report maintainability problems it introduces. Refactor it so
the problems go away WITHOUT changing any behaviour:
- fix every new lint violation (ruff, click's configuration) and type error
  (mypy --strict, click's configuration);
- split functions whose cyclomatic complexity exceeds 10 into well-named private
  helpers; do not make existing functions more complex than they were;
- keep public names, signatures, messages and behaviour exactly as they are.

Return `edits` to apply ON TOP OF the current implementation (search text must
match the CURRENT patched files exactly).

=== INSTRUCTION (behaviour to preserve) ===
{instruction}

=== CURRENT PATCH ===
{patch}

=== CURRENT PATCHED SOURCE OF CHANGED FILES ===
{source}

=== MAINTAINABILITY REPORT ===
{report}
"""

MAP_TESTS = """\
Map every test function in the file below to the behaviour ids (from the list)
that it checks. Use only ids from the list. A test may check several behaviours.
Return one entry per test function, using its exact function name.

=== BEHAVIOURS ===
{behaviours}

=== TEST FILE ===
{tests}
"""

HARDEN_SPEC = """\
The feature task below is too easy to separate strong from weak coding agents: a
weaker model implemented it correctly in one attempt, from the instruction alone
(its passing patch is shown). Make the task harder by making the FEATURE deeper,
never by making the instruction vaguer.

Rewrite the task as a revised spec that keeps every existing requirement and adds
{n_new} new requirements. Good additions need understanding of how click works,
not more typing:
- interactions with existing click machinery the weak solution ignored (defaults
  and default_map, environment variables / auto_envvar_prefix, multiple=True and
  nargs, prompts, callbacks and eager parameters, contexts and subcommands,
  shell completion, help and usage rendering, CliRunner)
- precise edge cases where a naive implementation is wrong (ordering, precedence,
  empty or repeated values, None versus missing)
- validation with exact error messages and exit codes

Rules (the hardened task must stay fair and unbiased):
- Every new requirement is stated explicitly and testably in the instruction, with
  exact user-visible strings. No hidden requirements, no trick wording: a careful
  engineer reading only the instruction must be able to get everything right.
- It stays one coherent feature in the same area, purely additive and off by
  default, and the frozen existing tests must keep passing.
- Keep the reference implementation reasonable: well under 300 changed lines.
- Check every statement about the current code against the source below.
- Do NOT mention tests, graders, or the weaker model.

=== CURRENT SPEC ===
{spec}

=== A WEAKER MODEL'S PASSING SOLUTION (what is currently too easy) ===
{weak_patch}

=== SOURCE AT THE BASE COMMIT ===
{source}
"""

IDEATE_HARD = """\
Below is a map of the click public API at commit {base_commit} (release {base_tag}),
followed by the latest changelog.

Propose {n} candidate FEATURE-DEVELOPMENT tasks for click that are DEMANDING: tasks
that separate strong coding agents from average ones. Each will be given to an AI
coding system as a standalone feature request and graded by hidden tests.

What makes a task demanding here (aim for complexity 4-5):
- It cuts across click's machinery: the change must be threaded correctly through
  several of: Context creation and inheritance, parameter processing order (eager
  parameters, callbacks, defaults, default_map, environment variables), the parser,
  Group/subcommand dispatch and chaining, help and usage formatting, shell
  completion, prompts, CliRunner/testing utilities, types and conversion.
- A naive implementation that patches one place passes the obvious cases but breaks
  on interactions (subcommands, chained groups, multiple=True / nargs, None versus
  missing, precedence between sources, ordering of errors).
- Typically 120-400 changed lines of library code, usually in two or more files.

Hard rules (the task must stay fair):
- New behaviour or a deliberate, opt-in change to existing behaviour. NOT bug fixes,
  refactors, performance work, documentation, typing-only changes or deprecations.
- Must NOT already exist in click (check the API map and changelog carefully).
- Fully specifiable: every behaviour, string, error message and exit code can be
  stated exactly in the instruction. Difficulty must come from the depth of the
  feature, never from vague or hidden requirements.
- Fully testable offline with click.testing.CliRunner or direct calls; deterministic;
  no network, no OS-specific or timing-sensitive behaviour, no real TTY.
- Off by default and purely additive, so click's existing (frozen) tests keep passing.
- No security-exploit or vulnerability features.

Diversity: different `kind` values and primary modules. These areas are ALREADY
covered by other tasks in the benchmark; do not propose features in or overlapping
them:
{avoid}

Fill `new_public_names` with every new keyword argument, function, class or
attribute name the feature introduces (used to verify it is not already present).
Set `complexity` honestly (4 or 5 for these).

=== API MAP ===
{api}

=== CHANGELOG (most recent first, truncated) ===
{changes}
"""

HARDEN_TO_TARGET = """\
The feature task below does not yet reach its target difficulty ({target}): {who}
implemented it correctly from the instruction alone, in a blind attempt (its passing
patch is shown). Make the task harder by making the FEATURE deeper, never by making
the instruction vaguer.

Rewrite the task as a revised spec that keeps every existing requirement and adds
{n_new} new requirements. Good additions need understanding of how click works and
careful reasoning, not more typing:
- interactions with existing click machinery the shown solution ignored or got right
  only by accident (defaults and default_map, environment variables /
  auto_envvar_prefix, multiple=True and nargs, prompts, callbacks and eager
  parameters, contexts and subcommands, chained groups, shell completion, help and
  usage rendering, CliRunner)
- precise edge cases where a straightforward implementation is wrong (ordering,
  precedence between sources, empty or repeated values, None versus missing,
  inheritance from parent contexts)
- validation with exact error messages and exit codes

Rules (the hardened task must stay fair and unbiased):
- Every new requirement is stated explicitly and testably in the instruction, with
  exact user-visible strings. No hidden requirements, no trick wording: a careful
  engineer reading only the instruction must be able to get everything right.
- It stays one coherent feature in the same area, purely additive and off by
  default, and the frozen existing tests must keep passing.
- Keep the reference implementation reasonable: under 450 changed lines.
- Check every statement about the current code against the source below.
- Do NOT mention tests, graders, models or difficulty.

=== CURRENT SPEC ===
{spec}

=== A PASSING BLIND SOLUTION (what is currently too easy) ===
{patch}

=== SOURCE AT THE BASE COMMIT ===
{source}
"""
