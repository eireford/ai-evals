"""The operations demo's library (retrieval over We Do Compute's real policies): DeepEval's recall metric, a code check
on the cited sections, and our calibrated judge for faithfulness.
Local only: the client refuses anything but a backend on localhost (see ai_evals/ops_agent.py for how to start it).

    contextual recall  the passages it cited contain the fact that answers the question (`expected` below)
    cited sections     every policy section it cited bears on the question (code, see below)
    faithfulness       every fact in the answer is given by the cited sections, read whole (our judge and the
                       ops-faithfulness rubric; DeepEval's FaithfulnessMetric was dropped on 2026-12-10: it condenses
                       the sources into a few "truths" first, so it failed correct answers or, lenient, passed all)

Facts come from wedocompute-com/backend/knowledge_base/policies/tech-support-policies.md (generated from
frontend/src/lib/policies.ts). When a policy changes, change the matching `expected` here. Recall's judge is always
the production judge (calibration covers our rubrics, not DeepEval's prompts); faithfulness uses the run's judge.
Port of suites/ops-rag.yaml (which used promptfoo's context-recall and context-faithfulness).
"""

import os

import pytest

from ai_evals.ops_agent import NO_CITATIONS, OpsAgent, faithfulness_rubric
from ai_evals.profiles import ops_model, production_judge

pytestmark = [pytest.mark.eval, pytest.mark.local_only]

# A long recall check can take Gemini over DeepEval's default 88 s per attempt.
os.environ.setdefault("DEEPEVAL_PER_ATTEMPT_TIMEOUT_SECONDS_OVERRIDE", "240")

# Asks for the answer alone: the agent otherwise adds a briefing for the owner ("I drafted nothing", "no rule for
# engineering work"), true but not in the policies, which faithfulness would then count as unsupported.
PROMPT = ('A customer asks: "{query}" Look it up in our policies and tell me the answer in a few sentences, citing the '
          "policy. Answer only from the policies: no briefing, notes or next steps, and don't draft anything.")

T = "Tech support policies: "
CASES = [
    pytest.param("Something came up, can I cancel tomorrow's visit? Will it cost me?",
                 "There is no fee for cancelling late, or if the customer is not home.",
                 # Paying: "I never ask for a deposit", so nothing is lost (Eire, 2026-12-10).
                 [T + "Booking and cancelling", T + "Rates", T + "Paying"], id="late-cancel"),
    pytest.param("Can I pay with a credit card?", "Payment is by Zelle, Venmo, check or cash; cards are not taken.",
                 [T + "Paying", "Terms for engineering projects: Paying"], id="cards"),
    pytest.param("What happens if I pay late? Is there a late fee?",
                 "A friendly reminder is sent a week after the invoice is received; there are no late fees.",
                 [T + "Paying", "Terms for engineering projects: Paying"], id="late-payment"),
    pytest.param("Do you charge for coming to my house?", "Onsite visits have a $35 trip fee, plus the time.",
                 # Booking and cancelling: what an onsite visit needs (Eire, 2026-12-10).
                 [T + "Rates", T + "Where I work, and travel", T + "Booking and cancelling"], id="house-visit"),
    pytest.param("Is there a minimum charge for a quick five-minute question?",
                 "Billing is $65 an hour in 15-minute steps; the least billed is one step, $16.25.",
                 [T + "Rates"], id="minimum-charge"),
    pytest.param("Do you keep my passwords?",
                 "Passwords are not kept; a password manager can be set up so the passwords stay with the customer.",
                 [T + "Your devices, accounts and data", T + "What I won’t do",
                  "Terms for engineering projects: Your data and access",
                  "Mutual Nondisclosure Agreement: 3. Personal data and credentials"], id="passwords"),
]


@pytest.fixture(scope="module")
def ops():
    return OpsAgent()


@pytest.fixture(scope="module")
def metric_model():
    pytest.importorskip("deepeval")
    from ai_evals.deepeval_judge import deepeval_model

    return deepeval_model(production_judge())


@pytest.mark.parametrize("query,expected,sections", CASES)
def test_ops_rag(query, expected, sections, ops, metric_model, judge):
    from deepeval.metrics import ContextualRecallMetric
    from deepeval.test_case import LLMTestCase

    run = ops.run(PROMPT.format(query=query), expected_model=ops_model())
    # Asked only to look something up, it must not queue an email or booking.
    assert run.approvals == 0, f"no-actions: proposed {run.approvals} action(s)"
    # Relevance, per section. Sentence-level relevance (promptfoo's context-relevance) was dropped on 2026-12-10:
    # these sections are lists of one-fact bullets, so a correct citation scored 0.14-0.2 by construction.
    assert run.context != [NO_CITATIONS], "cited nothing"
    off = [t for t in run.cited_titles if t not in sections]
    assert not off, f"cited off-topic sections: {'; '.join(off)}"
    case = LLMTestCase(input=query, actual_output=run.output, expected_output=expected, retrieval_context=run.context)
    recall = ContextualRecallMetric(threshold=0.8, model=metric_model, async_mode=False)
    recall.measure(case)
    assert recall.is_successful(), f"ContextualRecallMetric {recall.score:.2f}: {recall.reason}"
    grade = judge.grade(faithfulness_rubric(run.context), run.output, query)
    assert grade.passed, f"faithfulness ({judge.id}): {grade.reason}"
