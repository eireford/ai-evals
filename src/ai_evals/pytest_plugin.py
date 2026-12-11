"""pytest plugin: repeated runs of an eval, decided as one test.

Mark a test `@pytest.mark.eval` (critical by default) or `@pytest.mark.eval(critical=False)` (quality: passes at
`min_pass_rate`, default 2/3). It runs EVAL_REPEAT times (`--repeat`, default 3) as run1, run2, ... Every run shows in
pytest's own output; at the end the plugin decides each test from all its runs (see stats.py), prints the report and
sets the exit status from those decisions, so a quality test that passed 2 of 3 doesn't fail the session.

How a run ends: the test returns (pass), raises AssertionError (fail: the answer was wrong), or raises anything else
(error: the site or the judge gave nothing to grade; never counted as a pass or a fail of the answer).

Mark a test `@pytest.mark.local_only` if it books, sends or spends: it is skipped unless EVAL_TARGET=local.

Fixtures: `judge` (the profile's judge, calibrated first in the cheap profile), `rubric(answer, text, question=None)`
(grades with the judge and asserts), `site(name)` (a paced SiteChat), `calibration_cases` (override it in a project
with its own rubrics). Results: <EVAL_RESULTS_DIR or results>/pytest-<time>.json.

DeepEval, when installed, sends telemetry at session start unless DEEPEVAL_TELEMETRY_OPT_OUT is set. This plugin sets
it as it loads and stops the run before DeepEval's session start if the setting didn't take.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

from .stats import DEFAULT_MIN_PASS_RATE, Run, decide, format_report  # noqa: E402

_RUN_KEY = pytest.StashKey[dict]()
_RUN_ID = re.compile(r"(?:-run\d+(?=[\]-])|run\d+-|\[run\d+\])")


def pytest_addoption(parser):
    group = parser.getgroup("ai-evals")
    group.addoption("--repeat", type=int, default=None, help="runs per eval test (default EVAL_REPEAT or 3)")


def pytest_configure(config):
    config.addinivalue_line("markers", "eval(critical=True, min_pass_rate=2/3): an eval, repeated and decided as one")
    config.addinivalue_line("markers", "local_only: has side effects or costs; runs only with EVAL_TARGET=local")
    config._ai_evals = {"groups": {}, "other_failures": 0}


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    try:
        from deepeval.config.settings import get_settings
    except ImportError:
        return
    if not get_settings().DEEPEVAL_TELEMETRY_OPT_OUT:
        pytest.exit("DeepEval telemetry is on: set DEEPEVAL_TELEMETRY_OPT_OUT=1 before running pytest.", returncode=4)


def _repeat(config) -> int:
    return config.getoption("repeat") or int(os.environ.get("EVAL_REPEAT", 3))


@pytest.fixture(autouse=True)
def _eval_run():
    """Which run of a repeated eval this is (0 for tests that aren't evals). Parametrized below."""
    return 0


def pytest_generate_tests(metafunc):
    if metafunc.definition.get_closest_marker("eval") and "_eval_run" in metafunc.fixturenames:
        n = _repeat(metafunc.config)
        metafunc.parametrize("_eval_run", range(n), ids=[f"run{i + 1}" for i in range(n)])


def pytest_collection_modifyitems(config, items):
    """Tests that book, send or spend run only against a local server: skipped for any other EVAL_TARGET."""
    target = os.environ.get("EVAL_TARGET", "staging")
    if target == "local":
        return
    skip = pytest.mark.skip(reason=f"local_only: has side effects, so it runs only with EVAL_TARGET=local (not {target})")
    for item in items:
        if item.get_closest_marker("local_only"):
            item.add_marker(skip)


def _group(item) -> str:
    return _RUN_ID.sub("", item.nodeid).replace("[]", "")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    state = item.config._ai_evals
    marker = item.get_closest_marker("eval")
    if marker is None:
        if report.failed:
            state["other_failures"] += 1
        return
    if report.when == "setup" and report.failed:
        run = Run(passed=False, error=f"setup failed: {call.excinfo.value if call.excinfo else report.longrepr}")
    elif report.when == "call":
        if report.passed:
            run = Run(passed=True)
        elif call.excinfo and call.excinfo.errisinstance(AssertionError):
            run = Run(passed=False, reason=str(call.excinfo.value))
        elif report.skipped:
            return
        else:
            run = Run(passed=False, error=f"{call.excinfo.typename}: {call.excinfo.value}" if call.excinfo else "error")
    else:
        return
    key = _group(item)
    critical = marker.kwargs.get("critical", True)
    rate = marker.kwargs.get("min_pass_rate", DEFAULT_MIN_PASS_RATE)
    group = state["groups"].setdefault(key, {"critical": critical, "rate": rate, "runs": []})
    group["runs"].append(run)


def _decisions(config):
    return [
        decide(name, g["runs"], critical=g["critical"], min_pass_rate=g["rate"])
        for name, g in config._ai_evals["groups"].items()
    ]


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    state = session.config._ai_evals
    decisions = _decisions(session.config)
    if not decisions:
        return
    bad = [d for d in decisions if d.verdict != "pass"]
    if exitstatus in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED if bad or state["other_failures"] else pytest.ExitCode.OK
    out = Path(os.environ.get("EVAL_RESULTS_DIR", "results"))
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
    summary = {
        "at": stamp,
        "profile": os.environ.get("EVAL_PROFILE", "production"),
        "target": os.environ.get("EVAL_TARGET", "staging"),
        "tests": [
            {
                "name": d.name, "verdict": d.verdict, "passes": d.passes, "total": d.total, "errors": d.errors,
                "critical": d.critical, "required": d.required, "interval": d.interval, "flaky": d.flaky,
                "runs": [{"passed": r.passed, "error": r.error, "reason": r.reason[:1000]} for r in d.runs],
            }
            for d in decisions
        ],
    }
    (out / f"pytest-{stamp}.json").write_text(json.dumps(summary, indent=2))


def pytest_terminal_summary(terminalreporter, config):
    decisions = _decisions(config)
    if decisions:
        terminalreporter.write_line(format_report("evals", decisions))


# --- fixtures ---------------------------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def calibration_cases(request):
    """The human-labelled answers a cheap judge must agree with: EVAL_CALIBRATION, or ai-evals' own set if present."""
    from .calibration import load_promptfoo_cases

    path = os.environ.get("EVAL_CALIBRATION") or request.config.rootpath / "suites" / "judge-calibration.yaml"
    return load_promptfoo_cases(path) if Path(path).exists() else []


@pytest.fixture(scope="session")
def judge(calibration_cases):
    from .profiles import choose_judge, production_judge, profile

    if profile() == "cheap" and not calibration_cases:
        return production_judge()  # nothing to calibrate against, so no cheaper judge can be trusted
    return choose_judge(calibration_cases)


@pytest.fixture(scope="session")
def rubric(judge):
    """rubric(answer, text, question=None): grades `answer` and fails the run with the judge's reason if it fails."""

    def check(answer: str, text: str, question: str | None = None) -> str:
        grade = judge.grade(text, answer, question)
        assert grade.passed, f"judge ({judge.id}): {grade.reason}"
        return grade.reason

    return check


@pytest.fixture(scope="session")
def site():
    from .sites import SiteChat

    clients: dict[str, SiteChat] = {}

    def get(name: str) -> SiteChat:
        if name not in clients:
            clients[name] = SiteChat(name)
        return clients[name]

    return get
