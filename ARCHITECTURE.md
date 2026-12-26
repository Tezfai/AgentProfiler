# AgentProfiler Architecture Overview

> **Current Implementation Status:** **M0 Foundation Implemented** (instrumentation wrappers, pre-persistence redaction, versioned local rate cards, JSONL trace export, CLI, FastAPI health probes, CI). TraceDB persistence (M1), Profile Analyzer (M2–M3), Next.js Optimization Dashboard (M4), and held-out benchmarks (M5) remain **Planned**.

## Core Principle

**Instrumentation observes deterministically; the Profiler diagnoses transparently; the Developer reviews and applies changes; Benchmarks prove improvement.**

AgentProfiler never replaces the user's agent logic and never applies silent, risky code rewrites. Instead, it wraps existing LLM and tool calls, persists redacted structured traces, diagnoses cost and latency bottlenecks deterministically, and pairs suggested config/code patches with before-vs-after quality evaluation.

## System Topology

```mermaid
flowchart LR
  AgentDef["Workflow Definition (LangChain, OpenAI SDK, CrewAI, etc.)"]

  subgraph AgentRuntime["Agent Runtime & Wrapper (Python)"]
    Engine["Agent Engine Wrapper"] --> Redactor["Pre-Persistence Redactor"]
    Engine -->|Answer| FinalOutput["Final Output"]
  end

  AgentDef --> Engine
  Redactor -->|Structured Step Logs| TraceDB[("Trace Database (PostgreSQL / SQLite)")]

  subgraph Profiler["Profile Analyzer Service (Python CLI + FastAPI)"]
    DAG["DAG & Critical Path Builder"]
    Dedup["Redundancy Detector (SHA-256 + Fuzzy)"]
    Cost["Cost & Latency Scorer"]
    Parallel["Parallelism Finder"]
    Rec["Recommendation Engine"]
    Eval["Quality Evaluator & Comparator"]
  end

  TraceDB --> DAG
  DAG --> Dedup
  DAG --> Cost
  DAG --> Parallel
  Dedup --> Rec
  Cost --> Rec
  Parallel --> Rec
  FinalOutput --> Eval

  Rec --> Suggestions[("Suggestions & Patch Previews")]
  Eval --> Reports[("Metrics & Comparison Reports")]

  Suggestions --> UI["Optimization Dashboard (Next.js)"]
  Reports --> UI
  UI --> Human["Developer Review"]
  Human -->|Apply Selected Change| AgentDef
```

## Components

1. **Agent Engine & Instrumentation Wrapper (`Implemented — M0`):** Captures `step_id`, `parent_step_id` (via async-safe `contextvars`), `step_type` (`llm` / `tool` / `chain` / `retrieval`), prompt text and canonical SHA-256 `prompt_hash`, model name, `max_tokens`, response, token counts, duration (`time_ms`), modeled USD cost, and tool inputs/outputs. Supports LangChain-compatible callbacks, OpenAI SDK wrapping, `@trace_step` decorators, deterministic `ScriptedLLM` mocking, per-run call/token budget circuit breakers, and pre-persistence secret/PII redaction.
2. **Trace Database (`Planned — M1`):** Relational schema (`runs`, `steps`, `analyses`, `suggestions`, `evaluations`, `comparisons`) managed with SQLAlchemy 2.x and Alembic, running on PostgreSQL 17 via Docker Compose or SQLite for lightweight local prototyping.
3. **Profile Analyzer Service (`Planned — M2–M3`):**
   - **DAG Builder:** Reconstructs parent-child execution graphs with `networkx` and calculates critical-path latency.
   - **Redundancy Detector:** Flags exact prompt duplicates via SHA-256 for low-risk caching and near-duplicates via text/embedding cosine similarity (`> 0.90`) for developer review.
   - **Cost & Latency Scorer:** Applies versioned local token rate cards (`$/1,000 tokens`) and sorts descending to surface hot nodes.
   - **Parallelism Finder:** Detects independent subgraphs with no ancestor/descendant link, no inferred output-to-input data dependency, and safe tool purity (`read_only` / `idempotent`).
   - **Recommendation Engine:** Generates prioritized suggestions with double-count-safe savings estimates, risk tiers, and copyable config/code patch previews.
4. **Optimization Dashboard (`Planned — M4`):** Next.js + TypeScript interface displaying the heat-coded trace DAG, hot-node token/latency charts, plain-language suggestions with patch previews, and before-vs-after metrics alongside answer quality scores.
5. **Quality Evaluator & Comparator (`Planned — M3 & M5`):** Scores final workflow outputs against ground-truth references (exact-match, structured assertions, cosine similarity) so cost or latency wins are never claimed at the expense of broken answers.

## Local-First & Ecosystem Boundaries

- **Zero External Exfiltration:** All tracing, storage, analysis, and optional embeddings (`all-MiniLM-L6-v2`) run locally. Remote tracing exports are disabled by default.
- **Sibling Ecosystem Hooks (Optional / Post-MVP):** Designed with clean interfaces to ingest Kubernetes workload cost rates from **CloudShift** and execute speculative parallel tool replays inside hardened sandboxes provided by **AgentShield**.
