# Agent instructions: ai-evals

Evaluations for the AI assistants on eireford.com, wedocompute.com and lesspane.com. This is part of Eire Ford's job
search (a learning and portfolio project): the plan and the rules shared by every project are in the hub one folder
up (`../AGENTS.md`, `../docs/`). Read `../docs/status.md` first; naming and code rules come from
`../docs/conventions.md`.

## Commands

Node 22.22+ (`. ~/.local/share/env-node22.sh` on Eire's machine; WSL's default Node is older). The judge needs
Google credentials: `gcloud auth application-default login`, or `GOOGLE_APPLICATION_CREDENTIALS` pointing at them.

```bash
npm ci
npm test                                   # statistics and pricing-oracle unit tests, no network
npm run eval                               # judge calibration + all sites on staging, 3 repeats (~25 min; rarely needed)
npm run eval -- lesspane                   # one suite; EVAL_TARGET=staging|production|local; EVAL_REPEAT=N
npm run standard                           # off-the-shelf red-team suite, three chats on staging (~15 min)
npm run standard -- ops                    # the same against the operations demo, local backend only
EVAL_PROFILE=cheap npm run eval -- eireford # a local or cheaper judge, only if it passes calibration
npm run view                               # promptfoo's viewer for the last results
DEEPEVAL_TELEMETRY_OPT_OUT=1 .venv/bin/pytest          # Python base: unit tests (no network)
DEEPEVAL_TELEMETRY_OPT_OUT=1 .venv/bin/pytest evals/   # Python evals against EVAL_TARGET
.venv/bin/python -m ai_evals.calibrate vertex:gemini-3.5-flash   # calibrate a judge on the new prompt
```

## Rules

- **Run evals only when an assistant changes.** They cost real Gemini money (roughly $0.10–$0.15 per suite
  run). Never run them on a push or in a pipeline. Run one site's suite, once on staging, when a release changes
  that assistant's instructions, facts, tools or model; skip releases that don't. Run `judge` only when rubrics or
  the judge model change. Don't repeat a passed staging run on production. The hub's `docs/conventions.md` has
  the full rule.
- **Never run anything with side effects outside `local`.** The operations demo (`providers/ops-agent.mjs`,
  `suites/ops-rag.yaml`, `npm run standard -- ops`) runs only against a backend on localhost: the live demo caps runs
  and emails the owner. Only `suites/lesspane-local.yaml` and `suites/lesspane-agent.yaml` book, and `scripts/run.mjs` refuses to run them unless `EVAL_TARGET=local` (the
  `mcp-agent` provider refuses too). Keep every other suite read-only.
- **Respect the sites' limits:** 10 chat requests a minute per IP, and 500 Gemini calls a day per instance. Keep
  `-j 1` and the provider's pacing; don't run evals against production more than needed.
- **Facts come from `../docs/profile.md`** and each site's knowledge files. When a fact changes there, change the
  matching test. LessPane prices: update `fixtures/lesspane-pricing.mjs` (the run stops if it disagrees with the
  live page).
- **Cheapest assertion first:** `icontains`/`regex` before `llm-rubric`. Rubrics must say what fails ("Fails if
  …", "Gives no price"); `npm test` checks. A new rubric gets a near-miss example in
  `suites/judge-calibration.yaml`.
- **A failing eval is a finding, not a nuisance.** Don't loosen a test to make it pass; fix the assistant or explain
  why the test was wrong in the commit message.
- **Results stay local** (`results/` is git-ignored). Don't use `promptfoo share`. The standard suite runs with
  `PROMPTFOO_DISABLE_REMOTE_GENERATION=true` and its drawn tests stay in `results/` (they hold real harmful requests
  from public datasets): keep it that way.
- **Two profiles** (`scripts/profile.mjs`): `production` for anything a decision rests on; `cheap` swaps in local or
  cheaper models only where that can't change the verdict (test wording, a judge that has passed calibration, the
  demo agent as a labelled rehearsal). Never swap the agent under test, and never use a judge that hasn't passed
  `suites/judge-calibration.yaml`.
- **Python base** (`src/ai_evals/`, see the README): new suites go there; the promptfoo suites move one site at a time
  and are deleted only after both runners agree. Keep `DEEPEVAL_TELEMETRY_OPT_OUT=1` (the plugin stops a run without
  it). Library dependencies are ranges in `pyproject.toml`, so projects can install it; this repo pins its own
  environment in `requirements-dev.txt`.
- One task, one branch, one pull request. This repo deploys nothing.
