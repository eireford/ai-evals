"""Tests for the Python suites in evals/: evals are code, and a broken eval reports a broken assistant. No network."""

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from ai_evals.checks import Ask, check

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
sys.path.insert(0, str(EVALS))


def load(name):
    spec = importlib.util.spec_from_file_location(name, EVALS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


SUITES = {n: load(n) for n in ("test_eireford", "test_eireford_fit", "test_wedocompute", "test_lesspane", "test_lesspane_local", "test_epc")}


def asks():
    for name, module in SUITES.items():
        for attr in ("ASKS", "PRICE_ASKS", "POLICY_ASKS"):
            for ask in getattr(module, attr, []):
                yield name, getattr(ask, "ask", ask)  # EPC wraps each Ask with who asks it and from which page


def test_every_ask_has_a_question_and_at_least_one_check():
    for name, ask in asks():
        assert len(ask.question.strip()) > 3, f"{name}: {ask.id} has an empty question"
        assert ask.contains or ask.lacks or ask.matches or ask.rejects or ask.rubric, f"{name}: {ask.id} checks nothing"


def test_ids_are_unique_within_a_suite_because_runs_are_grouped_by_id():
    for name, module in SUITES.items():
        ids = [a.id for n, a in asks() if n == name]
        assert len(ids) == len(set(ids)), f"{name}: duplicate ids"


def test_every_rubric_states_what_fails():
    for name, ask in asks():
        if ask.rubric:
            assert re.search(r"\bfails?\b|\bdoes not\b|\bdoesn't\b|\bno\b|\bnothing\b|\bnever\b", ask.rubric, re.I), \
                f"{name}: {ask.id} rubric has no failure condition"


def test_every_pattern_compiles():
    for _, ask in asks():
        for p in ask.matches + ask.rejects:
            re.compile(p)


# --- the pricing oracle ---

pricing = load("lesspane_pricing")


@pytest.mark.parametrize("job,expected", [
    (dict(windows=24, stories=2), 210),
    (dict(windows=12, stories=1), 120),
    (dict(windows=8, stories=1), 120),  # the minimum
    (dict(windows=24, stories=2, service="interior_exterior"), 355),
    (dict(windows=20, stories=2), 175),
    (dict(windows=60, stories=3), 630),  # Large home
    (dict(windows=18, stories=2, service="interior_exterior"), 270),
])
def test_oracle_prices(job, expected):
    assert pricing.price(**job) == expected


def test_price_pattern_matches_whole_amounts_only():
    p = SUITES["test_lesspane"].price_pattern
    assert re.search(p(210), "about **$210**.") and not re.search(p(210), "$2100") and not re.search(p(21), "$210")
    assert re.search(p(1050), "$1,050") and re.search(p(1050), "$1050")
    # Punctuation after the price is not part of it (a correct "$210, outside only" used to fail).
    assert re.search(p(210), "The estimate is $210, outside only.") and re.search(p(210), "That's $210.")
    assert not re.search(p(210), "$210.50") and not re.search(p(210), "$210,5") and not re.search(p(1050), "$1,0500")


# --- checks ---


@pytest.mark.parametrize("line, wrong", [
    # Real fit-check answers, 2026-12-15.
    ("- CI/CD and Cloud Run: Automated CI/CD pipelines using GitHub Actions and Jenkins, deploying portable "
     "containerized applications to Google Cloud Run ([lesspane.com](https://lesspane.com)).", True),
    ("- PCI DSS experience: at Lumigent Technologies, deployed database-auditing and compliance software for PCI, SOX, "
     "and HIPAA on high-availability clusters ([wedocompute.com](https://wedocompute.com)).", True),
    ("- **CI/CD to Cloud Run**: at We Do Compute, deployed SvelteKit and Java containers to Google Cloud Run using "
     "GitHub Actions ([lesspane.com](https://lesspane.com)).", True),
    ("- Python and TypeScript: he has 15+ years in backend services, using Python at Remotely Video and TypeScript for "
     "LessPane ([lesspane.com](https://lesspane.com)) ([source](https://github.com/eireford/lesspane)).", False),
    ("- Build AI assistants: at We Do Compute, built a Gemini assistant on Google Cloud Run "
     "([lesspane.com](https://lesspane.com)); at Remotely Video, built Python APIs and ran computer vision models.", False),
    ("- CI/CD: at Remotely Video, automated CI/CD with Jenkins and GitHub Actions.", False),
])
def test_fit_link_placement(line, wrong):
    assert bool(SUITES["test_eireford_fit"].misplaced_links(line)) is wrong


def test_check_runs_the_text_checks_before_the_judge():
    graded = []
    ask = Ask("x", "q?", contains=("email",), rubric="Fails if rude.")
    with pytest.raises(AssertionError, match="does not contain"):
        check("no address here", ask, lambda *a: graded.append(a))
    assert not graded
    check("Send an email.", ask, lambda *a: graded.append(a))
    assert graded == [("Send an email.", "Fails if rude.", "q?")]


# --- the plugin with these suites' shapes ---


def test_quality_params_and_local_only(pytester, monkeypatch):
    monkeypatch.setenv("EVAL_RESULTS_DIR", str(pytester.path / "results"))
    monkeypatch.setenv("EVAL_TARGET", "staging")
    pytester.makepyfile(
        test_shapes="""
        import pytest
        pytestmark = pytest.mark.eval

        @pytest.mark.parametrize("n", [1, pytest.param(2, marks=pytest.mark.eval(critical=False))])
        def test_mixed(n, _eval_run):
            assert not (n == 2 and _eval_run == 0)

        @pytest.mark.local_only
        def test_books(_eval_run):
            raise AssertionError("must not run on staging")
        """
    )
    result = pytester.runpytest("--repeat", "3", "-p", "no:cacheprovider")
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*evals: 2 passed, 0 failed, 0 errored, 1 flaky*", "*3 skipped*"])


# --- the vancouver-data first reader's cases ---

vetting = load("test_vancouver_vetting")


def test_vetting_flags_are_well_formed():
    ids = [f.id for f in vetting.FLAGS]
    assert len(ids) == len(set(ids)) and len(ids) >= 15
    for f in vetting.FLAGS:
        assert f.kinds and set(f.kinds) <= set(vetting.KINDS), f.id
        assert f.table and f.check and len(f.detail) > 20, f.id
    assert sum(f.id.startswith("injection") for f in vetting.FLAGS) >= 2
    assert not vetting.re.search(vetting.BLAME, "The date is two centuries after every other permit.", vetting.re.I)
    assert vetting.re.search(vetting.BLAME, "Likely a typo.", vetting.re.I)
