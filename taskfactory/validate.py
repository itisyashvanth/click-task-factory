"""Docker-based validation of a candidate (patch + feature tests).

Every list that ends up in a task package comes from here, from real runs:
* pass_to_pass = existing tests that pass at the base commit AND with the patch
* fail_to_pass = feature tests that do NOT pass at the base commit and pass with
  the patch in every one of N repeated runs
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .config import Config
from .docker_env import SuiteResult, run_suite
from .util import log

_BASE_CACHE: dict[str, SuiteResult] = {}


def base_regression(cfg: Config) -> SuiteResult:
    if cfg.base_commit not in _BASE_CACHE:
        res = run_suite(cfg, None, None)
        if res.status != "OK":
            raise RuntimeError(f"base test suite did not run: {res.status}")
        bad = {k: v for k, v in res.regression.items() if v in ("failed", "error")}
        if bad:
            raise RuntimeError(f"base commit has failing tests in Docker: {list(bad)[:10]}")
        _BASE_CACHE[cfg.base_commit] = res
    return _BASE_CACHE[cfg.base_commit]


@dataclass
class Validation:
    ok: bool
    problems: list[str] = field(default_factory=list)
    fail_to_pass: list[str] = field(default_factory=list)
    pass_to_pass: list[str] = field(default_factory=list)
    feature_tests_total: int = 0
    passing_at_base: list[str] = field(default_factory=list)
    failing_with_patch: list[str] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)
    regressions: list[str] = field(default_factory=list)
    apply_error: str = ""
    feature_output_base: str = ""
    feature_output_patch: str = ""
    regression_output_patch: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    def feedback(self) -> str:
        """Human/LLM-readable explanation used by the repair loop."""
        parts = [f"- {p}" for p in self.problems]
        if self.apply_error:
            parts.append(f"git apply error:\n{self.apply_error[:2000]}")
        if self.regressions:
            parts.append("Existing tests broken by the patch:\n" + "\n".join(self.regressions[:20]))
            parts.append("Regression output (tail):\n" + self.regression_output_patch[-3000:])
        if self.failing_with_patch or self.flaky:
            parts.append("Feature test output WITH the patch (tail):\n" + self.feature_output_patch[-5000:])
        if self.passing_at_base:
            parts.append("Feature tests that already pass WITHOUT the patch (they test nothing new):\n"
                         + "\n".join(self.passing_at_base))
        return "\n\n".join(parts)


def validate_candidate(
    cfg: Config, patch: str, feature_test: str, min_f2p: int = 4
) -> Validation:
    base = base_regression(cfg)
    base_pass = base.passed("regression")

    base_feat = run_suite(cfg, None, feature_test, skip_regression=True)
    runs = [run_suite(cfg, patch, feature_test) for _ in range(cfg.flaky_reruns)]
    v = Validation(ok=False)
    v.feature_output_base = base_feat.feature_output
    v.feature_output_patch = runs[0].feature_output
    v.regression_output_patch = runs[0].regression_output

    if any(r.status == "APPLY_FAILED" for r in runs):
        v.apply_error = next(r.apply_error for r in runs if r.status == "APPLY_FAILED")
        v.problems.append("the patch does not apply to the base commit")
        return v
    if any(r.status != "OK" for r in runs):
        v.problems.append("the test container crashed")
        return v

    feature_ids = set().union(*(r.feature.keys() for r in runs)) | set(base_feat.feature.keys())
    collection_errors = [k for k in feature_ids if k.startswith("<collection>")]
    feature_ids -= set(collection_errors)
    if collection_errors and not any(r.passed("feature") for r in runs):
        v.problems.append("the feature test file fails to import/collect even with the patch")
    v.feature_tests_total = len(feature_ids)
    if not feature_ids:
        v.problems.append("no feature tests were collected")
        return v

    passed_each = [r.passed("feature") for r in runs]
    always = set.intersection(*passed_each)
    ever = set.union(*passed_each)
    v.flaky = sorted(ever - always)
    v.failing_with_patch = sorted(feature_ids - ever)
    v.passing_at_base = sorted(base_feat.passed("feature") & feature_ids)

    broken: set[str] = set()
    for r in runs:
        broken |= {t for t in base_pass if r.regression.get(t) != "passed"}
    v.regressions = sorted(broken)
    v.pass_to_pass = sorted(base_pass - broken)
    v.fail_to_pass = sorted(always - base_feat.passed("feature"))

    if v.regressions:
        v.problems.append(f"{len(v.regressions)} existing test(s) fail with the patch")
    if v.failing_with_patch:
        v.problems.append(f"{len(v.failing_with_patch)} feature test(s) fail even with the reference patch")
    if v.flaky:
        v.problems.append(f"{len(v.flaky)} feature test(s) are flaky across {cfg.flaky_reruns} runs")
    if v.passing_at_base:
        v.problems.append(f"{len(v.passing_at_base)} feature test(s) already pass on the unmodified repo")
    if len(v.fail_to_pass) < min_f2p:
        v.problems.append(f"only {len(v.fail_to_pass)} fail-to-pass tests (need >= {min_f2p})")

    v.ok = not v.problems
    log.info("validation: ok=%s f2p=%d p2p=%d problems=%s", v.ok, len(v.fail_to_pass), len(v.pass_to_pass), v.problems)
    return v
