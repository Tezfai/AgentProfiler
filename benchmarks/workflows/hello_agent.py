"""Deterministic offline M0 sample workflow demonstrating multi-step tracing and redaction."""

from __future__ import annotations

from pathlib import Path

from awpo.config import Settings
from awpo.instrumentation import (
    ScriptedLLM,
    ScriptedReply,
    TraceRecorder,
    instrument_openai_client,
    trace_step,
)
from awpo.models import StepType, ToolPurity, TraceRun


def run_hello_agent(*, output_path: Path | None = None) -> TraceRun:
    """Execute a deterministic multi-step mock agent with duplicate calls and read-only tools."""
    settings = Settings(llm_provider="mock", llm_seed=42)
    recorder = TraceRecorder(settings=settings)
    raw_llm = ScriptedLLM(
        replies={
            "Summarize section A": ScriptedReply(
                content="Section A covers deterministic tracing and cost cards.",
                tokens_in=220,
                tokens_out=60,
                simulated_time_ms=180.0,
            ),
            "Draft final brief": ScriptedReply(
                content="Final Brief: Tracing captures parent-child DAG steps reliably.",
                tokens_in=310,
                tokens_out=90,
                simulated_time_ms=210.0,
            ),
        }
    )
    llm = instrument_openai_client(raw_llm, recorder=recorder, default_seed=42)

    @trace_step(name="fetch_doc_a", step_type=StepType.TOOL, tool_purity=ToolPurity.READ_ONLY)
    def fetch_doc_a(doc_id: str) -> dict[str, str]:
        return {"doc_id": doc_id, "body": "Deterministic tracing and rate cards."}

    @trace_step(name="fetch_doc_b", step_type=StepType.TOOL, tool_purity=ToolPurity.READ_ONLY)
    def fetch_doc_b(doc_id: str) -> dict[str, str]:
        return {"doc_id": doc_id, "body": "Parallel read-only tools cut wall-clock latency."}

    with recorder.run(
        name="hello_agent_demo",
        workflow_ref="benchmarks/workflows/hello_agent.py",
        variant="baseline",
        dataset_split="dev",
        input_payload={"task": "Summarize docs A and B"},
        output_path=output_path,
    ) as run_handle:
        with recorder.step(step_type=StepType.CHAIN, name="retrieve_and_summarize"):
            doc_a = fetch_doc_a("doc-a")
            doc_b = fetch_doc_b("doc-b")

            summary_messages = [
                {"role": "system", "content": "You summarize technical notes."},
                {"role": "user", "content": f"Summarize section A: {doc_a['body']}"},
            ]
            # Intentional exact duplicate prompt to exercise redundancy detection in M2
            first_summary = llm.chat.completions.create(
                model="mock-deterministic-v1",
                messages=summary_messages,
                temperature=0.0,
            )
            _duplicate_summary = llm.chat.completions.create(
                model="mock-deterministic-v1",
                messages=summary_messages,
                temperature=0.0,
            )

        final_resp = llm.chat.completions.create(
            model="mock-deterministic-v1",
            messages=[
                {"role": "system", "content": "Combine findings into a concise brief."},
                {
                    "role": "user",
                    "content": (
                        f"Draft final brief using: {first_summary.choices[0].message.content} "
                        f"and {doc_b['body']}"
                    ),
                },
            ],
            temperature=0.0,
        )
        run_handle.final_output = str(final_resp.choices[0].message.content)

    return run_handle.trace_run
