"""A shared base for evaluating AI assistants.

- `judge`: a judge that grades an answer against a rubric (Gemini on Vertex AI, or a local Ollama model).
- `calibration`: the gate a judge must pass first (agree with every human verdict).
- `stats`: repeated runs to a verdict (critical: every run; quality: 2 of 3), flaky detection, Wilson intervals.
- `profiles`: production and cheap runs (EVAL_PROFILE).
- `sites`: the three sites' chat endpoints, paced under their rate limits.
- `pytest_plugin`: `@pytest.mark.eval`, repeats (EVAL_REPEAT), the verdict report and the exit status.
- `deepeval_judge`: the same judge for DeepEval's metrics (extra `deepeval`).
"""

from .calibration import Case, GateResult, load_promptfoo_cases, run_gate
from .judge import GeminiJudge, Grade, Judge, JudgeError, OllamaJudge, from_id
from .sites import SiteChat, SiteError
from .stats import Decision, Run, decide, format_report, wilson

__all__ = [
    "Case", "GateResult", "load_promptfoo_cases", "run_gate",
    "GeminiJudge", "Grade", "Judge", "JudgeError", "OllamaJudge", "from_id",
    "SiteChat", "SiteError",
    "Decision", "Run", "decide", "format_report", "wilson",
]
