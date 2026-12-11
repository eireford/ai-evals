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
// approval). The citations' titles are in metadata; grading answers against the policies is in Python
// (evals/test_ops_rag.py).

const LOCAL = 'http://localhost:8000';

export default class OpsAgentProvider {
	constructor(options = {}) {
		this.base = process.env.EVAL_OPS_URL ?? LOCAL;
		if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(this.base)) {
			throw new Error(`EVAL_OPS_URL must be a local address, not ${this.base}.`);
		}
		/** Optional made-up records to add first (see the backend's GenerateRequest kinds). */
		this.seed = options.config?.seed ?? [];
		this.label = options.label ?? 'ops-agent (local)';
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
					citedTitles: [...new Set((run.citations ?? []).map((c) => c.title))]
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
