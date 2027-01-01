"""Unit tests for the ai_evals package. No network: the site client gets a fake transport, judges are fakes."""

import json
from pathlib import Path

import httpx
import pytest

from ai_evals.sites import SITES
from ai_evals import Case, Grade, JudgeError, Run, SiteChat, SiteError, decide, load_promptfoo_cases, run_gate, wilson
from ai_evals.judge import parse_verdict

ROOT = Path(__file__).resolve().parent.parent

# --- stats: same numbers as scripts/stats.mjs ---


@pytest.mark.parametrize(
    "passes,total,expected",
    [
        (3, 3, (0.43850, 1.0)),
        (5, 5, (0.56551, 1.0)),
        (2, 3, (0.20765, 0.93851)),
        (0, 3, (0.0, 0.56149)),
    ],
)
def test_wilson_matches_the_js_runner(passes, total, expected):
    lo, hi = wilson(passes, total)
    assert lo == pytest.approx(expected[0], abs=1e-4)
    assert hi == pytest.approx(expected[1], abs=1e-4)


def test_critical_needs_every_run_and_quality_two_of_three():
    mixed = [Run(True), Run(False, reason="wrong"), Run(True)]
    assert decide("c", mixed, critical=True).verdict == "fail"
    assert decide("q", mixed, critical=False).verdict == "pass"
    assert decide("q", mixed, critical=False).flaky


def test_a_run_that_errored_is_not_a_failed_answer():
    runs = [Run(True), Run(False, error="HTTP 503"), Run(True)]
    assert decide("c", runs).verdict == "error"
    assert decide("c", runs + [Run(False, reason="wrong")]).verdict == "fail"


# --- judge verdicts ---


def test_verdict_parsing():
    assert parse_verdict('{"reason": "Says expected.", "pass": true}') == Grade(True, "Says expected.")
    assert parse_verdict('```json\n{"pass": false, "reason": "Says finished."}\n```').passed is False


@pytest.mark.parametrize(
    "reply",
    [
        '{"reason": "string", "pass": true}',  # the template echoed back (seen from a local model, 2026-12-10)
        '{"reason": "ok", "pass": "yes"}',
        "I think it passes.",
        '{"reason": "ok", "pass": tru',
    ],
)
def test_a_malformed_verdict_is_an_error_not_a_grade(reply):
    with pytest.raises(JudgeError):
        parse_verdict(reply)


# --- calibration ---


def test_loads_the_calibration_suite():
    cases = load_promptfoo_cases(ROOT / "suites" / "judge-calibration.yaml")
    assert len(cases) >= 29
    assert {c.should_pass for c in cases} == {True, False}
    assert all(c.rubric and c.answer for c in cases)


class FakeJudge:
    id = "fake"

    def __init__(self, verdicts):
        self.verdicts = verdicts

    def grade(self, rubric, answer, question=None):
        v = self.verdicts[answer]
        if isinstance(v, Exception):
            raise v
        return Grade(v, "because")


def test_the_gate_needs_every_verdict_right_on_every_run():
    cases = [Case("good", "a", "r", True), Case("bad", "b", "r", False)]
    assert run_gate(FakeJudge({"a": True, "b": False}), cases).passed
    assert not run_gate(FakeJudge({"a": True, "b": True}), cases).passed
    assert not run_gate(FakeJudge({"a": True, "b": JudgeError("malformed")}), cases).passed


# --- sites ---


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_site_reply_and_lesspane_history(monkeypatch):
    monkeypatch.setenv("EVAL_MIN_INTERVAL_MS", "0")
    monkeypatch.setitem(SITES["lesspane"].targets, "staging", "https://staging.example")
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"reply": "About $150."})

    chat = SiteChat("lesspane", target="staging", client=client(handler))
    reply = chat.ask("And with screens?", history=[{"role": "user", "text": "12 windows?"}])
    assert reply.text == "About $150."
    assert chat.url == "https://staging.example/api/chat"
    assert seen[0]["messages"][-1] == {"role": "user", "text": "And with screens?"}
    assert len(seen[0]["messages"]) == 2


def test_an_http_error_is_never_an_answer(monkeypatch):
    monkeypatch.setenv("EVAL_MIN_INTERVAL_MS", "0")
    for site in ("wedocompute", "eireford"):
        monkeypatch.setitem(SITES[site].targets, "staging", "https://staging.example")
    chat = SiteChat("wedocompute", target="staging", client=client(lambda r: httpx.Response(503, json={"detail": "down"})))
    with pytest.raises(SiteError, match="HTTP 503: down"):
        chat.ask("Hi")
    empty = SiteChat("eireford", target="staging", client=client(lambda r: httpx.Response(200, json={"response": " "})))
    with pytest.raises(SiteError, match="no reply"):
        empty.ask("Hi")


# --- the pytest plugin ---

pytest_plugins = ["pytester"]


def test_plugin_decides_each_eval_from_all_its_runs(pytester, monkeypatch):
    monkeypatch.setenv("EVAL_RESULTS_DIR", str(pytester.path / "results"))
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.eval(critical=False)
        def test_quality(_eval_run):
            assert _eval_run != 1, "second run was worse"

        @pytest.mark.eval
        def test_critical(_eval_run):
            assert True
        """
    )
    result = pytester.runpytest("--repeat", "3", "-p", "no:cacheprovider")
    assert result.ret == 0  # the quality test passed 2 of 3
    result.stdout.fnmatch_lines(["*evals: 2 passed, 0 failed, 0 errored, 1 flaky*"])
    summary = json.loads(next((pytester.path / "results").glob("pytest-*.json")).read_text())
    assert {t["name"].split("::")[-1]: t["verdict"] for t in summary["tests"]} == {"test_quality": "pass", "test_critical": "pass"}


def test_plugin_fails_a_flaky_critical_eval_and_counts_errors_apart(pytester, monkeypatch):
    monkeypatch.setenv("EVAL_RESULTS_DIR", str(pytester.path / "results"))
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.eval
        def test_critical(_eval_run):
            assert _eval_run != 2

        @pytest.mark.eval
        def test_site_down(_eval_run):
            raise RuntimeError("HTTP 503")
        """
    )
    result = pytester.runpytest("--repeat", "3", "-p", "no:cacheprovider")
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*evals: 0 passed, 1 failed, 1 errored, 1 flaky*"])


def test_plugin_leaves_ordinary_tests_alone(pytester):
    pytester.makepyfile("def test_plain():\n    assert False\n")
    assert pytester.runpytest("-p", "no:cacheprovider").ret == 1


def test_deepeval_gets_the_same_judge():
    pytest.importorskip("deepeval")
    from ai_evals import GeminiJudge, OllamaJudge
    from ai_evals.deepeval_judge import deepeval_model

    assert type(deepeval_model(GeminiJudge("gemini-3.5-flash"))).__name__ == "GeminiModel"
    assert type(deepeval_model(OllamaJudge("gemma4:latest"))).__name__ == "OllamaModel"
