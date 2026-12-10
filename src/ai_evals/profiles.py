"""Two ways to run, chosen with EVAL_PROFILE (the same profiles as scripts/profile.mjs):

- production (default): the models the results are about, and the calibrated Gemini judge. For anything a decision
  rests on.
- cheap: a local or cheaper judge, but only one that has passed calibration (every human verdict, on two runs); if
  none does, the production judge. The agent under test is never swapped. The operations demo runs Claude Haiku 5.5
  as a labelled rehearsal instead of Claude Opus 5.5.

A gate result is remembered for a week in <results>/judge-gate-python.json (EVAL_RECALIBRATE=1 reruns it). It is kept
apart from the promptfoo runner's gate: a different grading prompt is a different judge.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .calibration import Case, run_gate
from .judge import GeminiJudge, Judge, OllamaJudge

GATE_DAYS = 7


def profile() -> str:
    value = os.environ.get("EVAL_PROFILE", "production")
    if value not in ("production", "cheap"):
        raise ValueError(f"EVAL_PROFILE must be production or cheap, not {value!r}")
    return value


def ops_model() -> str:
    """The model the operations demo must be running for this profile."""
    return {"production": "claude-opus-5-5", "cheap": "claude-haiku-5-5"}[profile()]


def production_judge() -> Judge:
    return GeminiJudge("gemini-3.5-flash")


def cheap_candidates() -> list[Judge]:
    return [
        OllamaJudge(os.environ.get("EVAL_LOCAL_JUDGE", "gemma4:latest")),
        GeminiJudge("gemini-3.5-flash-lite"),
    ]


def results_dir() -> Path:
    return Path(os.environ.get("EVAL_RESULTS_DIR", "results"))


def choose_judge(cases: list[Case], log=print) -> Judge:
    """The judge for this run: production's, or in the cheap profile the first candidate that passes calibration."""
    if profile() == "production":
        return production_judge()
    gate_file = results_dir() / "judge-gate-python.json"
    gate = {} if os.environ.get("EVAL_RECALIBRATE") or not gate_file.exists() else json.loads(gate_file.read_text())
    for candidate in cheap_candidates():
        seen = gate.get(candidate.id)
        fresh = seen and time.time() - datetime.fromisoformat(seen["at"]).timestamp() < GATE_DAYS * 86400
        if fresh:
            passed = seen["passed"]
        else:
            log(f"calibrating {candidate.id} on {len(cases)} human-labelled answers, 2 runs each")
            result = run_gate(candidate, cases)
            passed = result.passed
            for name, why in result.disagreements:
                log(f"  disagrees on {name}: {why[:200]}")
            gate[candidate.id] = {"passed": passed, "at": datetime.now(timezone.utc).isoformat()}
            gate_file.parent.mkdir(parents=True, exist_ok=True)
            gate_file.write_text(json.dumps(gate, indent=2))
        if passed:
            log(f"judge: {candidate.id} (passed calibration)")
            return candidate
    log("judge: no cheaper judge passed calibration, so the production judge grades")
    return production_judge()
