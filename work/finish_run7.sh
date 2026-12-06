#!/bin/sh
# After run7's build: switch to the pinned environment, re-render all tasks, validate
# everything, re-render with the final measured labels, report, release.
cd "$(dirname "$0")/.."
PID=$1
while kill -0 "$PID" 2>/dev/null; do sleep 30; done
echo "extend finished $(date +%H:%M)"; tail -3 work/run7_console.log
mv taskfactory/templates/Dockerfile.pinned.tmpl taskfactory/templates/Dockerfile.tmpl
sed -i '' 's|^python_image = "python:3.12-slim"$|python_image = "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"|' config/factory.toml
grep -n "^python_image" config/factory.toml
.venv/bin/python -m taskfactory package --run-id run7 > work/package_run7.log 2>&1; echo "package exit $?"
.venv/bin/python -m taskfactory validate > work/validate_run7.log 2>&1; echo "validate exit $? $(date +%H:%M)"
.venv/bin/python -m taskfactory package --run-id run7 >> work/package_run7.log 2>&1; echo "repackage exit $?"
.venv/bin/python -m taskfactory report > work/report_run7.log 2>&1; echo "report exit $?"
.venv/bin/python -m taskfactory release > work/release_run7.log 2>&1; echo "release exit $?"
echo "DONE $(date +%H:%M)"
