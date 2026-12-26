# Security & Privacy Policy

## Local-First Privacy Posture

**Agent Workflow Profiler & Optimizer** is designed to run completely on a developer's local workstation or private internal server:

1. **No External Telemetry:** The Profiler never sends prompts, responses, traces, or metrics to external SaaS endpoints. External tracing flags (`LANGSMITH_TRACING`, OpenAI Agents SDK remote tracing, OTLP export) default to disabled.
2. **Synthetic & Anonymized Data Policy:** Do not profile workflows using real customer PII, production secrets, or proprietary confidential datasets. Use synthetic benchmark fixtures and stubbed tools during development and testing.
3. **Pre-Persistence Redaction:** Before writing step traces to JSONL files or TraceDB, a deterministic scrubber replaces recognized secret patterns (API keys, bearer tokens, database connection strings) and configured PII markers with `[REDACTED:<type>]`.
4. **Credential Isolation:** LLM API keys (`OPENAI_API_KEY`) and database credentials (`DATABASE_URL`) live exclusively in the gitignored `.env` file and are never logged, committed, or returned in API error payloads or frontend bundles.
5. **Safe Optimization Boundaries:** The Profiler proposes configuration toggles and diff previews for developer review; it never silently executes unreviewed code mutations or auto-parallelizes tools marked with external side effects (`side_effect`).

## Database & Network Hardening

- Local Docker Compose binds PostgreSQL (`5432`), FastAPI (`8000`), and Next.js (`3000`) to loopback (`127.0.0.1`) by default.
- If deployed on a shared internal server (e.g., team DigitalOcean droplet), enable PostgreSQL TLS, disk-level encryption, restricted database roles, authentication in front of the API/UI, and strict network firewall rules.
- Frontend trace viewers strictly escape all prompt and tool output text (never using `dangerouslySetInnerHTML`) to prevent stored XSS from untrusted LLM/tool payloads.

## Reporting Security Issues

If you discover a security or privacy vulnerability (such as a redaction bypass, secret exposure in traces, or dashboard XSS), avoid posting raw credentials or exploit payloads publicly; open a private report or fix branch with synthetic reproduction fixtures only.
