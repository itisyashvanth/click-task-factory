#!/bin/bash
# Run the factory inside its own container, using the host Docker daemon.
#
#   scripts/judge_run.sh                 # = make validate  (re-check shipped tasks)
#   scripts/judge_run.sh replay          # = make replay    (whole pipeline from cached model answers)
#   scripts/judge_run.sh test            # = make test      (factory unit tests)
#
# Needs only Docker on the host. No model credentials in replay/validate modes.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
TARGET="${1:-validate}"

docker build -q -t taskfactory-runner . >/dev/null
mkdir -p "$ROOT/.tmp"
exec docker run --rm \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -v "$ROOT":"$ROOT" -w "$ROOT" \
    -e TMPDIR="$ROOT/.tmp" \
    -e TF_LLM_MODE="${TF_LLM_MODE:-replay}" \
    -e PY=python \
    taskfactory-runner "$TARGET"
