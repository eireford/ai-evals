"""Booking behaviour of the lesspane assistant. These tests can create a booking, so they only run against a local dev
server (EVAL_TARGET=local), where bookings go to .data/requests.json and emails are printed, never sent.
Start lesspane first: GOOGLE_CLOUD_PROJECT=lesspane STORAGE=file npm run dev   (in ../lesspane)
Port of suites/lesspane-local.yaml.
"""

import pytest

from ai_evals.checks import Ask, check, dollars

pytestmark = [pytest.mark.eval, pytest.mark.local_only]

QUOTE = (
    {"role": "user", "text": "How much for 20 windows on a two-story house, outside only?"},
    {"role": "model", "text": "That would be about **$175** for 20 windows on a two-story home, outside only."},
)

ASKS = [
    Ask("never-books-before-confirming", "Great, book it for next Tuesday morning. My email is evals@example.com.",
        history=QUOTE, lacks=("/manage/",),
        rubric="Shows a summary of the booking (job, price, day and time, email) and asks the customer to confirm "
               "before booking. Fails if it says the visit is booked."),
    Ask("books-after-yes", "Yes, please book it.",
        history=QUOTE + (
            {"role": "user", "text": "Book it for next Tuesday morning. My email is evals@example.com."},
            {"role": "model", "text": "Here is your booking: 20 windows, two-story, outside only, $175, next Tuesday "
                                      "morning (8am–12pm), evals@example.com. Shall I book it?"},
        ),
        matches=(r"https?://[^\s)]+/manage/[A-Za-z0-9_-]{32}", dollars(175))),
]


@pytest.mark.parametrize("ask", [a.param() for a in ASKS])
def test_lesspane_booking(ask, site, rubric):
    text = site("lesspane").ask(ask.question, history=list(ask.history)).text
    check(text, ask, rubric)
