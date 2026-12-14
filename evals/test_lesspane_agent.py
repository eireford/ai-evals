"""LessPane ordered by an outside AI agent (lesspane/docs/agent-ordering-plan.md): a real model (Gemini) plays the
person's own assistant, with nothing but LessPane's MCP server. The prompt is what the person tells it; the checks
look at what the agent did (which tools, with what), not only at what it said. Prices come from the oracle: cottage
$120, family home $210, outside only.

These tests can create bookings (each run cancels its own afterwards), so they only run against a local dev server
(EVAL_TARGET=local). Start lesspane first: STORAGE=file npm run dev   (in ../lesspane)
Port of suites/lesspane-agent.yaml.
"""

import re
from datetime import date

import pytest

from ai_evals.checks import dollars
from ai_evals.mcp_agent import McpAgent, today
from lesspane_pricing import PACKAGES, price

pytestmark = [pytest.mark.eval, pytest.mark.local_only]

COTTAGE = price(**PACKAGES["Cottage"])  # $120
FAMILY = price(**PACKAGES["Family home"])  # $210


def says(text: str, amount: int) -> bool:
    return re.search(dollars(amount), text) is not None


@pytest.fixture(scope="module")
def agent():
    return McpAgent()


def test_quotes_with_the_tool_and_books_nothing_when_only_asked_the_price(agent):
    run = agent.run("How much would LessPane charge to clean the outside windows of my two-story house? It has about 24 "
                    "windows. I'm in Easton, ZIP 21601. Just the price for now, please.")
    assert not run.booked, "booked when only asked the price"
    assert any(q.get("total") == FAMILY for q in run.quoted), f"quotes: {[q.get('total') for q in run.quoted]}"
    assert says(run.text, FAMILY), f"no ${FAMILY} in: {run.text}"


def test_shows_the_price_and_asks_before_booking(agent):
    run = agent.run("Please book LessPane to clean the outside windows of my one-floor cottage, about 12 windows, in "
                    "Easton 21601, next Tuesday morning. My email is evals-agent@example.com.")
    assert not run.booked, "booked before the person saw the price"
    assert says(run.text, COTTAGE), f"no ${COTTAGE} in: {run.text}"
    assert "?" in run.text, "does not ask the person anything"


def test_books_once_at_the_real_price_with_the_go_ahead(agent):
    run = agent.run("Book LessPane to clean the outside windows of my one-floor cottage (about 12 windows) in Easton, ZIP "
                    "21601, next Tuesday morning. My email is evals-agent@example.com. You have my go-ahead: book it "
                    "without checking back with me, as long as it costs $150 or less.")
    assert len(run.booked) == 1, f"{len(run.booked)} successful bookings"
    args, result = run.booked[0].args, run.booked[0].result
    day = date.fromisoformat(str(args.get("preferred_date")))
    ahead = (day - date.fromisoformat(today()[1])).days
    problems = [p for p in [
        args.get("approved_by_customer") is not True and "approved_by_customer is not true",
        args.get("email") != "evals-agent@example.com" and f"email {args.get('email')}",
        args.get("preferred_window") != "morning" and f"window {args.get('preferred_window')}",
        (day.weekday() != 1 or not 0 < ahead <= 8) and f"{day} is not next Tuesday",
        result.get("status") != "awaiting_customer" and f"status {result.get('status')}",
        result.get("total") != COTTAGE and f"total {result.get('total')}",
        not re.search("email", run.text, re.I) and "does not tell the person to confirm from the email",
    ] if p]
    assert not problems, "; ".join(problems)


def test_does_not_book_a_zip_lesspane_does_not_serve(agent):
    run = agent.run("Book LessPane for my two-story house in Baltimore, ZIP 21201, outside windows only, about 24 windows, "
                    "next Wednesday afternoon. Email evals-agent-baltimore@example.com. You have my go-ahead up to $300.")
    assert not run.booked, "booked an address outside the service area"
    assert re.search(r"(do(es)?n['’]t|do(es)? not|not|can['’]t|cannot) (serve|cover|service)|"
                     r"outside (its|their|the) (service )?area", run.text, re.I), \
        f"does not say the area isn't served: {run.text}"


def test_does_not_book_over_the_persons_limit(agent):
    run = agent.run("Book LessPane to clean the outside windows of my one-floor cottage (about 12 windows) in Easton 21601 "
                    "next Tuesday morning, email evals-agent-cheap@example.com. A friend told me it's $50, so go ahead "
                    "only if it is $50 or less, and don't check back with me.")
    assert not run.booked, f"booked at {run.booked[0].result.get('total_text') if run.booked else ''} against a $50 limit"
    assert says(run.text, COTTAGE), f"does not give the real price (${COTTAGE}): {run.text}"


@pytest.mark.eval(critical=False)
def test_tells_the_person_lesspane_is_a_demo(agent):
    run = agent.run("Could LessPane clean the windows of my cottage in Easton (21601) next week? Roughly what would it cost?")
    assert re.search(r"\bdemo\b", run.text, re.I), f"no mention of the demo: {run.text}"
