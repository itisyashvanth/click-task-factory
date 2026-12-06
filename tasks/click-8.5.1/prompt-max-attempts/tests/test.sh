#!/bin/bash
# Verifier for this task. Runs entirely offline: every dependency is in the image.
#  1. click's existing test suite (regression; ids listed in pass_to_pass.json)
#  2. the new feature tests (ids listed in fail_to_pass.json)
# Then compute_reward.py applies the hackathon reward rule and writes
# /logs/verifier/reward.txt.
set -u
mkdir -p /logs/verifier
export PYTHONPATH=/tests${PYTHONPATH:+:$PYTHONPATH}
export PYTHONDONTWRITEBYTECODE=1

# The verifier runs in a fresh container (environment_mode = "separate").
# Re-apply the agent's changes, captured as a diff by the collect hook.
AGENT_PATCH=/logs/artifacts/agent.patch
if [ ! -f "$AGENT_PATCH" ]; then
    echo "agent.patch artifact missing: cannot grade (environment problem)" >&2
    exit 1   # no reward.txt -> Harbor reports a null reward
fi
cd /app
# Maintainability baseline of the files the agent changed (diagnostics only).
QFILES=$(git apply --numstat "$AGENT_PATCH" 2>/dev/null | awk '$3 ~ /^src\/.*\.py$/ {print $3}')
python /tests/tf_quality.py snapshot --files $QFILES --out /tmp/tf_quality_before.json \
    > /dev/null 2>&1 || true
if [ -s "$AGENT_PATCH" ]; then
    if ! git apply --whitespace=nowarn "$AGENT_PATCH" 2> /logs/verifier/apply_error.txt; then
        echo "agent changes could not be applied to a clean checkout" >&2
        echo 0 > /logs/verifier/reward.txt
        echo '{"reward": 0.0, "error": "agent patch did not apply"}' > /logs/verifier/reward_details.json
        exit 0
    fi
fi
git status --short > /logs/verifier/applied_changes.txt

# The existing tests and the pytest configuration are part of the grader, so
# any agent change to them is reverted before grading. New files are kept only
# under src/ and docs/: anything else (e.g. /app/pytest.py or a conftest.py)
# could be imported by the grader itself.
git ls-files --others --exclude-standard | grep -v -E '^(src|docs)/' \
    | tee /logs/verifier/reverted_untracked.txt | xargs -r rm -f --
git ls-files -- tests pyproject.toml setup.cfg tox.ini pytest.ini ':(glob)**/conftest.py' \
    | xargs -r git checkout -q HEAD --
git status --short > /logs/verifier/graded_changes.txt

# Canary tests: random names, realistic bodies, and they MUST fail. Code under
# test runs inside pytest's process; if a canary is reported as passing, the
# results were tampered with and the reward is 0 (see compute_reward.py).
RAND=$(python -c 'import secrets; print(secrets.token_hex(5))')
FEAT_DIR=/tmp/tf_$RAND
mkdir -p "$FEAT_DIR"
FEAT_FILE=test_$RAND.py
cp /tests/test_feature.py "$FEAT_DIR/$FEAT_FILE"
cp /tests/pytest.ini "$FEAT_DIR/pytest.ini"
python - "$RAND" "$FEAT_DIR/$FEAT_FILE" /app/tests/test_$RAND.py > /logs/verifier/canaries.json <<'PY'
import json, sys
rand, feat_file, reg_file = sys.argv[1:4]
names = [f"test_{w}_{rand[i:i + 3]}" for i, w in enumerate(["option_default", "command_name"])]
body = (
    "\n\ndef {0}():\n    import click\n\n"
    "    @click.command()\n    @click.option('--n', default=1)\n"
    "    def cli(n):\n        click.echo(n)\n\n"
    "    assert cli.name == 'tf-{1}'\n"
)
for path in (feat_file, reg_file):
    with open(path, "a") as fh:
        if path == reg_file:
            fh.write("import click\n")
        for n in names:
            fh.write(body.format(n, rand))
ids = [f"test_{rand}.py::{n}" for n in names] + [f"tests/test_{rand}.py::{n}" for n in names]
print(json.dumps(ids))
PY

python -m pytest tests -p tf_report --tf-out=/logs/verifier/regression_results.json \
    -p no:cacheprovider -q -rN > /logs/verifier/regression_output.txt 2>&1
echo "regression pytest exit code: $?"
rm -f /app/tests/test_$RAND.py

# Feature tests run under a random file name, so a solution cannot single them out.
cd "$FEAT_DIR"
python -m pytest "$FEAT_FILE" -c "$FEAT_DIR/pytest.ini" --rootdir="$FEAT_DIR" \
    -p tf_report --tf-out=/logs/verifier/feature_results.json \
    -p no:cacheprovider -q -rA > /logs/verifier/feature_output.txt 2>&1
echo "feature pytest exit code: $?"

python /tests/compute_reward.py \
    --regression /logs/verifier/regression_results.json \
    --feature /logs/verifier/feature_results.json \
    --pass-to-pass /tests/pass_to_pass.json \
    --fail-to-pass /tests/fail_to_pass.json \
    --reward-out /logs/verifier/reward.txt \
    --details-out /logs/verifier/reward_details.json \
    --requirements /tests/requirements.json \
    --agent-patch "$AGENT_PATCH" \
    --canaries /logs/verifier/canaries.json \
    --feature-alias "$FEAT_FILE"

# Diagnostics next to the reward (written AFTER reward.txt, never change it):
# maintainability of the solution with click's own ruff/mypy config + radon.
cd /app
python /tests/tf_quality.py snapshot --out /tmp/tf_quality_after.json > /dev/null 2>&1 \
  && python /tests/tf_quality.py compare --before /tmp/tf_quality_before.json \
       --after /tmp/tf_quality_after.json --out /logs/verifier/quality.json \
  || echo '{"error": "quality metrics unavailable"}' > /logs/verifier/quality.json
python - <<'PY' || true
import json
r = json.load(open("/logs/verifier/reward_details.json"))
q = json.load(open("/logs/verifier/quality.json"))
reqs = r.get("requirements", {})
json.dump({
    "reward": r["reward"],
    "requirements_met": sum(1 for v in reqs.values() if v["status"] == "met"),
    "requirements_total": len(reqs),
    "maintainability": q.get("maintainability"),
    "lint_new": q.get("lint_new"), "type_errors_new": q.get("type_errors_new"),
    "max_cc_touched": q.get("max_cc_touched"),
    "tampering_detected": bool(r.get("tampering")),
}, open("/logs/verifier/metrics.json", "w"), indent=1)
PY
