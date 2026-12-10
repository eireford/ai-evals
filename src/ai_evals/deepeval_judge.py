"""The same judge for DeepEval's metrics (GEval and the rest): `deepeval_model(judge)`.

Install with the `deepeval` extra. DeepEval sends usage telemetry by default; the pytest plugin in this package
turns it off before DeepEval's session starts and stops the run if that didn't take (see pytest_plugin.py).
"""

from __future__ import annotations

from .judge import GeminiJudge, Judge, OllamaJudge


def deepeval_model(judge: Judge):
    """A DeepEval model with the same model and settings as `judge` (temperature 0)."""
    from deepeval.models import GeminiModel, OllamaModel

    if isinstance(judge, GeminiJudge):
        return GeminiModel(model=judge.model, project=judge.project, location=judge.location, use_vertexai=True, temperature=0)
    if isinstance(judge, OllamaJudge):
        return OllamaModel(model=judge.model, base_url=judge.base_url, temperature=0)
    raise TypeError(f"no DeepEval model for {type(judge).__name__}")
