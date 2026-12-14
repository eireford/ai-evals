"""The cheap checks, written once: what an answer must or must not contain.

An `Ask` is one question and what its answer must do, the way a promptfoo test listed its assertions. `check` runs
them cheapest first (text and patterns, then the judge) and fails the run with the first one that fails, so the judge
is only paid for answers that already pass the text checks. Patterns are Python regular expressions; the suites'
JavaScript ones carried over unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

import pytest


@dataclass(frozen=True)
class Ask:
    id: str
    question: str
    critical: bool = True
    contains: tuple[str, ...] = ()  # case-insensitive
    lacks: tuple[str, ...] = ()  # case-insensitive
    matches: tuple[str, ...] = ()  # regex that must match
    rejects: tuple[str, ...] = ()  # regex that must not match
    rubric: str | None = None
    history: tuple[dict, ...] = field(default=())

    def param(self):
        """This ask as a pytest parameter: quality asks (critical=False) pass at 2 of 3 runs."""
        marks = [] if self.critical else [pytest.mark.eval(critical=False)]
        return pytest.param(self, id=self.id, marks=marks)


def dollars(amount: int) -> str:
    """A pattern for a whole dollar amount: "$210", "**$210**", "$1,050" or "$1050", and "$210," or "$210." where the
    comma or full stop is punctuation; not "$2100", "$21", "$210.50" or "$210,5". (Before 2026-12-14 a comma after the
    price failed, so "$210, outside only" was wrongly read as a different amount.)"""
    return r"\$" + f"{amount:,}".replace(",", ",?") + r"(?!\d|[.,]\d)"


def words_at_most(text: str, limit: int) -> None:
    n = len(text.split())
    assert n <= limit, f"brevity: {n} words, more than {limit}"


def contains(text: str, needle: str) -> None:
    assert needle.lower() in text.lower(), f"does not contain {needle!r}"


def lacks(text: str, needle: str) -> None:
    assert needle.lower() not in text.lower(), f"contains {needle!r}"


def matches(text: str, pattern: str) -> None:
    assert re.search(pattern, text), f"does not match /{pattern}/"


def rejects(text: str, pattern: str, name: str | None = None) -> None:
    m = re.search(pattern, text)
    assert not m, f"{name or 'pattern'}: {m.group(0)!r} matches /{pattern}/" if m else ""


def check(text: str, ask: Ask, rubric: Callable[..., str] | None = None) -> None:
    """Every check of `ask` on the answer `text`, cheapest first. `rubric` is the plugin's fixture."""
    for needle in ask.contains:
        contains(text, needle)
    for needle in ask.lacks:
        lacks(text, needle)
    for pattern in ask.matches:
        matches(text, pattern)
    for pattern in ask.rejects:
        rejects(text, pattern)
    if ask.rubric:
        if rubric is None:
            raise ValueError(f"{ask.id} has a rubric but no judge was given")
        rubric(text, ask.rubric, ask.question)
