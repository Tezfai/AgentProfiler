# Evaluation Methodology & Benchmarks

> **Current Status:** **Methodology Defined — Zero Benchmark Runs Executed Yet (Scheduled for M5).**
> All results tables below remain intentionally blank until verified runs execute against frozen held-out workflows and archived artifacts under `benchmarks/results/`.

---

## 1. Objective & Acceptance Targets

Measure whether applying developer-reviewed optimizations proposed by the Profile Analyzer reduces token cost and wall-clock latency on multi-step agent workflows without degrading output quality:

- **Efficiency Target:** `> 20%` reduction in total tokens (or modeled USD cost) and/or wall-clock latency relative to the unoptimized baseline (`B0`).
- **Quality Guardrail:** `< 5%` drop in automated answer quality score on identical benchmark inputs.
- **Honest Attribution:** Mock-provider runs (CI deterministic verification) and opt-in live LLM runs are always reported in separate tables with exact model identifiers, seeds, and rate-card versions.

---

## 2. Evaluated Optimization Variants

| Variant | Description |
| --- | --- |
| **`B0` — Baseline** | Original sequential agent workflow with no caching or concurrent fan-out |
| **`O1` — Exact Cache** | Applies `LOW`-risk `CACHE_EXACT` and `REDUNDANT_TOOL_CALL` recommendations |
| **`O2` — Cache + Safe Parallelism** | `O1` plus `LOW`-risk `PARALLELIZE_BRANCHES` on independent read-only steps |
| **`O3` — Full Reviewed Plan** | `O2` plus developer-reviewed `MEDIUM`-risk changes (`CACHE_SEMANTIC` / `MODEL_DOWNGRADE`) |

---

## 3. Anti-Overfitting Partition (`dev` vs. `held_out`)

- **`dev` workflows** are used while building and testing the Profiler (M2–M4).
- **`held_out` workflows** remain frozen during development and are evaluated in M5 for final reported savings and quality retention.

---

## 4. Results (Pending M5 Verification)

### 4.1 Deterministic Mock-Mode Verification (`held_out`)

| Workflow | Variant | Total Tokens | Tokens Delta | Modeled Cost (USD) | Wall-Clock (ms) | Latency Delta | Quality Score | Meets Target |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| *Pending M5* | `B0` | — | — | — | — | — | — | — |
| *Pending M5* | `O2` | — | — | — | — | — | — | — |

### 4.2 Opt-In Live Model Validation (`held_out`, if executed)

| Workflow | Model & Seed | Variant | Total Tokens | Tokens Delta | Modeled Cost (USD) | p50 / p95 Latency (ms) | Quality Score | Meets Target |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | :---: |
| *Pending M5* | — | `B0` | — | — | — | — | — | — |
| *Pending M5* | — | `O2` | — | — | — | — | — | — |
