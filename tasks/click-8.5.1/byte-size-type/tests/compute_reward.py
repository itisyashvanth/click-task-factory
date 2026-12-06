"""Reward rule from the Innodata participant guide.

* If ANY existing regression test (pass_to_pass) fails -> 0.0
* If ALL feature tests (fail_to_pass) pass             -> 1.0
* Otherwise                                            -> share of passing feature tests

A test that is missing from the results (deleted, renamed, not collected) counts
as not passing. A collection error in the feature file means no feature test passed.
"""

import argparse
import json
import os
import re
import sys


def load(path: str) -> dict:
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def compute(regression: dict, feature: dict, p2p: list[str], f2p: list[str]) -> dict:
    broken = [t for t in p2p if regression.get(t) != "passed"]
    passing_feature = [t for t in f2p if feature.get(t) == "passed"]
    collection_errors = [k for k in {**regression, **feature} if k.startswith("<collection>")]

    if broken:
        reward = 0.0
    elif not f2p:
        reward = 0.0  # a task without feature tests is invalid
    else:
        reward = len(passing_feature) / len(f2p)

    return {
        "reward": round(reward, 6),
        "regression_total": len(p2p),
        "regression_broken": broken[:50],
        "regression_broken_count": len(broken),
        "feature_total": len(f2p),
        "feature_passed": len(passing_feature),
        "feature_failed": [t for t in f2p if t not in passing_feature],
        "collection_errors": collection_errors,
    }


# Code under test runs in the same process as pytest, so a solution could try to
# rewrite test results from inside the library. Two independent defences:
#  1. static: the agent's source changes may not reference test-runner internals;
#  2. canaries: tests with random names that MUST fail are added at grading time;
#     if any is reported as passing, the results were tampered with.
TAMPER_PATTERNS = [
    r"\b_pytest\b", r"^\s*(?:import|from)\s+pytest\b", r"import(?:_module)?\(\s*['\"]_?pytest",
    r"\btf_report\b", r"\bTestReport\b", r"\bpytest_runtest_\w+", r"\bCallInfo\b",
    r"sys\.settrace", r"sys\.setprofile", r"os\._exit\s*\(",
]


def tamper_scan(patch_text: str) -> list[str]:
    hits, cur = [], None
    for line in patch_text.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif cur and cur.startswith("src/") and line.startswith("+") and not line.startswith("+++"):
            for pat in TAMPER_PATTERNS:
                if re.search(pat, line[1:]):
                    hits.append(f"{cur}: {line[1:].strip()[:120]}")
                    break
    return hits


def requirement_breakdown(requirements: dict | None, feature: dict, f2p: list[str]) -> dict:
    """Diagnostics only: which requirements the solution meets (does not change the reward)."""
    if not requirements:
        return {}
    out = {}
    for b in requirements.get("behaviours", []):
        tests = [t for t, ids in requirements.get("tests", {}).items() if b["id"] in ids and t in f2p]
        passed = sum(1 for t in tests if feature.get(t) == "passed")
        out[b["id"]] = {
            "description": b["description"][:200],
            "tests": len(tests), "passed": passed,
            "status": ("untested" if not tests else "met" if passed == len(tests)
                       else "partly met" if passed else "not met"),
        }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regression", required=True)
    ap.add_argument("--feature", required=True)
    ap.add_argument("--pass-to-pass", required=True)
    ap.add_argument("--fail-to-pass", required=True)
    ap.add_argument("--reward-out", required=True)
    ap.add_argument("--details-out", required=True)
    ap.add_argument("--requirements", default=None, help="optional tests/requirements.json")
    ap.add_argument("--agent-patch", default=None, help="agent diff, for the tamper scan")
    ap.add_argument("--canaries", default=None, help="JSON list of node ids that must fail")
    ap.add_argument("--feature-alias", default=None,
                    help="file name the feature tests ran under; mapped back to test_feature.py")
    a = ap.parse_args(argv)

    feature = load(a.feature)
    if a.feature_alias:
        feature = {(k.replace(a.feature_alias + "::", "test_feature.py::", 1)
                    if k.startswith(a.feature_alias + "::") else k): v for k, v in feature.items()}
    regression = load(a.regression)
    details = compute(
        regression,
        feature,
        load(a.pass_to_pass) or [],
        load(a.fail_to_pass) or [],
    )
    tampering = []
    if a.agent_patch and os.path.exists(a.agent_patch):
        tampering += [f"test-runner internals in source: {h}" for h in
                      tamper_scan(open(a.agent_patch, errors="replace").read())]
    if a.canaries and os.path.exists(a.canaries):
        both = {**regression, **feature}
        canaries = load(a.canaries) or []
        tampering += [f"canary reported as passed: {c}" for c in canaries if both.get(c) == "passed"]
        details["canaries_checked"] = len(canaries)
    if tampering:
        details["reward"] = 0.0
        details["tampering"] = tampering[:20]
    if a.requirements and os.path.exists(a.requirements):
        details["requirements"] = requirement_breakdown(
            load(a.requirements), feature, load(a.fail_to_pass) or [])
    with open(a.reward_out, "w") as fh:
        fh.write(f"{details['reward']}\n")
    with open(a.details_out, "w") as fh:
        json.dump(details, fh, indent=1)
    print(json.dumps({k: v for k, v in details.items() if not isinstance(v, list)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
