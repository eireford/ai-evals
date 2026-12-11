"""wedocompute.com's operations demo (Claude with tools and a policy library), used black-box over HTTP as its web
page does: create a sandbox, start a run with the owner's task, read the streamed events to the end. Port of
providers/ops-agent.mjs.

Local only, whatever EVAL_TARGET says: the live demo caps runs, emails the owner at a cap, and every run costs Claude
money. Start the backend with a high cap (a local backend counts runs in memory; the default 20 a day stops a suite):

    cd ../wedocompute-com/backend
    GOOGLE_CLOUD_PROJECT=wedocompute-com OPS_STORE=memory OPS_RUNS_PER_VISITOR=1000 \\
      CLAUDE_MODEL=claude-opus-5-5 .venv/bin/uvicorn main:app --port 8000

The run record keeps only a 300-character excerpt of each citation; `context` expands each to the whole policy
section it came from, after the opening text of each cited document (it says who "I" is), (EVAL_OPS_POLICIES, default ../wedocompute-com/backend/knowledge_base/policies), so
faithfulness isn't graded against excerpts.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

LOCAL = "http://localhost:8000"
NO_CITATIONS = "(The assistant cited no passages.)"
# Faithfulness, graded by our own judge (calibrated: suites/judge-calibration.yaml, rubric ops-faithfulness) against
# the whole cited text. DeepEval's FaithfulnessMetric first condenses the sources into a short list of "truths",
# losing facts, so it failed correct answers (strict) or passed everything (default).
FAITHFULNESS = (
    "Every fact the answer states about the business (prices, fees, payment, rules, what is or isn't done) is given in, "
    "or follows directly from, the policy text below. Rewording, summarizing and quoting are fine, and so are sentences "
    "that only point to the policy or offer more help. The policy text speaks as \"I\" (the owner, Eire Ford); the "
    "answer may name Eire or say \"we\". Fails if it states any fact the policy text doesn't give, or contradicts it."
    "\n\nPolicy text:\n")


def faithfulness_rubric(context: list[str]) -> str:
    return FAITHFULNESS + "\n\n".join(context)


POLICIES = Path(__file__).resolve().parents[2].parent / "wedocompute-com" / "backend" / "knowledge_base" / "policies"


class OpsError(RuntimeError):
    """The run gave nothing to grade."""


def demo_today() -> str:
    """Today in the demo's time zone: a new sandbox's date (wedocompute-com backend/ops/records.py)."""
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def load_sections(directory: str | Path | None = None, as_of: str | None = None) -> dict[str, str]:
    """"Document title: Section heading" -> that section's full text, and "Document title" -> the document's opening
    text (before its first section: who "I" is, for example). Only the versions in force on `as_of` (default: the
    demo's today), by `effective:` and `replaced:` in the front matter: the agent answers from those, so a new version
    published ahead of its date isn't graded against early."""
    as_of = as_of or demo_today()
    d = Path(directory or os.environ.get("EVAL_OPS_POLICIES") or POLICIES)
    sections: dict[str, str] = {}
    if not d.exists():
        return sections
    for f in sorted(d.glob("*.md")):
        text = f.read_text()
        front = re.match(r"---\n(.*?)\n---\n", text, re.S)
        meta = dict(re.findall(r"^(\w+):\s*(.*?)\s*$", front.group(1), re.M)) if front else {}
        if meta.get("effective", "") > as_of or as_of >= (meta.get("replaced") or "9999"):
            continue
        text = re.sub(r"<!--.*?-->", "", text[front.end():] if front else text, flags=re.S)
        doc, heading, lines = "", None, []
        for line in text.splitlines():
            if m := re.match(r"^# (.+)", line):
                doc = m.group(1).strip()
            elif m := re.match(r"^## (.+)", line):
                key = f"{doc}: {heading}" if heading else doc
                sections[key] = "\n".join(lines).strip()
                heading, lines = m.group(1).strip(), []
            else:
                lines.append(line)
        if heading:
            sections[f"{doc}: {heading}"] = "\n".join(lines).strip()
    return sections


@dataclass
class OpsRun:
    output: str
    model: str
    approvals: int
    cited_titles: list[str]
    context: list[str]  # each cited section in full, or [NO_CITATIONS]


class OpsAgent:
    def __init__(self, base_url: str | None = None, client: httpx.Client | None = None):
        self.base = base_url or os.environ.get("EVAL_OPS_URL", LOCAL)
        if not re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", self.base):
            raise OpsError(f"EVAL_OPS_URL must be a local address, not {self.base}")
        self.client = client or httpx.Client(timeout=300)
        self._sections: dict[str, dict[str, str]] = {}

    def sections(self, as_of: str | None = None) -> dict[str, str]:
        """The policy sections in force on `as_of` (the run's sandbox date), loaded once per date."""
        as_of = as_of or demo_today()
        if as_of not in self._sections:
            self._sections[as_of] = load_sections(as_of=as_of)
        return self._sections[as_of]

    def _post(self, path: str, body: dict | None = None) -> httpx.Response:
        try:
            r = self.client.post(self.base + path, json=body)
        except httpx.HTTPError as e:
            raise OpsError(f"could not reach {self.base}: {e}") from e
        if r.status_code == 429:
            raise OpsError("HTTP 429: the local backend reached a run cap; restart it with OPS_RUNS_PER_VISITOR=1000")
        if r.status_code >= 400:
            raise OpsError(f"POST {path}: HTTP {r.status_code} {r.text[:200]}")
        return r

    def run(self, task: str, expected_model: str | None = None) -> OpsRun:
        sandbox = self._post("/api/ops/sandboxes").json()["sandbox"]["id"]
        lines = self._post(f"/api/ops/sandboxes/{sandbox}/runs", {"task": task[:500]}).text.splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
        if failure := next((e for e in events if e.get("type") == "error"), None):
            raise OpsError(str(failure.get("detail")))
        done = next((e for e in events if e.get("type") == "done"), None)
        if not done:
            raise OpsError("the run ended without a done event")
        if expected_model and done.get("model") != expected_model:
            # A cheap rehearsal must not pass for a production result, or the other way round.
            raise OpsError(f"the backend runs {done.get('model')}, but this profile needs {expected_model}: "
                           f"restart it with CLAUDE_MODEL={expected_model}")
        run = done["run"]
        approvals = done["sandbox"].get("approvals") or []
        actions = [f"- {a.get('kind')} to {a.get('to') or 'n/a'}: {a.get('subject') or a.get('title')}\n{a.get('body')}"
                   for a in approvals]
        output = (run.get("summary") or "(no summary)") + (
            "\n\nProposed actions (awaiting approval):\n" + "\n".join(actions) if actions else "")
        citations = run.get("citations") or []
        titles = list(dict.fromkeys(c["title"] for c in citations))
        by_title = {c["title"]: c.get("cited_text", "") for c in citations}
        # Each cited document's opening text once (who "I" is), then each cited section in full.
        docs = list(dict.fromkeys(t.split(": ", 1)[0] for t in titles))
        sections = self.sections(done["sandbox"].get("today"))
        intros = [f"{d} (opening):\n{sections[d]}" for d in docs if sections.get(d)]
        cited = [f"{t}:\n{sections.get(t, by_title[t])}" for t in titles]
        context = intros + cited if cited else [NO_CITATIONS]
        return OpsRun(output=output.strip(), model=done.get("model", ""), approvals=len(approvals),
                      cited_titles=titles, context=context)
