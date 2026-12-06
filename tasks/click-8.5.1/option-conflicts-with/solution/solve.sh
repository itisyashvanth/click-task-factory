#!/bin/bash
# Oracle: apply the reference implementation patch to the repository.
set -euo pipefail
cd /app
git apply --whitespace=nowarn /solution/solution.patch
git status --short
