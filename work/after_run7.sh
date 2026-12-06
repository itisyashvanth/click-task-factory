#!/bin/sh
# After finish_run7.sh: human review kit and leaderboard for the final task set.
cd "$(dirname "$0")/.."
until grep -q '^DONE' work/finish_run7.out 2>/dev/null; do sleep 60; done
.venv/bin/python -m taskfactory review-kit > work/reviewkit_run7.log 2>&1; echo "review-kit exit $?"
.venv/bin/python -m taskfactory leaderboard > work/leaderboard_run7.log 2>&1; echo "leaderboard exit $?"
.venv/bin/python -m pytest -q tests/test_factory_units.py > work/units_run7.log 2>&1; echo "unit tests exit $?"
echo "AFTER DONE $(date +%H:%M)"
