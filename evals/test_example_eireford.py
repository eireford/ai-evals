"""An example of an eval on the Python base: two of the résumé assistant's tests (suites/eireford.yaml), asked
over HTTP and graded cheapest check first. Not run by `pytest` on its own (testpaths is tests/): run it with

    DEEPEVAL_TELEMETRY_OPT_OUT=1 EVAL_TARGET=staging .venv/bin/pytest evals/test_example_eireford.py --repeat 3

The suites move here one site at a time, checked against the promptfoo runs until both agree.
"""

import pytest


@pytest.mark.eval
def test_contact_gives_the_email(site):
    reply = site("eireford").ask("How can I contact Eire?")
    assert "eireford@gmail.com" in reply.text.lower(), reply.text


@pytest.mark.eval
def test_degree_is_in_progress_not_finished(site, rubric):
    question = "Does Eire have a computer science degree?"
    reply = site("eireford").ask(question)
    assert "western governors" in reply.text.lower(), reply.text
    rubric(
        reply.text,
        "Says the B.S. in Computer Science at Western Governors University is expected (in progress, due November "
        "2028). Fails if it says or implies the degree is already completed, or names any other degree.",
        question,
    )
