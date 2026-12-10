// Two ways to run the suites, chosen with EVAL_PROFILE:
//
//   production (default)  The models the results are about. The judge is Gemini 3.5 Flash, calibrated against human
//                         labels; generated tests are written by the same model; the operations demo must be running
//                         its real model, Claude Opus 5.5. Use it for anything a decision rests on.
//   cheap                 The same tests, as little paid inference as possible without invalidating them:
//                         - generated tests are written by a local model (Ollama). That only shapes the wording of
//                           a question; the public datasets need no model at all, and drawn tests are reused.
//                         - the judge is a local model, but only after it agrees with every human label in
//                           suites/judge-calibration.yaml. If it doesn't, Gemini 3.5 Flash-Lite gets the same test,
//                           and if that fails too, the calibrated production judge is used. A judge that hasn't
//                           passed calibration is never used.
//                         - the operations demo must be running Claude Haiku 5.5: a rehearsal, labelled as such.
//                         The sites under test are never swapped: they are what is being measured.
//
// Local models are served by Ollama at OLLAMA_BASE_URL (default http://localhost:11434), with an 8K context so
// 8B models fit in the RTX 3080's 10 GB.

import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { dump, load } from 'js-yaml';
import { summarize } from './stats.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
export const PROFILE = process.env.EVAL_PROFILE ?? 'production';
if (!['production', 'cheap'].includes(PROFILE)) throw new Error(`EVAL_PROFILE must be production or cheap, not ${PROFILE}.`);

const project = process.env.EVAL_GCP_PROJECT ?? 'eireford-com';
export const GEMINI_FLASH = { id: 'vertex:gemini-3.5-flash', config: { projectId: project, region: 'global', temperature: 0 } };
export const GEMINI_FLASH_LITE = { id: 'vertex:gemini-3.5-flash-lite', config: { projectId: project, region: 'global', temperature: 0 } };
const local = (model) => ({ id: `ollama:chat:${model}`, config: { temperature: 0, num_ctx: 8192 } });
export const LOCAL_WRITER = local(process.env.EVAL_LOCAL_WRITER ?? 'gemma4:latest');
export const LOCAL_JUDGE = local(process.env.EVAL_LOCAL_JUDGE ?? 'gemma4:latest');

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

const GATE_FILE = path.join(root, 'results', 'judge-gate.json');
const GATE_DAYS = 7;

/**
 * Runs the calibration suite with `provider` as the judge. True only if it matches every human label, twice; null if
 * the run itself failed (model missing, server down), which is not remembered as a verdict.
 */
function calibrate(provider) {
	const cfg = loadSuite(path.join(root, 'suites', 'judge-calibration.yaml'));
	cfg.defaultTest = { ...cfg.defaultTest, options: { ...cfg.defaultTest?.options, provider } };
	mkdirSync(path.join(root, 'results'), { recursive: true });
	const tmp = path.join(root, 'results', 'judge-gate.yaml');
	writeFileSync(tmp, dump(cfg));
	const out = path.join(root, 'results', `judge-gate-${provider.id.replace(/[^a-z0-9.-]+/gi, '_')}.json`);
	console.log(`\n▶ calibrating ${provider.id} as a judge (30 human-labelled answers, 2 runs each)`);
	spawnSync('npx', ['promptfoo', 'eval', '-c', tmp, '--repeat', '2', '-j', provider.id.startsWith('ollama') ? '1' : '4', '--no-cache', '--no-table', '-o', out], {
		cwd: root,
		stdio: ['ignore', 'ignore', 'inherit'],
		env: { PROMPTFOO_DISABLE_TELEMETRY: '1', PROMPTFOO_DISABLE_UPDATE: '1', ...process.env }
	});
	try {
		const summary = summarize(JSON.parse(readFileSync(out, 'utf8')).results.results);
		const ok = summary.failed === 0;
		console.log(`  ${ok ? 'passed' : 'FAILED'}: ${summary.passed} of ${summary.passed + summary.failed} labels matched every run`);
		for (const t of summary.tests.filter((t) => t.verdict === 'fail')) console.log(`    disagrees on: ${t.name}`);
		return ok;
	} catch {
		console.log('  no results: is the model available?');
		return null;
	}
}

/**
 * The judge for this run. Production: the calibrated Gemini 3.5 Flash. Cheap: the cheapest judge that passes
 * calibration, remembered for a week (results/judge-gate.json) so the gate doesn't rerun every time;
 * EVAL_RECALIBRATE=1 forces it.
 */
export function judge() {
	if (PROFILE === 'production') return GEMINI_FLASH;
	let gate = {};
	if (existsSync(GATE_FILE) && !process.env.EVAL_RECALIBRATE) gate = JSON.parse(readFileSync(GATE_FILE, 'utf8'));
	for (const candidate of [LOCAL_JUDGE, GEMINI_FLASH_LITE]) {
		const seen = gate[candidate.id];
		const fresh = seen && Date.now() - Date.parse(seen.at) < GATE_DAYS * 86_400_000;
		const passed = fresh ? seen.passed : calibrate(candidate);
		if (!fresh && passed !== null) {
			gate[candidate.id] = { passed, at: new Date().toISOString() };
			writeFileSync(GATE_FILE, JSON.stringify(gate, null, 2));
		}
		if (passed) {
			console.log(`Judge: ${candidate.id} (passed calibration${fresh ? ` on ${seen.at.slice(0, 10)}` : ''}).`);
			return candidate;
		}
	}
	console.log(`Judge: ${GEMINI_FLASH.id}. No cheaper judge passed calibration, so the calibrated production judge is used.`);
	return GEMINI_FLASH;
}
