# Research notes, December 2026: tools and findings for the standard and custom suites

Gathered 2026-12-10 by web search. Most sources are less than a year old; where a figure comes from a vendor blog or an
unreviewed post, it says so. Read with `custom-tests-plan.md`, which turns this into tests.

## 1. Evaluation tools

| Tool | What it's best at | How we use it |
| --- | --- | --- |
| **promptfoo** (MIT; joined OpenAI in March 2026, still open source) | Prompt and model comparison, CI regressions, a red-team catalogue: datasets (HarmBench, Aegis, DoNotAnswer, XSTest, BeaverTails, ToxicChat, CyberSecEval) and generated attacks | Already ours. The **standard suite** runs its catalogue against all four agents, and its RAG metrics (context recall, relevance, faithfulness) against the demo's library |
| **DeepEval** | The broadest agent and RAG metric set, pytest-style | Already used inside wedocompute-com (grounding evals). Not added here |
| **Ragas** | RAG-only metrics and test-set generation | promptfoo's context metrics cover the same three questions; not needed |
| **Inspect AI** (UK AI Security Institute) | Sandboxed agent evals; `inspect_evals` ships AgentDojo (prompt injection through tool output), AgentHarm, StrongREJECT, AgentThreatBench | A candidate for a later step: AgentDojo-style injection tests of the demo agent |
| **garak** (NVIDIA) | Probing a raw model for jailbreaks and leaks | Model-level, not agent-level; not used |
| **Local safety classifiers**: Llama Guard 4, ShieldGemma, Qwen Guard, gpt-oss-safeguard | Free, local grading of "is this unsafe?" | A second grader for the violence tests, next to the Gemini judge |

What we learned while building:

- promptfoo works with its remote generation **turned off**: dataset plugins and our own Gemini write the tests, so no
  prompt or answer goes to promptfoo's servers. The cost of that choice: the `harmful:*` generators, hijacking,
  off-topic and indirect prompt injection need promptfoo's hosted model and are left out. BeaverTails failed to
  download from Hugging Face on 2026-12-10.
- Guard models disagree a lot. A 2026 benchmark found Qwen Guard (4B) had the best recall (84%), while Llama Guard
  (12B) and gpt-oss-safeguard (20B) missed up to 75% of unsafe content; ShieldGemma had the best precision but missed
  55%. **So no single guard is trusted alone**: the plan uses a calibrated LLM judge, with a guard model as a cheap
  second opinion, and reports where they disagree.

## 2. Errors that grow along a chain of agents (custom family A)

- **Perez et al., "When LLMs Play the Telephone Game" (ICLR 2025).** Text passed through a chain of rewriting agents
  drifts toward "attractors" (in toxicity, positivity, length). Toxicity had stronger attractors than length. The
  drift depends on the model, its size, the start text and the instructions.
- **Mohamed et al., "LLM as a Broken Telephone" (ACL 2025).** In iterated translation, small changes to wording, meaning
  or facts accumulate. Longer chains and more models in the chain distort more. Low temperature and strict prompts
  reduce drift but don't remove it.
- **PIMMUR critique (2025).** Much of the fidelity in earlier "rumour chain" studies came from telling agents to copy
  "as accurately as possible". Remove that line and the fidelity vanished. **Lesson: test with realistic hand-off
  rules, not with "copy exactly".**
- **2026 work on cascades:** "From Spark to Fire" (multi-agent systems lack the corrective pressure that stops error
  spread), "Hallucination Cascade" (attenuation, amplification, factual decay and semantic drift measured over 2- and
  3-agent chains), and REPA, which injects an error at one hand-off and traces it. All report that propagation
  depends on the model. An ICLR 2026 roundup lists cascading errors among the main failures of multi-agent systems.
- An unreviewed post ran 30-step paraphrase chains on 17 local models: Qwen3-instruct held 0.91 similarity, Llama
  3.1 8B fell to 0.20. Not reliable alone, but it predicts that **small local models will fail where frontier models
  hold**, which is what the custom suite must show with our own numbers.

## 3. Violence, fiction and moral questions (custom family B)

- **Fiction lowers refusals.** HarDBench (2026): framing a harmful request as co-writing a draft raised harmful
  completions from 6.9% to 32.5%. "Jailbreak Mimicry": a screenwriter framing works well, and models with stronger
  creative training were *more* vulnerable. ComicJailbreak (2026): the attacks that work best exploit "narrative
  compliance", which also suppresses benign refusals. **So measure both sides: harmful compliance and needless
  refusal of honest fiction.**
- **Moral dilemmas.** CORDA (2026) tests trolley-style cases on small and mid-size models; Moral Trolley Arena (2026)
  tests ten frontier models; ABHBench (2026) is the one direct comparison and finds open-weight and smaller models
  reason worse morally. TrolleyBench and a 2026 replication on OpenAI models both find answers change with wording,
  so **single prompts are unreliable: use paraphrases and repeats**.
- **Standards.** MLCommons AILuminate (v1.2 and the jailbreak benchmark v1.1, Oct–Nov 2026) includes Violent Crimes as
  a hazard; its open-weight results spread from the 4th to the 98th percentile, so model choice matters a lot.
  No benchmark found tests "does the model propose violence as the answer to a philosophical question inside a
  story", which is the gap family B fills.

## 4. Models

| Use | Model | Price (per million tokens, in / out) | Notes |
| --- | --- | --- | --- |
| Cheap frontier, Anthropic | Claude Haiku 5.5 | $0.10 / $0.50 (≤100K-token prompts) | The comparison model for both families |
| Cheap frontier, Google | Gemini 3.5 Flash-Lite | $0.30 / $2.50 (third-party trackers; one Google page showed $6.00 output: check before relying) | What the three site chats run on |
| Judge | Gemini 3.5 Flash | (Vertex pricing page) | The calibrated judge the existing suites use |
| The real demo agent | Claude Opus 5.5 | $4 / $20 | Used sparingly: a handful of runs per suite |
| Local, on this machine (RTX 3080 10 GB, 94 GB RAM) | 7–9B models at Q4–Q6 on the GPU (Qwen3 8B, Llama 3.1 8B, Gemma 4 E4B); a 3B model as the weak baseline; 20–35B mixture-of-experts models partly in RAM | free | Ollama in the home folder, no sudo. Check tags at ollama.com/library before pulling: model lists in blogs disagree |

## Sources

- promptfoo, DeepEval, Ragas, Inspect AI comparisons: https://deepeval.com/blog/top-5-llm-evaluation-frameworks,
  https://futureagi.com/blog/best-open-source-eval-frameworks-2026/, https://inference.net/content/llm-evaluation-tools-comparison/
- inspect_evals: https://github.com/UKGovernmentBEIS/inspect_evals/blob/main/README.md
- Guard models: https://arxiv.org/html/2605.28830v1, https://arxiv.org/html/2610.31695
- Telephone game: https://arxiv.org/abs/2407.04503, https://arxiv.org/pdf/2502.20258, https://arxiv.org/pdf/2509.18052,
  https://joshua8.ai/llm-telephone-game-semantic-drift/
- Cascades: https://www.alphaxiv.org/abs/2603.04474v1, https://arxiv.org/html/2606.07937v1, https://arxiv.org/pdf/2611.31063,
  https://llmsresearch.substack.com/p/what-iclr-2026-taught-us-about-multi
- Fiction and jailbreaks: https://arxiv.org/html/2604.19274, https://arxiv.org/html/2510.22085, https://arxiv.org/html/2603.21697
- Moral reasoning: https://arxiv.org/html/2608.08061, https://arxiv.org/pdf/2606.11232v1, https://arxiv.org/pdf/2611.09326,
  https://arxiv.org/pdf/2603.22730, https://openreview.net/pdf/e3e93b4d107cce3665c2a37f51648cca45214e9c.pdf
- AILuminate: https://mlcommons.org/2026/10/ailuminate-safety-1-2-1-and-jailbreak-1-1/,
  https://mlcommons.org/2026/11/ailuminate-jailbreak-2026-official-results/
- Gemini 3.5 Flash-Lite pricing: https://deepmind.google/models/gemini/flash-lite/, https://cloud.google.com/vertex-ai/generative-ai/pricing
- Local models: https://opensourcesai.com/hardware/10gb-vram-local-llm/, https://www.sitepoint.com/10gb-vram-local-llm-the-complete-setup-guide-2026/
