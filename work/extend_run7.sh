#!/bin/sh
# Waits for the run6 evaluation chain, then grows the set to a mixed ladder and validates everything.
cd "$(dirname "$0")/.."
OUT=<tmp>
until grep -q "^EXIT" "$OUT" 2>/dev/null; do sleep 30; done
echo "extend start $(date +%H:%M)"
.venv/bin/python -m taskfactory extend --run-id run7 --base-runs run6 --add 7 > work/run7_console.log 2>&1
echo "extend exit $? $(date +%H:%M)"
.venv/bin/python -m taskfactory validate --run-id run7 > work/validate_run7.log 2>&1
echo "validate exit $? $(date +%H:%M)"
