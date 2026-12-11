"""The operations demo client: policy sections, replaced versions, and the context the RAG metrics grade. No network."""

import json

import httpx

from ai_evals.ops_agent import NO_CITATIONS, OpsAgent, load_sections

POLICY = """---
title: Fees
document: fees
version: {v}
{extra}---

<!-- generated -->

# Fees

We Do Compute is me, Eire Ford: “I” means me.

## Late fee

{late}
"""


def write(tmp_path, name, v, late, extra=""):
    (tmp_path / name).write_text(POLICY.format(v=v, extra=extra, late=late))


def test_sections_are_the_versions_in_force_on_the_day_and_keep_the_opening(tmp_path):
    write(tmp_path, "fees.md", 2, "No late fees.", extra="effective: 2026-12-11\n")
    write(tmp_path, "fees.v1.md", 1, "A $10 late fee.", extra="replaced: 2026-12-11\n")
    assert load_sections(tmp_path, as_of="2026-12-10")["Fees: Late fee"] == "A $10 late fee."
    sections = load_sections(tmp_path, as_of="2026-12-11")
    assert sections["Fees: Late fee"] == "No late fees."
    assert sections["Fees"] == "We Do Compute is me, Eire Ford: “I” means me."
    assert "generated" not in json.dumps(sections)


def backend(citations, approvals=()):
    def handler(request):
        if request.url.path == "/api/ops/sandboxes":
            return httpx.Response(200, json={"sandbox": {"id": "s1"}})
        done = {"type": "done", "model": "claude-haiku-5-5",
                "run": {"summary": "No fee.", "citations": citations},
                "sandbox": {"approvals": list(approvals)}}
        return httpx.Response(200, text=json.dumps(done) + "\n")
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_context_is_each_documents_opening_then_each_cited_section(tmp_path, monkeypatch):
    write(tmp_path, "fees.md", 2, "No late fees.")
    monkeypatch.setenv("EVAL_OPS_POLICIES", str(tmp_path))
    run = OpsAgent(client=backend([{"title": "Fees: Late fee", "cited_text": "No late"}] * 2)).run("late?")
    assert run.cited_titles == ["Fees: Late fee"]
    assert run.context == ["Fees (opening):\nWe Do Compute is me, Eire Ford: “I” means me.", "Fees: Late fee:\nNo late fees."]
    assert run.approvals == 0


def test_no_citations_is_graded_as_nothing_cited(tmp_path, monkeypatch):
    monkeypatch.setenv("EVAL_OPS_POLICIES", str(tmp_path))
    assert OpsAgent(client=backend([])).run("late?").context == [NO_CITATIONS]


def test_the_calibrated_faithfulness_rubric_is_the_one_the_suite_builds():
    from ai_evals.calibration import load_promptfoo_cases
    from ai_evals.ops_agent import FAITHFULNESS

    cases = [c for c in load_promptfoo_cases("suites/judge-calibration.yaml") if "ops faithfulness" in c.name]
    assert len(cases) == 5 and sorted(c.should_pass for c in cases) == [False, False, False, True, True]
    assert all(c.rubric.startswith(FAITHFULNESS) and "Tech support policies: Rates:" in c.rubric for c in cases)
