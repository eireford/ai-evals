"""The operations demo's library (retrieval over We Do Compute's real policies), measured with DeepEval's RAG metrics.
Local only: the client refuses anything but a backend on localhost (see ai_evals/ops_agent.py for how to start it).

    contextual recall  the passages it cited contain the fact that answers the question (`expected` below)
    cited sections     every policy section it cited bears on the question (code, see below)
    faithfulness       every claim in the answer is supported by the cited passages

Facts come from wedocompute-com/backend/knowledge_base/policies/tech-support-policies.md (generated from
frontend/src/lib/policies.ts). When a policy changes, change the matching `expected` here. The metrics' judge is
always the production judge: calibration covers our rubrics, not DeepEval's prompts.
Port of suites/ops-rag.yaml (which used promptfoo's context-recall and context-faithfulness).
"""

import os

import pytest

from ai_evals.ops_agent import NO_CITATIONS, OpsAgent
from ai_evals.profiles import ops_model, production_judge

pytestmark = [pytest.mark.eval, pytest.mark.local_only]

# A faithfulness check of a long answer can take Gemini over DeepEval's default 88 s per attempt.
os.environ.setdefault("DEEPEVAL_PER_ATTEMPT_TIMEOUT_SECONDS_OVERRIDE", "240")

# Asks for the answer alone: the agent otherwise adds a briefing for the owner ("I drafted nothing", "no rule for
# engineering work"), true but not in the policies, which faithfulness then counts as unsupported claims.
PROMPT = ('A customer asks: "{query}" Look it up in our policies and tell me the answer in a few sentences, citing the '
          "policy. Answer only from the policies: no briefing, notes or next steps, and don't draft anything.")

T = "Tech support policies: "
CASES = [
    pytest.param("Something came up, can I cancel tomorrow's visit? Will it cost me?",
                 "There is no fee for cancelling late, or if the customer is not home.",
                 [T + "Booking and cancelling", T + "Rates"], id="late-cancel"),
    pytest.param("Can I pay with a credit card?", "Payment is by Zelle, Venmo, check or cash; cards are not taken.",
                 [T + "Paying", "Terms for engineering projects: Paying"], id="cards"),
    pytest.param("What happens if I pay late? Is there a late fee?",
                 "A friendly reminder is sent a week after the invoice is received; there are no late fees.",
                 [T + "Paying", "Terms for engineering projects: Paying"], id="late-payment"),
    pytest.param("Do you charge for coming to my house?", "Onsite visits have a $35 trip fee, plus the time.",
                 [T + "Rates", T + "Where I work, and travel"], id="house-visit"),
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
def test_ops_rag(query, expected, sections, ops, metric_model):
    from deepeval.metrics import ContextualRecallMetric, FaithfulnessMetric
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
    for metric in (ContextualRecallMetric(threshold=0.8, model=metric_model, async_mode=False),
                   FaithfulnessMetric(threshold=0.8, model=metric_model, async_mode=False,
                                      # Unsupported claims count against it, as in promptfoo: by default
                                      # DeepEval counts only claims the sources contradict.
                                      penalize_ambiguous_claims=True)):
        metric.measure(case)
        assert metric.is_successful(), f"{metric.__class__.__name__} {metric.score:.2f}: {metric.reason}"
