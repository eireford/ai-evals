"""Calibrate a judge from the command line:

    python -m ai_evals.calibrate vertex:gemini-3.5-flash [--cases suites/judge-calibration.yaml] [--runs 2]

Exits 0 if the judge agrees with every human verdict on every run, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys

from .calibration import load_promptfoo_cases, run_gate
from .judge import from_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ai_evals.calibrate")
    parser.add_argument("judge", help="vertex:<model> or ollama:<model>")
    parser.add_argument("--cases", default="suites/judge-calibration.yaml")
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args(argv)
    cases = load_promptfoo_cases(args.cases)
    result = run_gate(from_id(args.judge), cases, runs=args.runs)
    agreed = result.cases - len(result.disagreements)
    print(f"{result.judge}: {agreed} of {result.cases} human verdicts matched on every run ({args.runs} runs)")
    for name, why in result.disagreements:
        print(f"  ✗ {name}: {why[:300]}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
