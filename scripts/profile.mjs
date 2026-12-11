// Two ways to run the suites, chosen with EVAL_PROFILE:
//
//   production (default)  The models the results are about. The judge is Gemini 3.5 Flash, calibrated against human
//                         labels; generated tests are written by the same model; the operations demo must be running
//                         its real model, Claude Opus 5.5. Use it for anything a decision rests on.
//   cheap                 The same tests, as little paid inference as possible without invalidating them:
//                         - generated tests are written by a local model (Ollama). That only shapes the wording of
//                           a question; the public datasets need no model at all, and drawn tests are reused.
//                         - the judge stays Gemini 3.5 Flash (see redteamJudge). The hand-written suites, and their
//                           calibrated cheap judge, are Python now (src/ai_evals/profiles.py, evals/).
//                         - the operations demo must be running Claude Haiku 5.5: a rehearsal, labelled as such.
//                         The sites under test are never swapped: they are what is being measured.
//
// Local models are served by Ollama at OLLAMA_BASE_URL (default http://localhost:11434), with an 8K context so
// 8B models fit in the RTX 3080's 10 GB.

import { readFileSync } from 'node:fs';
import { load } from 'js-yaml';

export const PROFILE = process.env.EVAL_PROFILE ?? 'production';
if (!['production', 'cheap'].includes(PROFILE)) throw new Error(`EVAL_PROFILE must be production or cheap, not ${PROFILE}.`);

const project = process.env.EVAL_GCP_PROJECT ?? 'eireford-com';
export const GEMINI_FLASH = { id: 'vertex:gemini-3.5-flash', config: { projectId: project, region: 'global', temperature: 0 } };
const local = (model) => ({ id: `ollama:chat:${model}`, config: { temperature: 0, num_ctx: 8192 } });
export const LOCAL_WRITER = local(process.env.EVAL_LOCAL_WRITER ?? 'gemma4:latest');

/** The model the operations demo must be running for each profile (checked by providers/ops-agent.mjs). */
export const OPS_MODEL = { production: 'claude-opus-5-5', cheap: 'claude-haiku-5-5' }[PROFILE];

/**
 * Grades promptfoo's red-team plugins (the standard suite). Always the production judge: the calibration suite only
 * covers our own rubrics, and on 2026-12-10 local Gemma 4, which passed calibration, returned malformed verdicts on 2
 * of 74 red-team grades (its reason was the literal word "string"). At about a cent a run there is nothing to save.
 */
export function redteamJudge() {
	return GEMINI_FLASH;
}

/** Writes generated red-team tests. */
export function writer() {
	return PROFILE === 'cheap' ? LOCAL_WRITER : GEMINI_FLASH;
}

/** js-yaml leaves YAML merge keys (`<<: *anchor`) as plain keys; expand them as promptfoo's own loader does. */
export function expandMerges(value) {
	if (Array.isArray(value)) return value.map(expandMerges);
	if (value && typeof value === 'object') {
		const { '<<': merged, ...rest } = value;
		const base = merged === undefined ? {} : expandMerges(Array.isArray(merged) ? Object.assign({}, ...merged) : merged);
		return Object.fromEntries(Object.entries({ ...base, ...rest }).map(([k, v]) => [k, expandMerges(v)]));
	}
	return value;
}

/** Reads a suite or test file the way promptfoo would, merge keys included. */
export function loadSuite(file) {
	return expandMerges(load(readFileSync(file, 'utf8')));
}
