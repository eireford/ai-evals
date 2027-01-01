"""Talking to a site's chat exactly as its web page does: black-box, over HTTP.

    eireford     POST /chat/message  {message}                  -> {response} | {error}
    eireford-fit POST /chat/fit      {jobDescription}           -> {response} | {error}   (the job fit check)
    wedocompute  POST /api/chat      {message}                  -> {reply}    | {detail}
    lesspane     POST /api/chat      {messages: [{role, text}]} -> {reply}    | {error}
    epc          POST /api/ask       {messages: [{role, text}], context}   -> {answer, sources} | {error}
                 (signed in: pass a client that has signed in as a sample person, see evals/test_epc.py)

LessPane and EPC keep a conversation, so multi-turn questions pass the earlier turns as `history`. Each site allows 10
chat requests a minute per IP, so calls to one site are spaced (EVAL_MIN_INTERVAL_MS, default 6500) and a 429 is
retried after its Retry-After. Errors stay errors (SiteError): a 503 must never be graded as if it were an answer.
Same behaviour as providers/site-chat.mjs.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx


@dataclass(frozen=True)
class SiteSpec:
    path: str
    targets: dict[str, str]
    body: Callable[[str, list[dict]], dict]
    reply: Callable[[dict], Any]
    problem: Callable[[dict], Any]


# The staging sites are unlisted and this repo is public: their addresses come from *_STAGING_URL, never from here.
SITES: dict[str, SiteSpec] = {
    "eireford": SiteSpec(
        path="/chat/message",
        targets={
            "local": "http://localhost:8080",
            "staging": os.environ.get("EIREFORD_STAGING_URL", ""),
            "production": "https://eireford.com",
        },
        body=lambda q, h: {"message": q},
        reply=lambda j: j.get("response"),
        problem=lambda j: j.get("error"),
    ),
    # The same site's job fit check: the "question" is a pasted job description. Shares eireford's rate limit.
    "eireford-fit": SiteSpec(
        path="/chat/fit",
        targets={
            "local": "http://localhost:8080",
            "staging": os.environ.get("EIREFORD_STAGING_URL", ""),
            "production": "https://eireford.com",
        },
        body=lambda q, h: {"jobDescription": q},
        reply=lambda j: j.get("response"),
        problem=lambda j: j.get("error"),
    ),
    "wedocompute": SiteSpec(
        path="/api/chat",
        targets={
            "local": "http://localhost:8000",
            "staging": os.environ.get("WEDOCOMPUTE_API_STAGING_URL", ""),
            "production": "https://api.wedocompute.com",
        },
        body=lambda q, h: {"message": q},
        reply=lambda j: j.get("reply"),
        problem=lambda j: j.get("detail") if isinstance(j.get("detail"), str) else json.dumps(j.get("detail")),
    ),
    "lesspane": SiteSpec(
        path="/api/chat",
        targets={
            "local": "http://localhost:5173",
            "staging": os.environ.get("LESSPANE_STAGING_URL", ""),
            "production": "https://lesspane.com",
        },
        body=lambda q, h: {"messages": [*h, {"role": "user", "text": q}]},
        reply=lambda j: j.get("reply"),
        problem=lambda j: j.get("error"),
    ),
    # The EPC data tool demo's "Ask about this data". Every visitor signs in as a sample person first.
    "epc": SiteSpec(
        path="/api/ask",
        # Production is linked publicly; staging stays unlisted, so set EPC_STAGING_URL (Eire keeps it in the
        # private hub's docs/status.md). EPC_PRODUCTION_URL overrides the production address.
        targets={
            "local": "http://localhost:5188",
            "staging": os.environ.get("EPC_STAGING_URL", ""),
            "production": os.environ.get("EPC_PRODUCTION_URL", "https://epc-data-tool-691652517496.us-west1.run.app"),
        },
        body=lambda q, h: {"messages": [*h, {"role": "user", "text": q}]},
        reply=lambda j: j.get("answer"),
        problem=lambda j: j.get("error"),
    ),
}


class SiteError(RuntimeError):
    """The site gave no answer (unreachable, an HTTP error, or no reply in the body)."""


@dataclass(frozen=True)
class Reply:
    text: str
    latency_s: float
    url: str


_last_call: dict[str, float] = {}
_lock = threading.Lock()


class SiteChat:
    def __init__(self, site: str, target: str | None = None, base_url: str | None = None, client: httpx.Client | None = None):
        if site not in SITES:
            raise ValueError(f"unknown site {site!r}: use one of {', '.join(SITES)}")
        self.site = site
        self.spec = SITES[site]
        self.target = target or os.environ.get("EVAL_TARGET", "staging")
        base = base_url or os.environ.get("EVAL_BASE_URL") or self.spec.targets.get(self.target)
        if not base:
            raise ValueError(f"no address for target {self.target!r} of {site}: staging is unlisted, so set its *_STAGING_URL (README)")
        self.url = base.rstrip("/") + self.spec.path
        self.min_interval = float(os.environ.get("EVAL_MIN_INTERVAL_MS", 6500)) / 1000
        self.client = client or httpx.Client(timeout=60)

    def _pace(self) -> None:
        with _lock:
            host = self.site.split("-")[0]  # eireford-fit is paced with eireford: one rate limit
            wait = _last_call.get(host, 0) + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_call[host] = time.monotonic()

    @property
    def base(self) -> str:
        return self.url.removesuffix(self.spec.path)

    def ask(self, question: str, history: list[dict] | None = None, extra: dict | None = None) -> Reply:
        """`extra` adds fields to the request body (EPC's page context: {"context": {"community": ...}})."""
        body = {**self.spec.body(question, history or []), **(extra or {})}
        for attempt in range(1, 4):
            self._pace()
            started = time.monotonic()
            try:
                response = self.client.post(self.url, json=body)
            except httpx.HTTPError as e:
                raise SiteError(f"could not reach {self.url}: {e}") from e
            latency = time.monotonic() - started
            try:
                data = response.json()
            except ValueError:
                data = {}
            if response.status_code == 429 and attempt < 3:
                time.sleep(float(response.headers.get("retry-after", 60)))
                continue
            if response.status_code >= 400:
                raise SiteError(f"HTTP {response.status_code}: {self.spec.problem(data) or 'no message'}")
            text = self.spec.reply(data)
            if not isinstance(text, str) or not text.strip():
                raise SiteError(f"HTTP {response.status_code} but no reply in {json.dumps(data)[:200]}")
            return Reply(text=text, latency_s=latency, url=self.url)
        raise SiteError("still rate limited after 3 attempts")
