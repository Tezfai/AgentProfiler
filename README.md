# AgentProfiler

> **Project Status:** **M0 Foundation Implemented** — Core instrumentation wrappers (`contextvars` span stack, LangChain-compatible callback handler, OpenAI client wrapper, `@trace_step`), pre-persistence secret/PII redaction, versioned local rate cards, deterministic offline `ScriptedLLM` demo, FastAPI health endpoints, CLI (`awpo`), and CI gates are in place. Trace database migrations (M1), profile analyzer (M2–M3), Next.js dashboard (M4), and held-out benchmarks (M5) are scheduled next.

**AgentProfiler** is a local-first platform for **recording, analyzing, and optimizing multi-step AI agent workflows**. Supply an existing agent script (LangChain, OpenAI SDK, OpenAI Agents SDK, AutoGen, or CrewAI), run it under a non-invasive instrumentation wrapper, inspect the reconstructed workflow DAG and bottlenecks, and review evidence-backed suggestions to cut token cost and latency without degrading answer quality.

## Current & Planned Capabilities

- **Non-Invasive Tracing (M0 Implemented):** Captures LLM, chain, and tool steps (`step_id`, `parent_step_id`, canonical SHA-256 `prompt_hash`, model, tokens, wall-clock `time_ms`, modeled USD cost, tool I/O) via LangChain callbacks, OpenAI SDK wrappers, and Python decorators — with mandatory pre-persistence secret/PII redaction and hard per-run call/token circuit breakers.
- **Structured Trace Storage (M1 Planned):** Persists runs, steps, analyses, suggestions, evaluations, and before-vs-after comparisons in PostgreSQL (or SQLite for rapid local prototyping) via SQLAlchemy 2.x and Alembic.
- **Deterministic Profile Analyzer (M2–M3 Planned):**
  - **DAG & Critical Path Builder** (`networkx`)
  - **Two-Tier Redundancy Detector** (exact SHA-256 prompt duplicates + configurable fuzzy/cosine similarity)
  - **Versioned Rate-Card Cost & Latency Scorer** (identifies hot nodes and Pareto bottlenecks)
  - **Dependency- & Purity-Aware Parallelism Finder** (flags independent read-only branches while guarding stateful tools)
  - **Recommendation Engine** (plain-language suggestions, double-count-safe savings estimates, and safe config/code patch previews — never silent risky refactoring)
- **Optimization Dashboard (M4 Planned):** Next.js + TypeScript web interface showing heat-coded trace DAGs, hot-node charts, patch previews, and before-vs-after token, cost, latency, and answer quality comparison.
- **Zero-Paid-Cloud Local Stack:** Runs locally via Python, `uv`, Docker Compose, and deterministic mocked LLMs in CI.

## Documentation Index

- [Architecture Overview](ARCHITECTURE.md) — System topology, data flow, and component boundaries
- [Evaluation & Benchmarks](BENCHMARK.md) — Methodology, metrics, and (once M5 runs complete) verified results
- [Security & Privacy](SECURITY.md) — Data hygiene, secret redaction, and local-only telemetry defaults
- [Threat Model](THREAT_MODEL.md) — Profiler-specific threats, mitigations, and residual risks
- [Environment Template](.env.example) — Configuration variables and safety budget caps

## Local Quickstart (M0)

Prerequisites: **Python 3.12+** and **`uv`**.

```bash
# 1. Copy environment template (defaults to deterministic offline mock provider)
cp .env.example .env

# 2. Install locked Python dependencies
uv sync --locked

# 3. Run the deterministic offline multi-step demo and inspect the trace
uv run --locked awpo demo --out .local/traces/demo.trace.jsonl
uv run --locked awpo inspect .local/traces/demo.trace.jsonl

# 4. Run the local FastAPI health service
uv run --locked uvicorn awpo.main:create_app --factory --host 127.0.0.1 --port 8000
```

## Reproduce the Verification Checks

```bash
uv build --wheel
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy
uv run --locked pytest
```

All default tests run 100% offline with deterministic fixtures and zero API keys.

## Success Criteria

- Demonstrate **`> 20%`** reduction in total tokens (or modeled cost) and/or wall-clock latency on held-out multi-step benchmark tasks.
- Maintain **`< 5%`** degradation in automated answer quality score compared to the unoptimized baseline.
- Pass all static, unit, PostgreSQL integration, frontend build, and deterministic benchmark checks offline in CI.
