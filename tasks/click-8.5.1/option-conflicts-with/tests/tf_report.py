"""Tiny pytest plugin: record the outcome of every test id to a JSON file.

Loaded with ``-p tf_report --tf-out=<path>``. No third-party dependencies.
Outcomes: passed, failed, skipped, xfailed, xpassed, error.
"""

import json

_results: dict[str, str] = {}


def pytest_addoption(parser):
    parser.addoption("--tf-out", action="store", default=None)


def pytest_runtest_logreport(report):
    nodeid = report.nodeid
    if report.when == "setup":
        if report.failed:
            _results[nodeid] = "error"
        elif report.skipped:
            _results[nodeid] = "xfailed" if hasattr(report, "wasxfail") else "skipped"
    elif report.when == "call":
        if hasattr(report, "wasxfail"):
            _results[nodeid] = "xpassed" if report.passed else "xfailed"
        elif report.passed:
            _results[nodeid] = "passed"
        elif report.failed:
            _results[nodeid] = "failed"
        else:
            _results[nodeid] = "skipped"
    elif report.when == "teardown" and report.failed:
        _results[nodeid] = "error"


def pytest_collectreport(report):
    if report.failed:
        _results[f"<collection>::{report.nodeid}"] = "error"


def pytest_sessionfinish(session, exitstatus):
    out = session.config.getoption("--tf-out")
    if out:
        with open(out, "w") as fh:
            json.dump(_results, fh, indent=1, sort_keys=True)
