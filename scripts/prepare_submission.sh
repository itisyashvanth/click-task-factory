#!/bin/bash
# Make the repository ready for judges to browse:
#   1. replace the local home directory with "~" in logs and evidence,
#   2. refuse to continue if anything that looks like a credential would be committed,
#   3. check every required deliverable exists.
set -euo pipefail
cd "$(dirname "$0")/.."

HOME_DIR="${HOME%/}"
# Text files that git would commit (tracked + untracked, honouring .gitignore).
n=0
while IFS= read -r f; do
    [ -f "$f" ] || continue
    if grep -qF "$HOME_DIR" "$f"; then
        HOME_DIR="$HOME_DIR" perl -pi -e 's#\Q$ENV{HOME_DIR}\E#~#g' "$f"
        n=$((n + 1))
    fi
done < <(git ls-files --cached --others --exclude-standard \
    | grep -E '\.(log|txt|json|md|toml|sh|py|patch|yaml|yml)$' || true)
echo "home path replaced in $n file(s)"

if git ls-files --cached --others --exclude-standard -z \
        | xargs -0 grep -lIE 'sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}|gh[po]_[A-Za-z0-9]{20,}|(ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|CLAUDE_CODE_OAUTH_TOKEN|OPENAI_API_KEY)=[A-Za-z0-9_-]{20,}' 2>/dev/null \
        | grep -v '^scripts/prepare_submission.sh$'; then
    echo "ERROR: possible credential in the files above; not ready" >&2
    exit 1
fi
git check-ignore -q .env || { echo "ERROR: .env is not ignored" >&2; exit 1; }

missing=0
for p in README.md docs/TECHNICAL_REPORT.md docs/TASKS.md docs/DEMO_SCRIPT.md \
         docs/REQUIREMENTS_TRACE.md docs/EVAL_PROTOCOL.md docs/DATASET_CARD.md docs/REVIEW_KIT.md validation/REPORT.md validation/summary.json \
         validation/manual_fixes.md validation/cross_task_matrix.json cache/llm; do
    [ -e "$p" ] || { echo "missing: $p"; missing=1; }
done
ntasks=$(find tasks -mindepth 2 -maxdepth 2 -type d 2>/dev/null | wc -l | tr -d ' ')
echo "task packages: $ntasks"
[ "$missing" = 0 ] && [ "$ntasks" -ge 5 ] && echo "submission ready" || { echo "NOT ready"; exit 1; }
