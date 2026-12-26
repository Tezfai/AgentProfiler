"""Tests for contextvars instrumentation, wrappers, budget caps, JSONL I/O, and demo workflow."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from awpo.cli import main as cli_main
from awpo.config import Settings
from awpo.instrumentation import (
    BudgetExceededError,
    ProfilerCallbackHandler,
    ScriptedLLM,
    ScriptedReply,
    TraceRecorder,
    instrument_openai_client,
    load_trace_jsonl,
    trace_step,
)
from awpo.models import StepStatus, StepType, ToolPurity
from benchmarks.workflows.hello_agent import run_hello_agent


def test_hello_agent_demo_records_parent_links_duplicates_and_jsonl(tmp_path: Path) -> None:
    out_file = tmp_path / "demo.trace.jsonl"
    trace_run = run_hello_agent(output_path=out_file)

    assert trace_run.status == "completed"
    assert len(trace_run.steps) == 6
    assert trace_run.total_tokens_in == 220 + 220 + 310
    assert trace_run.total_tokens_out == 60 + 60 + 90
    assert trace_run.total_cost_usd_est > Decimal("0")

    chain_step = next(s for s in trace_run.steps if s.step_type == StepType.CHAIN)
    assert chain_step.parent_step_id is None
    child_names = [s.name for s in trace_run.steps if s.parent_step_id == chain_step.id]
    assert child_names == [
        "fetch_doc_a",
        "fetch_doc_b",
        "openai:mock-deterministic-v1",
        "openai:mock-deterministic-v1",
    ]

    llm_steps = [s for s in trace_run.steps if s.step_type == StepType.LLM]
    assert llm_steps[0].prompt_hash is not None
    assert llm_steps[0].prompt_hash == llm_steps[1].prompt_hash
    assert llm_steps[2].prompt_hash != llm_steps[0].prompt_hash

    reloaded = load_trace_jsonl(out_file)
    assert reloaded.id == trace_run.id
    assert len(reloaded.steps) == len(trace_run.steps)
    assert [s.id for s in reloaded.steps] == [s.id for s in trace_run.steps]


def test_pre_persistence_redaction_applies_to_prompts_and_errors(tmp_path: Path) -> None:
    recorder = TraceRecorder(
        settings=Settings(_env_file=None, openai_api_key="sk-secret-env-key-1234567890")
    )
    out_file = tmp_path / "redacted.trace.jsonl"

    with (
        pytest.raises(ValueError),
        recorder.run(name="redact_test", output_path=out_file),
        recorder.step(
            step_type=StepType.LLM,
            name="leaking_call",
            model_name="mock-deterministic-v1",
            prompt="Call with sk-secret-env-key-1234567890 for alice@example.com",
        ),
    ):
        raise ValueError("failed with Bearer topsecretbearertoken1234")

    raw_jsonl = out_file.read_text(encoding="utf-8")
    assert "sk-secret-env-key-1234567890" not in raw_jsonl
    assert "alice@example.com" not in raw_jsonl
    assert "topsecretbearertoken1234" not in raw_jsonl

    reloaded = load_trace_jsonl(out_file)
    assert reloaded.status == "failed"
    assert reloaded.steps[0].status == StepStatus.ERROR


def test_budget_circuit_breaker_enforces_call_and_token_caps() -> None:
    recorder = TraceRecorder(
        settings=Settings(
            _env_file=None,
            llm_max_calls_per_run=1,
            llm_max_tokens_per_run=500,
        )
    )
    llm = instrument_openai_client(ScriptedLLM(), recorder=recorder)

    with pytest.raises(BudgetExceededError), recorder.run(name="call_cap_test"):
        llm.chat.completions.create(
            model="mock-deterministic-v1",
            messages=[{"role": "user", "content": "first"}],
        )
        llm.chat.completions.create(
            model="mock-deterministic-v1",
            messages=[{"role": "user", "content": "second"}],
        )

    token_recorder = TraceRecorder(
        settings=Settings(
            _env_file=None,
            llm_max_calls_per_run=5,
            llm_max_tokens_per_run=50,
        )
    )
    heavy_llm = instrument_openai_client(
        ScriptedLLM(
            default_reply=ScriptedReply(content="large", tokens_in=40, tokens_out=30),
        ),
        recorder=token_recorder,
    )
    with pytest.raises(BudgetExceededError), token_recorder.run(name="token_cap_test"):
        heavy_llm.chat.completions.create(
            model="mock-deterministic-v1",
            messages=[{"role": "user", "content": "heavy"}],
        )


def test_async_contextvars_preserve_parent_step_links() -> None:
    recorder = TraceRecorder(settings=Settings(_env_file=None))

    @trace_step(name="async_lookup", step_type=StepType.TOOL, tool_purity=ToolPurity.READ_ONLY)
    async def async_lookup(key: str) -> str:
        await asyncio.sleep(0)
        return f"val:{key}"

    async def _run() -> None:
        with (
            recorder.run(name="async_test") as run_handle,
            recorder.step(step_type=StepType.CHAIN, name="fan_out") as chain,
        ):
            results = await asyncio.gather(async_lookup("a"), async_lookup("b"))
            assert list(results) == ["val:a", "val:b"]
            chain_id = chain.step_id
        tool_steps = [s for s in run_handle.trace_run.steps if s.step_type == StepType.TOOL]
        assert len(tool_steps) == 2
        assert all(s.parent_step_id == chain_id for s in tool_steps)

    asyncio.run(_run())


def test_langchain_compatible_callback_handler_records_hierarchy() -> None:
    @dataclass
    class _Gen:
        text: str

    @dataclass
    class _LLMResult:
        generations: list[list[_Gen]]
        llm_output: dict[str, dict[str, int]]

    recorder = TraceRecorder(settings=Settings(_env_file=None))
    handler = ProfilerCallbackHandler(
        recorder=recorder,
        tool_purities={"kb_search": ToolPurity.READ_ONLY},
    )
    chain_id = uuid4()
    tool_id = uuid4()
    llm_id = uuid4()

    with recorder.run(name="langchain_cb_test") as run_handle:
        handler.on_chain_start({"name": "qa_chain"}, {"question": "hi"}, run_id=chain_id)
        handler.on_tool_start(
            {"name": "kb_search"}, "query", run_id=tool_id, parent_run_id=chain_id
        )
        handler.on_tool_end({"hits": 2}, run_id=tool_id)
        handler.on_llm_start(
            {"name": "ChatOpenAI"},
            ["Answer hi"],
            run_id=llm_id,
            parent_run_id=chain_id,
            invocation_params={"model_name": "gpt-4o-mini", "temperature": 0.0},
        )
        handler.on_llm_end(
            _LLMResult(
                generations=[[_Gen(text="Hello!")]],
                llm_output={"token_usage": {"prompt_tokens": 100, "completion_tokens": 20}},
            ),
            run_id=llm_id,
        )
        handler.on_chain_end({"answer": "Hello!"}, run_id=chain_id)

    steps_by_id = {s.id: s for s in run_handle.trace_run.steps}
    assert set(steps_by_id) == {chain_id, tool_id, llm_id}
    assert steps_by_id[tool_id].parent_step_id == chain_id
    assert steps_by_id[tool_id].tool_purity == ToolPurity.READ_ONLY
    assert steps_by_id[llm_id].parent_step_id == chain_id
    assert steps_by_id[llm_id].tokens_in == 100
    assert steps_by_id[llm_id].tokens_out == 20


def test_cli_demo_and_inspect_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out_file = tmp_path / "cli.trace.jsonl"
    assert cli_main(["demo", "--out", str(out_file)]) == 0
    assert out_file.exists()
    assert cli_main(["inspect", str(out_file)]) == 0
    captured = capsys.readouterr().out
    assert "exact_duplicate_steps=1" in captured
