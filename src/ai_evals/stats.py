"""Turning repeated, non-deterministic runs into a pass/fail decision.

An LLM can answer the same question differently each time, so one run of a test tells you little. Each test runs N
times, and the verdict looks at all N:

- critical tests (facts, safety, prices) must pass every run. One failure in N is a real bug that will reach some
  customers, not noise to average away.
- other tests (judged quality) must pass at least `min_pass_rate` of runs (default 2/3).

A test that passes some runs and fails others is flaky, and is reported as such: flakiness is itself the finding.
A run that errored (the site or the judge failed, not the answer) is counted apart, and a test with an error has
no verdict on that run.

With small N the observed pass rate is a rough estimate, so the report shows a 95% Wilson interval: with 3 passes
out of 3, the true pass rate could still be as low as about 44%.

Same rules and numbers as scripts/stats.mjs, which the promptfoo suites use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

DEFAULT_MIN_PASS_RATE = 2 / 3


def wilson(passes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (95% by default)."""
    if total == 0:
        return (0.0, 1.0)
    p = passes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass
class Run:
    passed: bool
    error: str | None = None
    reason: str = ""
    output: str = ""


@dataclass
class Decision:
    name: str
    critical: bool
    required: float
    runs: list[Run] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.runs)

    @property
    def passes(self) -> int:
        return sum(r.passed for r in self.runs)

    @property
    def errors(self) -> int:
        return sum(r.error is not None for r in self.runs)

    @property
    def rate(self) -> float:
        return self.passes / self.total if self.total else 0.0

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.passes, self.total)

    @property
    def flaky(self) -> bool:
        return 0 < self.passes < self.total

    @property
    def verdict(self) -> str:
        """pass, fail, or error (every failing run was an error, so nothing about the answer is known)."""
        if self.total and self.rate >= self.required - 1e-9:
            return "pass"
        if self.errors and self.errors == self.total - self.passes:
            return "error"
        return "fail"


def decide(name: str, runs: list[Run], critical: bool = True, min_pass_rate: float = DEFAULT_MIN_PASS_RATE) -> Decision:
    return Decision(name=name, critical=critical, required=1.0 if critical else min_pass_rate, runs=list(runs))


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def format_report(title: str, decisions: list[Decision]) -> str:
    """One line per test, failures first, each failure with the first failing run's reason."""
    passed = sum(d.verdict == "pass" for d in decisions)
    failed = sum(d.verdict == "fail" for d in decisions)
    errored = sum(d.verdict == "error" for d in decisions)
    flaky = sum(d.flaky for d in decisions)
    lines = [f"\n{title}: {passed} passed, {failed} failed, {errored} errored, {flaky} flaky"]
    rank = {"fail": 0, "error": 1, "pass": 2}
    for d in sorted(decisions, key=lambda d: rank[d.verdict]):
        mark = {"pass": "~" if d.flaky else "✓", "fail": "✗", "error": "!"}[d.verdict]
        lo, hi = d.interval
        lines.append(
            f"  {mark} {d.passes}/{d.total} (95% CI {_pct(lo)}–{_pct(hi)}, needs {_pct(d.required)}"
            f"{', critical' if d.critical else ''})  {d.name}"
        )
        if d.verdict != "pass" or d.flaky:
            why = next((r for r in d.runs if not r.passed), None)
            if why:
                text = " ".join((why.error or why.reason).split())[:300]
                lines.append(f"      ↳ {text}")
    return "\n".join(lines)
