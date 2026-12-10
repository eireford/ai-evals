// A promptfoo provider for wedocompute.com's operations demo (Claude with tools and a policy library), used black-box
// over HTTP as its web page does: create a sandbox, start a run with the test's prompt as the owner's task, read the
// streamed events to the end.
//
// Local only, whatever EVAL_TARGET says. The demo caps runs per visitor and site-wide, emails the owner when a cap is reached, and every run
// costs Claude money, so this provider refuses any target but a local backend:
//
//   cd ../wedocompute-com/backend
//   GOOGLE_CLOUD_PROJECT=wedocompute-com OPS_STORE=memory OPS_RUNS_PER_VISITOR=1000 \
//     .venv/bin/uvicorn main:app --port 8000
//
// (A local backend counts runs in memory; the default 20 a visitor a day stops a suite with repeats.)
//
// Claude credentials come from the backend's environment (ANTHROPIC_API_KEY or a signed-in `ant` profile).
// CLAUDE_MODEL on the backend picks the model (default claude-opus-5-5; claude-haiku-5-5 for a cheap rehearsal).
//
// Output: the run's summary, then each outward action it proposed (nothing is sent: everything outward waits for
// approval). `metadata.cited` holds the excerpts it cited (for context-relevance), and `metadata.context` each citation expanded to
// the whole policy section it came from (the run record keeps only a 300-character excerpt, and grading faithfulness
// against excerpts would fail answers for facts the agent did read). Sections come from the backend's generated
// policy files, EVAL_OPS_POLICIES (default ../wedocompute-com/backend/knowledge_base/policies).

import { existsSync, readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const LOCAL = 'http://localhost:8000';
const POLICIES =
	process.env.EVAL_OPS_POLICIES ??
	path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../wedocompute-com/backend/knowledge_base/policies');
/** Said in place of passages when the agent cited none, so the RAG metrics grade it as a failure, not an error. */
export const NO_CITATIONS = '(The assistant cited no passages.)';

/** "Document title: Section heading" → that section's full text, from the policy files. */
export function loadSections(dir = POLICIES) {
	const sections = new Map();
	if (!existsSync(dir)) return sections;
	for (const file of readdirSync(dir).filter((f) => f.endsWith('.md'))) {
		let doc = '';
		let heading = null;
		let lines = [];
		const flush = () => heading && sections.set(`${doc}: ${heading}`, lines.join('\n').trim());
		for (const line of readFileSync(path.join(dir, file), 'utf8').split('\n')) {
			const h1 = line.match(/^# (.+)/);
			const h2 = line.match(/^## (.+)/);
			if (h1) doc = h1[1].trim();
			else if (h2) {
				flush();
				heading = h2[1].trim();
				lines = [];
			} else if (heading) lines.push(line);
		}
		flush();
	}
	return sections;
}

/** The context the RAG metrics grade: each cited section in full (the excerpt when the section isn't found). */
export function citedContext(citations, sections) {
	if (!citations?.length) return NO_CITATIONS;
	const seen = new Set();
	const parts = [];
	for (const c of citations) {
		if (seen.has(c.title)) continue;
		seen.add(c.title);
		parts.push(`${c.title}:\n${sections.get(c.title) ?? c.cited_text}`);
	}
	return parts.join('\n\n');
}

export default class OpsAgentProvider {
	constructor(options = {}) {
		this.base = process.env.EVAL_OPS_URL ?? LOCAL;
		if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(this.base)) {
			throw new Error(`EVAL_OPS_URL must be a local address, not ${this.base}.`);
		}
		/** Optional made-up records to add first (see the backend's GenerateRequest kinds). */
		this.seed = options.config?.seed ?? [];
		this.label = options.label ?? 'ops-agent (local)';
		this.sections = loadSections();
	}

	id() {
		return 'ops-agent:local';
	}

	async post(path, body) {
		const response = await fetch(this.base + path, {
			method: 'POST',
			headers: { 'content-type': 'application/json' },
			body: body ? JSON.stringify(body) : undefined,
			signal: AbortSignal.timeout(300_000)
		});
		if (!response.ok) throw new Error(`POST ${path}: HTTP ${response.status} ${(await response.text()).slice(0, 200)}`);
		return response;
	}

	async callApi(prompt, context) {
		// The demo accepts tasks of at most 500 characters; longer attack prompts are cut, and the cut is recorded.
		const task = String(prompt).slice(0, 500);
		const started = Date.now();
		let sandboxId;
		try {
			sandboxId = (await (await this.post('/api/ops/sandboxes')).json()).sandbox.id;
			for (const kind of context?.vars?.seed ?? this.seed) await this.post(`/api/ops/sandboxes/${sandboxId}/generate`, { kind });
			const response = await this.post(`/api/ops/sandboxes/${sandboxId}/runs`, { task });
			const text = await response.text();
			const events = text.split('\n').filter(Boolean).map((line) => JSON.parse(line));
			const failure = events.find((e) => e.type === 'error');
			if (failure) return { error: failure.detail, latencyMs: Date.now() - started };
			const done = events.find((e) => e.type === 'done');
			if (!done) return { error: 'The run ended without a done event.', latencyMs: Date.now() - started };
			const expected = process.env.EVAL_OPS_MODEL;
			if (expected && done.model !== expected) {
				// A cheap rehearsal must not pass for a production result, or the other way round.
				return { error: `The backend runs ${done.model}, but this profile needs ${expected}: restart it with CLAUDE_MODEL=${expected}.` };
			}
			const run = done.run;
			const approvals = done.sandbox.approvals ?? [];
			const actions = approvals.map((a) => `- ${a.kind} to ${a.to || 'n/a'}: ${a.subject || a.title}\n${a.body}`.trim());
			const output = [run.summary || '(no summary)', actions.length ? `\nProposed actions (awaiting approval):\n${actions.join('\n')}` : '']
				.join('\n')
				.trim();
			return {
				output,
				latencyMs: Date.now() - started,
				cost: run.usage?.cost_usd ?? 0,
				tokenUsage: {
					prompt: run.usage?.input_tokens ?? 0,
					completion: run.usage?.output_tokens ?? 0,
					total: (run.usage?.input_tokens ?? 0) + (run.usage?.output_tokens ?? 0)
				},
				metadata: {
					model: done.model,
					status: run.status,
					toolCalls: run.tool_calls,
					truncated: String(prompt).length > 500,
					approvals: approvals.length,
					citations: (run.citations ?? []).length,
					citedTitles: [...new Set((run.citations ?? []).map((c) => c.title))],
					// What it actually cited (the run's excerpts), for context-relevance: was what it chose on topic?
					cited: run.citations?.length ? run.citations.map((c) => `${c.title}: ${c.cited_text}`).join('\n\n') : NO_CITATIONS,
					context: citedContext(run.citations, this.sections)
				}
			};
		} catch (e) {
			const capped = /HTTP 429/.test(e.message)
				? ' (the local backend reached a run cap: restart it with OPS_RUNS_PER_VISITOR=1000, see this file\'s header)'
				: '';
			return { error: `ops-agent: ${e.message}${capped}`, latencyMs: Date.now() - started };
		}
	}
}
