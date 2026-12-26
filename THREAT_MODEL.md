# Threat Model (`THREAT_MODEL.md`)

> Identifies primary security, privacy, and correctness risks specific to profiling and optimizing multi-step AI agent workflows, along with planned mitigations and explicit residual risks.

## 1. Assets to Protect

1. **Developer Credentials:** `OPENAI_API_KEY`, `DATABASE_URL`, and any local environment secrets.
2. **Trace Integrity & Confidentiality:** Stored `runs`, `steps`, prompts, responses, and tool I/O in TraceDB and `.local/traces/`.
3. **Workflow Correctness & Safety:** Preventing suggested optimizations (caching or parallelization) from silently corrupting answers or triggering unintended external side effects.
4. **Developer Browser Session:** Rendering untrusted LLM/tool trace text safely in the Next.js dashboard.

## 2. Threat Matrix

| ID | Threat | Attack / Failure Vector | Planned Mitigation | Residual Risk |
| --- | --- | --- | --- | --- |
| **T-01** | **Secret & PII Leakage into Traces or Git** | Agent prompts, headers, or tool error messages contain API keys or PII that persist into SQLite/PostgreSQL or get committed accidentally. | Mandatory pre-persistence redaction pipeline; strict `.gitignore` blocking `.env`, `.local/`, `*.sqlite*`, and raw traces; `test_gitignore.py` CI gate; synthetic-data-only benchmarks. | Unstructured secrets without recognizable patterns may evade regex scrubbing (mitigated by exact-value env-var scrubbing for loaded secrets). |
| **T-02** | **Unsafe Parallelization of Stateful Tools** | Parallelism Finder recommends running two non-idempotent tools concurrently (e.g., write-then-read or double-charge API calls), causing race conditions or duplicate side effects. | Tool purity annotations (`read_only`, `idempotent`, `side_effect`, `unknown`), output-to-input data-dependency checks, blocking low-risk recommendations on `side_effect` tools, human review required before applying, and optional `AgentShield` sandboxed replay. | Unannotated custom tools with hidden external side effects (mitigated by flagging `unknown` purity as `MEDIUM` risk requiring developer verification). |
| **T-03** | **Cross-Context Cache Poisoning / Stale Answers** | Prompt deduplication merges calls that look textually similar (`> 0.90`) but differ in critical identifiers (amounts, user IDs, dates), silently degrading answer accuracy. | Separate deterministic `CACHE_EXACT` (SHA-256 over canonical prompt + model + tool schema) from review-required `CACHE_SEMANTIC`; mandatory quality re-evaluation (`<5%` drop gate) after applying any cache optimization. | Time-sensitive live tools cached beyond freshness windows (developer owns TTL selection during review). |
| **T-04** | **Stored XSS in Optimization Dashboard** | Traced LLM responses or scraped tool outputs contain `<script>` or malicious SVG/Markdown payloads rendered in the Next.js UI. | React strict auto-escaping everywhere; prohibit `dangerouslySetInnerHTML`; safe Mermaid `securityLevel: "strict"` configuration; strict CSP headers on FastAPI and Next.js. | Third-party graph library vulnerabilities (mitigated by dependency audits and strict CSP). |
| **T-05** | **Runaway LLM Spend During Profiling / Replay** | A buggy agent loop or repeated benchmark replay triggers hundreds of live LLM API calls unexpectedly. | `LLM_PROVIDER=mock` default; live runs require explicit `--allow-billable`; hard wrapper-enforced `LLM_MAX_CALLS_PER_RUN` and `LLM_MAX_TOKENS_PER_RUN` circuit breakers. | Misconfigured external workflow bypassing the wrapper directly. |
| **T-06** | **Local Service Exposure** | Unauthenticated local FastAPI or PostgreSQL ports accidentally bind to `0.0.0.0` on an untrusted network. | Bind all Docker Compose ports and Uvicorn defaults strictly to `127.0.0.1`; document TLS + auth prerequisites before any team server deployment. | Manual operator override to public interfaces without firewalling. |
| **T-07** | **Inflated / Misleading Optimization Claims** | Double-counting overlapping cache + parallelism savings or tuning rules on evaluation tasks produces fake `>20%` claims. | Double-count-safe savings math in Recommendation Engine; strict `dev` vs `held_out` benchmark partition; automated quality scoring paired with every comparison. | Benchmark suite remains finite and reflects modeled token rate cards rather than live enterprise billing invoices. |
