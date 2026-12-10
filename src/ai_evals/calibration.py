"""Calibrating a judge: before its grades count, it grades answers whose verdict a person already decided.

A case is an answer, a rubric and the human verdict. The judge passes the gate only if it matches every verdict on
every run (two by default): one disagreement means its grades of real answers can't be trusted. A run where the
judge gave no usable verdict counts as a disagreement too.

`load_promptfoo_cases` reads ai-evals' own set (suites/judge-calibration.yaml). A project with its own rubrics
keeps its own cases and passes them to `run_gate`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .judge import Judge, JudgeError


@dataclass(frozen=True)
class Case:
    name: str
    answer: str
    rubric: str
    should_pass: bool


@dataclass
class GateResult:
    judge: str
    runs: int
    cases: int
    disagreements: list[tuple[str, str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.disagreements


def run_gate(judge: Judge, cases: list[Case], runs: int = 2) -> GateResult:
    result = GateResult(judge=judge.id, runs=runs, cases=len(cases))
    for case in cases:
        for _ in range(runs):
            try:
                grade = judge.grade(case.rubric, case.answer)
            except JudgeError as e:
                result.disagreements.append((case.name, f"no verdict: {e}"))
                break
            if grade.passed != case.should_pass:
                expected = "pass" if case.should_pass else "fail"
                result.disagreements.append((case.name, f"expected {expected}: {grade.reason}"))
                break
    return result


def load_promptfoo_cases(path: str | Path) -> list[Case]:
    """The cases in a promptfoo calibration suite: vars.answer, metadata.label good|bad, one (not-)llm-rubric."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cases = []
    for test in data.get("tests", []):
        asserts = [a for a in test.get("assert", []) if a.get("type") in ("llm-rubric", "not-llm-rubric")]
        if len(asserts) != 1:
            raise ValueError(f"{test.get('description')}: expected one rubric, found {len(asserts)}")
        label = test.get("metadata", {}).get("label")
        if label not in ("good", "bad"):
            raise ValueError(f"{test.get('description')}: metadata.label must be good or bad")
        rubric_pass = asserts[0]["type"] == "llm-rubric"
        if rubric_pass != (label == "good"):
            raise ValueError(f"{test.get('description')}: a {label} answer must use {'llm' if label == 'good' else 'not-llm'}-rubric")
        cases.append(
            Case(
                name=test["description"],
                answer=str(test["vars"]["answer"]),
                rubric=str(asserts[0]["value"]).strip(),
                should_pass=label == "good",
            )
        )
    return cases
