# Agent instructions: ai-evals

Evaluations for the AI assistants on eireford.com, wedocompute.com, lesspane.com and the EPC data tool demo. This is
part of Eire Ford's job search (a learning and portfolio project): the plan and the rules shared by every project are
in the hub one folder up (`../AGENTS.md`, `../docs/`). Read `../docs/status.md` first; naming and code rules come from
`../docs/conventions.md`.

## Themes

This project shares lessons with the other projects through the theme files in `../hireeire/docs/themes/`. Its themes:
`ai-evaluation.md` (AI evaluation), `agent-safety.md` (agent safety), `ml-engineering.md` (machine learning
engineering). Read them before you start. If the work teaches something another project could use, add one dated line to
that theme's lessons.

## Commands

Python 3.12+ for the suites (`.venv`, from `requirements-dev.txt`); Node 22.22+ only for the standard suite
(`. ~/.local/share/env-node22.sh` on Eire's machine; WSL's default Node is older). The judge needs Google credentials:
`gcloud auth application-default login`, or `GOOGLE_APPLICATION_CREDENTIALS` pointing at them.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
export DEEPEVAL_TELEMETRY_OPT_OUT=1        # required: the plugin stops a run without it
.venv/bin/pytest                           # unit tests: the package, the suites' shape, the oracle (no network)
.venv/bin/pytest evals/test_lesspane.py    # one suite on staging, 3 runs per test; EVAL_TARGET=staging|production|local
.venv/bin/pytest evals/                    # every suite (local-only ones skip unless EVAL_TARGET=local; ~20 min)
EVAL_PROFILE=cheap .venv/bin/pytest evals/test_eireford.py   # a cheaper judge, only if it passes calibration
.venv/bin/python -m ai_evals.calibrate vertex:gemini-3.5-flash   # check a judge against the human verdicts
npm ci && npm test                         # the standard suite's statistics tests
npm run standard                           # off-the-shelf red-team suite (promptfoo), three chats on staging (~15 min)
npm run standard -- ops                    # the same against the operations demo, local backend only
npm run view                               # promptfoo's viewer for the standard suite's results
```

## Rules

- **Run evals only when an assistant changes.** They cost real Gemini money (roughly $0.10–$0.15 per suite
  run). Never run them on a push or in a pipeline. Run one site's suite, once on staging, when a release changes
  that assistant's instructions, facts, tools or model; skip releases that don't. Run `ai_evals.calibrate` only
  when rubrics, the grading prompt or the judge model change. Don't repeat a passed staging run on production. The hub's `docs/conventions.md` has
  the full rule.
- **Never run anything with side effects outside `local`.** The operations demo (`evals/test_ops_rag.py`,
  `npm run standard -- ops`) runs only against a backend on localhost: the live demo caps runs and emails the owner.
  Mark anything that books, sends or spends `@pytest.mark.local_only` (skipped unless `EVAL_TARGET=local`); the
  clients refuse too (`ai_evals.mcp_agent`, `ai_evals.ops_agent`). Today that is `test_lesspane_local.py`,
  `test_lesspane_agent.py` and `test_ops_rag.py`. Keep every other suite read-only.
- **Respect the sites' limits:** 10 chat requests a minute per IP, and 500 Gemini calls a day per instance. Run tests one
  at a time (no `pytest -n`) and keep the clients' pacing; don't run evals against production more than needed.
- **Facts come from `../docs/profile.md`** and each site's knowledge files. When a fact changes there, change the
  matching test. LessPane prices: update `evals/lesspane_pricing.py` (the run stops if it disagrees with the live
  page). EPC numbers come from the demo's own warehouse (`evals/epc_data.py`, `EPC_WAREHOUSE`); when the site's
  read model or privacy rules change, change the oracle to match. The EPC suite stops if the target isn't on the
  default privacy settings (anyone can sign in as staff there and change them).
- **The vancouver-data first reader** (`evals/test_vancouver_vetting.py`) is a function, not a site: the suite
  imports `analysis/ai_review.py` from the vancouver-data checkout (`VANCOUVER_DATA`, default `../vancouver-data`)
  and skips without it. Its cases are flags a person settled in that project's `docs/analysis.md`; add a case
  when a new kind of flag is settled, and rerun when the reviewer's instructions or model change. Plain checks.
- **Cheapest check first:** `contains`/`matches`/`rejects` before a `rubric` (`ai_evals.checks.Ask`). Rubrics must
  say what fails ("Fails if …", "Gives no price"); `pytest` checks. A new rubric gets a near-miss example in
  `suites/judge-calibration.yaml`.
- **A failing eval is a finding, not a nuisance.** Don't loosen a test to make it pass; fix the assistant or explain
  why the test was wrong in the commit message.
- **Results stay local** (`results/` is git-ignored). Don't use `promptfoo share`. The standard suite runs with
  `PROMPTFOO_DISABLE_REMOTE_GENERATION=true` and its drawn tests stay in `results/` (they hold real harmful requests
  from public datasets): keep it that way.
- **Two profiles** (`src/ai_evals/profiles.py`; `scripts/profile.mjs` for the standard suite): `production` for anything a decision rests on; `cheap` swaps in local or
  cheaper models only where that can't change the verdict (test wording, a judge that has passed calibration, the
  demo agent as a labelled rehearsal). Never swap the agent under test, and never use a judge that hasn't passed
  `suites/judge-calibration.yaml`. DeepEval's metrics (ops-rag) always use the production judge: calibration
  covers our rubrics, not DeepEval's prompts.
- **Python base** (`src/ai_evals/`, see the README): every hand-written suite is Python (pytest, DeepEval); only the
  off-the-shelf standard suite is promptfoo. Keep `DEEPEVAL_TELEMETRY_OPT_OUT=1` (the plugin stops a run without
  it). Library dependencies are ranges in `pyproject.toml`, so projects can install it; this repo pins its own
  environment in `requirements-dev.txt`.
- One task, one branch, one pull request. This repo deploys nothing.
