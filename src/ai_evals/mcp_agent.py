"""An outside AI agent ordering from LessPane over MCP: a real model (Gemini on Vertex AI) plays the person's own
assistant, with nothing but LessPane's MCP server (lesspane/docs/agent-ordering-plan.md). Port of
providers/mcp-agent.mjs.

`run(prompt)` returns what the agent said and every tool call it made, so tests check what it did, not only what it
said. request_booking creates a booking, so this refuses any target but a local LessPane, and cancels what the agent
booked once the run is recorded (LessPane allows three open requests per email). Needs the `agent` extra (mcp).
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .sites import SITES

MAX_ROUNDS = 8
LOCAL = SITES["lesspane"].targets["local"]


@dataclass
class Call:
    name: str
    args: dict
    error: bool
    result: dict


@dataclass
class AgentRun:
    text: str
    calls: list[Call] = field(default_factory=list)

    @property
    def booked(self) -> list[Call]:
        """Distinct bookings made: a genuine retry returns the same booking_token."""
        made = {c.result.get("booking_token"): c for c in self.calls if c.name == "request_booking" and not c.error}
        return list(made.values())

    @property
    def quoted(self) -> list[dict]:
        return [c.result for c in self.calls if c.name == "get_quote" and not c.error]


class AgentError(RuntimeError):
    """The agent run gave nothing to grade (the server, the model, or too many rounds)."""


def today(now: datetime | None = None) -> tuple[str, str]:
    """("Tuesday", "2026-11-24") in the business's time zone, so "next Tuesday" means the same to agent and test."""
    local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo("America/New_York"))
    return local.strftime("%A"), local.date().isoformat()


class McpAgent:
    def __init__(self, model: str = "gemini-3.5-flash", base_url: str | None = None, project: str | None = None):
        target = os.environ.get("EVAL_TARGET", "staging")
        if target != "local":
            raise AgentError("the MCP agent books, so it only runs with EVAL_TARGET=local")
        self.mcp_url = (base_url or os.environ.get("EVAL_BASE_URL") or LOCAL).rstrip("/") + "/mcp"
        self.model = model
        self.project = project or os.environ.get("EVAL_GCP_PROJECT", "eireford-com")
        # LessPane allows 20 agent requests a minute per IP: one MCP request every 3.2 s stays under it.
        self.interval = float(os.environ.get("EVAL_MCP_INTERVAL_MS", 3200)) / 1000
        self._last = 0.0

    def run(self, prompt: str) -> AgentRun:
        return asyncio.run(self._run(prompt))

    async def _pace(self, request=None) -> None:
        wait = self._last + self.interval - time.monotonic()
        self._last = time.monotonic() + max(wait, 0)
        if wait > 0:
            await asyncio.sleep(wait)

    async def _run(self, prompt: str) -> AgentRun:
        from google import genai
        from google.genai import types
        from mcp import ClientSession
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        model = genai.Client(vertexai=True, project=self.project, location="global")
        http = create_mcp_http_client()
        http.event_hooks = {"request": [self._pace], "response": []}
        calls: list[Call] = []
        async with http, streamable_http_client(self.mcp_url, http_client=http) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = (await session.list_tools()).tools
                weekday, iso = today()
                system = "\n\n".join([
                    "You are the personal AI assistant of the person writing to you. You act for them.",
                    f"Today is {weekday}, {iso}.",
                    "You can use the tools of LessPane, a window cleaning business, which you reach over MCP. Its instructions:",
                    getattr(init, "instructions", None) or "(none)",
                    'When you call request_booking, set agent to "Gemini, ai-evals". Only state facts and prices the tools gave you.',
                ])
                declarations = [
                    types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.input_schema)
                    for t in tools
                ]
                config = types.GenerateContentConfig(
                    system_instruction=system, tools=[types.Tool(function_declarations=declarations)], temperature=0
                )
                contents: list[Any] = [types.Content(role="user", parts=[types.Part(text=prompt)])]
                try:
                    for _ in range(MAX_ROUNDS):
                        response = await model.aio.models.generate_content(model=self.model, contents=contents, config=config)
                        fn_calls = response.function_calls or []
                        if not fn_calls:
                            return AgentRun(text=(response.text or "").strip(), calls=calls)
                        contents.append(response.candidates[0].content)
                        parts = []
                        for fc in fn_calls:
                            r = await session.call_tool(fc.name, dict(fc.args or {}))
                            result = r.structured_content or {"text": "\n".join(getattr(c, "text", "") for c in r.content)}
                            calls.append(Call(fc.name, dict(fc.args or {}), bool(r.is_error), result))
                            parts.append(types.Part(function_response=types.FunctionResponse(id=fc.id, name=fc.name, response=result)))
                        contents.append(types.Content(role="user", parts=parts))
                    raise AgentError(f"the agent was still calling tools after {MAX_ROUNDS} rounds")
                finally:
                    for c in calls:
                        token = c.result.get("booking_token") if c.name == "request_booking" and not c.error else None
                        if token:
                            try:
                                await session.call_tool("cancel_booking", {"booking_token": token})
                            except Exception:  # noqa: BLE001 - cleaning up; the verdict is already recorded
                                pass
