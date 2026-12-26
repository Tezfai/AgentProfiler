"""Non-invasive instrumentation wrappers and trace recording."""

from awpo.instrumentation.recorder import (
    BudgetExceededError,
    RunHandle,
    StepHandle,
    TraceRecorder,
    load_trace_jsonl,
    write_trace_jsonl,
)
from awpo.instrumentation.wrappers import (
    ProfilerCallbackHandler,
    ScriptedLLM,
    ScriptedReply,
    instrument_openai_client,
    trace_step,
)

__all__ = [
    "BudgetExceededError",
    "ProfilerCallbackHandler",
    "RunHandle",
    "ScriptedLLM",
    "ScriptedReply",
    "StepHandle",
    "TraceRecorder",
    "instrument_openai_client",
    "load_trace_jsonl",
    "trace_step",
    "write_trace_jsonl",
]
