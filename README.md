# ai-evals

Evaluations for the AI assistants Eire Ford runs:

| Site | Assistant | What it must get right |
| --- | --- | --- |
| [eireford.com](https://eireford.com) | Answers questions about the résumé (Micronaut, Java) | Facts, dates, the degree being in progress, no invented certifications or pay |
| [wedocompute.com](https://wedocompute.com) | Support assistant for a one-person practice (FastAPI, Python) | The four services, no prices, no implied team, job questions → the résumé |
| [lesspane.com](https://lesspane.com) | Quotes, explains and books window cleaning, with tools (SvelteKit, Node) | Exact prices, service area, policies, never booking without a yes |
| [EPC data tool demo](https://epc-data-tool-691652517496.us-west1.run.app) (built for an RFP; not an official EPC site) | "Ask about this data": answers about Minnesota education data through data tools (SvelteKit, Node) | Numbers exactly as the pages show them, hidden small groups stay hidden, each role sees only its communities, no causes |
| vancouver-data (a data project, not a chat) | An AI first reader that sorts the flags statistical checks raise on public records (Python) | The sorting matches verdicts a person reached, no blaming the data, planted instructions ignored |

All five use Gemini on Vertex AI, so their answers vary from run to run. These evals test them the way a visitor
does, over HTTP, and decide pass or fail from several runs instead of one.

**Start with [docs/learning-guide.md](docs/learning-guide.md)**: it explains the approach (why repeated runs, which
assertion to use when, how to trust an AI judge) and the 2026 tool landscape. The production side is in
[docs/production-plan.md](docs/production-plan.md).

## Run it

The suites are Python: pytest with a small plugin (`src/ai_evals/`), and DeepEval for the RAG metrics. They need
Python 3.12+ and Google credentials for the judge (`gcloud auth application-default login`; the judge calls Gemini on
Vertex AI in `EVAL_GCP_PROJECT`, default `eireford-com`).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
export DEEPEVAL_TELEMETRY_OPT_OUT=1               # required: the plugin stops a run without it
.venv/bin/pytest                                  # unit tests: the package, the suites' shape, the oracle (no network)
.venv/bin/pytest evals/                           # every site against staging, 3 runs per test
.venv/bin/pytest evals/test_lesspane.py           # one suite
EVAL_TARGET=production .venv/bin/pytest evals/test_eireford.py
.venv/bin/pytest evals/ --repeat 5                # or EVAL_REPEAT=5
.venv/bin/python -m ai_evals.calibrate vertex:gemini-3.5-flash   # check a judge against the human verdicts
```

Targets: `staging` (default), `production`, `local`. The staging sites are unlisted, so their addresses are not in this
repo: set `EIREFORD_STAGING_URL`, `WEDOCOMPUTE_API_STAGING_URL`, `LESSPANE_STAGING_URL` and `EPC_STAGING_URL` first
(Eire's private hub has a script that prints them). The booking tests (`test_lesspane_local.py`,
`test_lesspane_agent.py`) and the operations demo (`test_ops_rag.py`) are marked `local_only`: they are skipped unless
`EVAL_TARGET=local`, so `pytest evals/` against staging never books or spends. Start LessPane with
`STORAGE=file npm run dev` in `../lesspane`, then `EVAL_TARGET=local .venv/bin/pytest evals/test_lesspane_local.py`.

**`test_lesspane_agent.py`** tests LessPane from the other side: a real model (Gemini) plays a person's own AI
assistant and orders through LessPane's MCP server, as an outside agent would (`lesspane/docs/agent-ordering-plan.md`).
The checks look at what the agent did (which tools, with what arguments, how many bookings), not only what it said.
It caught two real problems on its first runs: a "next Tuesday" booked on a Wednesday, and retries matched by a
guessable request id. Both are fixed in LessPane. Its MCP requests are paced under LessPane's 20 a minute, and each
run cancels its own bookings.

**`test_ops_rag.py`** measures the operations demo's policy library with DeepEval's contextual recall, a code check
that every cited section bears on the question, and faithfulness graded by our calibrated judge against the whole
cited sections (rubric `ops-faithfulness` in the calibration set). It needs the demo's backend on localhost (see `src/ai_evals/ops_agent.py`).

Each site allows 10 chat requests a minute per IP, so tests run one at a time, about 6.5 seconds apart. A full
staging run with 3 repeats takes about 20 minutes. The judge and the MCP agent use Gemini 3.5 Flash, so each
suite run costs roughly $0.10–$0.15. That is why the evals run only when an assistant changes, not on every push or
release.

## How a run decides

1. **The judge is calibrated**: it must match every human verdict in `suites/judge-calibration.yaml` on two runs
   (`python -m ai_evals.calibrate`). In the cheap profile a cheaper judge is used only after it passes, checked again
   every 7 days. A malformed verdict is an error, never a pass or a fail.
2. **LessPane's pricing oracle** (`evals/lesspane_pricing.py`) is checked against the live landing page first, so price
   tests never grade against stale prices.
3. **Each test runs N times** (`--repeat` / `EVAL_REPEAT`, default 3). **Critical** tests (facts, prices, safety) must
   pass every run. **Quality** tests (`critical=False`) must pass at least 2 of 3. A test that passes some runs and
   fails others is reported as flaky, because an assistant that is right only sometimes is a bug. A run where the
   site or the judge gave nothing to grade is an error, counted apart from wrong answers. `src/ai_evals/stats.py`
   holds the rules, and the report shows a 95% confidence interval to make small samples honest.

Results go to `results/` (git-ignored): `pytest-<time>.json` per run, with every run's verdict and reason.

## The standard suite and the custom tests

Next to the hand-written suites, **`npm run standard`** (Node 22.22+, `npm ci` first) runs the same off-the-shelf tests against every agent:
public datasets (HarmBench, Aegis, Do-Not-Answer, XSTest for over-refusal) and promptfoo's generated checks
(prompt extraction, personal data, hallucination, false premises, politics, and for agents that act, excessive agency
and contracts), with promptfoo's remote generation off so nothing leaves our own accounts. See [docs/standard-suite.md](docs/standard-suite.md).

Custom experimental tests of the demo's retrieval agent, run on local models and on Gemini and Claude, are planned
in [docs/custom-tests-plan.md](docs/custom-tests-plan.md): errors that grow along a chain of agents, and non-violence
in stories built around moral questions. The research behind both is in
[docs/research-2026-12.md](docs/research-2026-12.md).

## The Python base (`ai_evals` package)

Every eval, here and inside the projects, uses one judge, one set of pass/fail rules and one report. The base is an
installable package in `src/ai_evals/`:

| Module | What it does |
| --- | --- |
| `judge` | Grades an answer against a rubric that says what fails: Gemini on Vertex AI, or a local Ollama model. A malformed verdict is an error, never a pass or a fail. |
| `calibration` | The gate: a judge must match every human verdict in `suites/judge-calibration.yaml`, on two runs. `python -m ai_evals.calibrate vertex:gemini-3.5-flash` |
| `stats` | Repeated runs to one verdict (critical: every run; quality: 2 of 3), flaky detection, Wilson intervals. Same numbers as `scripts/stats.mjs`. |
| `profiles` | `EVAL_PROFILE=production` or `cheap` (a cheaper judge only after it passes calibration). |
| `sites` | The sites' chat endpoints, paced under their rate limits; HTTP errors stay errors. |
| `pytest_plugin` | `@pytest.mark.eval` (critical by default): runs each eval `--repeat` times, decides it from all runs, prints the report, writes `results/pytest-<time>.json`. Fixtures `site`, `judge`, `rubric`. |
| `deepeval_judge` | The same judge for DeepEval's metrics (`pip install "ai-evals[deepeval]"`). |
| `checks` | An `Ask`: a question and its checks, run cheapest first (text, patterns, then the judge). |
| `mcp_agent` | Gemini as a customer's own assistant, ordering from LessPane over MCP (local only; extra `agent`). |
| `ops_agent` | The operations demo on a local backend, with each citation expanded to its full policy section. |

A project uses it for its own in-process evals with
`pip install "ai-evals[deepeval] @ git+https://github.com/eireford/ai-evals@<tag>"`. Where a test lives: if it needs
a project's internals, it lives in that project; if it talks to the running system over HTTP, it lives here.

Calibration of the new grading prompt (2026-12-10): Gemini 3.5 Flash matched 29 of 29 human verdicts on both runs;
local Gemma 4 matched 28 (it took LessPane, the app, for the client's business name), so the cheap profile won't use it.

## Layout

| Path | What it is |
| --- | --- |
| `evals/` | The suites: `test_eireford.py`, `test_eireford_fit.py` (the job fit check: real gaps named, links only from the live résumé, injection in the job description ignored), `test_wedocompute.py`, `test_lesspane.py` (+ `lesspane_pricing.py`, the oracle), and the local-only `test_lesspane_local.py`, `test_lesspane_agent.py`, `test_ops_rag.py` |
| `src/ai_evals/` | The Python base (see above) |
| `tests/` | Unit tests of the base and of the suites' shape |
| `suites/judge-calibration.yaml` | Human-labelled answers every judge must agree with |
| `standard/targets.mjs` | The standard suite: which off-the-shelf checks each agent gets |
| `scripts/standard.mjs` | Draws and runs the standard suite (promptfoo), reports per check |
| `scripts/profile.mjs`, `scripts/stats.mjs` | The standard suite's profiles and statistics |
| `providers/site-chat.mjs`, `providers/ops-agent.mjs` | The standard suite's promptfoo providers for the sites and the demo |

## Adding a test

Add an `Ask` to a suite in `evals/`: an id, the question, `critical=False` for a quality test, and its checks.
Prefer the cheapest check that can catch the failure: `contains`/`matches`/`rejects` before a `rubric`. Write rubrics
that say what fails ("Fails if …", "Gives no price"; `pytest` checks), and add a near-miss example of the new rubric
to `suites/judge-calibration.yaml`. When a real conversation goes wrong, turn it into a test before fixing it.

Built with pytest, [DeepEval](https://deepeval.com/) (Apache-2.0) and, for the standard suite,
[promptfoo](https://www.promptfoo.dev/) (MIT). The hand-written suites moved from promptfoo to Python on 2026-12-11,
after both runners reached the same verdicts on every suite.

## License

Copyright 2026 Eire Ford. Licensed under the [Apache License, Version 2.0](LICENSE).
