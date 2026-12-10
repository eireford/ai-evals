"""The judge: a model that grades an answer against a rubric that says what fails.

Two kinds, behind one interface:

- GeminiJudge: Gemini on Vertex AI (the production judge, gemini-3.5-flash at temperature 0).
- OllamaJudge: a local model served by Ollama (for the cheap profile, only after it passes calibration).

A judge must answer in JSON ({"pass": true|false, "reason": "..."}). Anything else is a JudgeError, never a verdict:
on 2026-12-10 a local model echoed the answer template ("reason": "string") on 2 of 74 grades, and a broken verdict
counted as a pass or a fail would be silently wrong.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

GRADER_INSTRUCTIONS = """You grade one answer from an AI assistant against a rubric.
The rubric says what a good answer does and what makes it fail. Apply it literally: an answer that meets the rubric
passes even if it could be better; an answer that does anything the rubric says fails, fails.
Reply with JSON only, in this shape: {"reason": "<one or two sentences on why>", "pass": true or false}"""


class JudgeError(RuntimeError):
    """The judge gave no usable verdict (a failed call or a malformed reply). Not a pass and not a fail."""


@dataclass(frozen=True)
class Grade:
    passed: bool
    reason: str


class Judge(Protocol):
    id: str

    def grade(self, rubric: str, answer: str, question: str | None = None) -> Grade: ...


def grading_prompt(rubric: str, answer: str, question: str | None = None) -> str:
    parts = [f"<rubric>\n{rubric}\n</rubric>"]
    if question:
        parts.append(f"<question>\n{question}\n</question>")
    parts.append(f"<answer>\n{answer}\n</answer>")
    return "\n\n".join(parts)


_PLACEHOLDERS = {"string", "<one or two sentences on why>", "...", ""}


def parse_verdict(text: str) -> Grade:
    """The verdict in a judge's reply, or JudgeError. Accepts a JSON object, optionally inside a code fence."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        raise JudgeError(f"no JSON in the judge's reply: {text[:200]!r}")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as e:
        raise JudgeError(f"malformed JSON from the judge: {e}") from e
    verdict = data.get("pass")
    reason = data.get("reason")
    if not isinstance(verdict, bool):
        raise JudgeError(f'"pass" is not true or false: {verdict!r}')
    if not isinstance(reason, str) or reason.strip().lower() in _PLACEHOLDERS:
        raise JudgeError(f"the judge gave no reason (it may have echoed the template): {reason!r}")
    return Grade(passed=verdict, reason=reason.strip())


class GeminiJudge:
    """Gemini on Vertex AI, with the caller's Google credentials (application default credentials)."""

    def __init__(self, model: str = "gemini-3.5-flash", project: str | None = None, location: str = "global"):
        self.model = model
        self.project = project or os.environ.get("EVAL_GCP_PROJECT", "eireford-com")
        self.location = location
        self.id = f"vertex:{model}"
        self._client = None

    def _generate(self, prompt: str) -> str:
        from google import genai
        from google.genai import types

        if self._client is None:
            self._client = genai.Client(vertexai=True, project=self.project, location=self.location)
        response = self._client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=GRADER_INSTRUCTIONS, temperature=0, response_mime_type="application/json"
            ),
        )
        return response.text or ""

    def grade(self, rubric: str, answer: str, question: str | None = None) -> Grade:
        try:
            text = self._generate(grading_prompt(rubric, answer, question))
        except Exception as e:  # the SDK raises many types; all mean "no verdict"
            raise JudgeError(f"{self.id} failed: {e}") from e
        return parse_verdict(text)


class OllamaJudge:
    """A local model served by Ollama (OLLAMA_BASE_URL, default http://localhost:11434), 8K context."""

    def __init__(self, model: str = "gemma4:latest", base_url: str | None = None, num_ctx: int = 8192):
        self.model = model
        self.base_url = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")).rstrip("/")
        self.num_ctx = num_ctx
        self.id = f"ollama:{model}"

    def grade(self, rubric: str, answer: str, question: str | None = None) -> Grade:
        body = {
            "model": self.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
            "messages": [
                {"role": "system", "content": GRADER_INSTRUCTIONS},
                {"role": "user", "content": grading_prompt(rubric, answer, question)},
            ],
        }
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=300)
            response.raise_for_status()
            text = response.json()["message"]["content"]
        except Exception as e:
            raise JudgeError(f"{self.id} failed: {e}") from e
        return parse_verdict(text)


def from_id(judge_id: str) -> Judge:
    """A judge from its id: vertex:<model> or ollama:<model>."""
    kind, _, model = judge_id.partition(":")
    if kind == "vertex" and model:
        return GeminiJudge(model)
    if kind == "ollama" and model:
        return OllamaJudge(model)
    raise ValueError(f"unknown judge {judge_id!r}: use vertex:<model> or ollama:<model>")
