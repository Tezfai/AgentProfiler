"""Wrappers: @trace_step, OpenAI client proxy, LangChain callback handler, and ScriptedLLM."""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ParamSpec, TypeVar
from uuid import UUID

from awpo.instrumentation.recorder import TraceRecorder
from awpo.models import StepStatus, StepType, ToolPurity

P = ParamSpec("P")
R = TypeVar("R")


def trace_step(
    *,
    name: str | None = None,
    step_type: StepType = StepType.TOOL,
    tool_purity: ToolPurity = ToolPurity.UNKNOWN,
    recorder: TraceRecorder | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorate a sync or async Python function/tool to record its invocation as a TraceStep."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        step_name = name or func.__name__

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                active = recorder or TraceRecorder.current()
                if active is None or TraceRecorder.current_run_id() is None:
                    return await func(*args, **kwargs)
                tool_in = {"args": list(args), "kwargs": dict(kwargs)}
                with active.step(
                    step_type=step_type,
                    name=step_name,
                    tool_name=step_name if step_type == StepType.TOOL else None,
                    tool_input=tool_in,
                    tool_purity=tool_purity,
                    metadata={"framework": "decorator"},
                ) as handle:
                    result = await func(*args, **kwargs)
                    handle.set_result(tool_output=result)
                    return result

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            active = recorder or TraceRecorder.current()
            if active is None or TraceRecorder.current_run_id() is None:
                return func(*args, **kwargs)
            tool_in = {"args": list(args), "kwargs": dict(kwargs)}
            with active.step(
                step_type=step_type,
                name=step_name,
                tool_name=step_name if step_type == StepType.TOOL else None,
                tool_input=tool_in,
                tool_purity=tool_purity,
                metadata={"framework": "decorator"},
            ) as handle:
                result = func(*args, **kwargs)
                handle.set_result(tool_output=result)
                return result

        return sync_wrapper

    return decorator


def _serialize_messages(messages: Any) -> str:
    if isinstance(messages, str):
        return messages
    return json.dumps(messages, sort_keys=True, default=str)


def _extract_openai_response(result: Any) -> tuple[str | None, int, int, float | None]:
    """Extract content text, prompt/completion tokens, and optional simulated latency."""
    response_text: str | None = None
    choices = getattr(result, "choices", None)
    if choices:
        first = choices[0]
        message = getattr(first, "message", None)
        if message is not None:
            content = getattr(message, "content", None)
            response_text = str(content) if content is not None else None
    elif isinstance(result, dict):
        dict_choices = result.get("choices")
        if dict_choices:
            msg = dict_choices[0].get("message", {})
            response_text = msg.get("content")

    tokens_in = 0
    tokens_out = 0
    usage = getattr(result, "usage", None)
    if usage is not None:
        tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
        tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
    elif isinstance(result, dict) and isinstance(result.get("usage"), dict):
        tokens_in = int(result["usage"].get("prompt_tokens", 0) or 0)
        tokens_out = int(result["usage"].get("completion_tokens", 0) or 0)

    sim_ms = getattr(result, "simulated_time_ms", None)
    return response_text, tokens_in, tokens_out, float(sim_ms) if sim_ms is not None else None


class _WrappedCompletions:
    def __init__(
        self,
        completions: Any,
        *,
        recorder: TraceRecorder | None,
        default_seed: int | None,
    ) -> None:
        self._completions = completions
        self._recorder = recorder
        self._default_seed = default_seed

    def create(self, *args: Any, **kwargs: Any) -> Any:
        call_kwargs = dict(kwargs)
        if self._default_seed is not None and "seed" not in call_kwargs:
            call_kwargs["seed"] = self._default_seed

        orig_create = self._completions.create
        active = self._recorder or TraceRecorder.current()
        if active is None or TraceRecorder.current_run_id() is None:
            return orig_create(*args, **call_kwargs)

        model_name = str(call_kwargs.get("model", "unknown"))
        max_tokens_raw = call_kwargs.get("max_tokens") or call_kwargs.get("max_completion_tokens")
        max_tokens = int(max_tokens_raw) if max_tokens_raw is not None else None
        temp_raw = call_kwargs.get("temperature")
        temperature = float(temp_raw) if temp_raw is not None else None
        prompt_text = _serialize_messages(call_kwargs.get("messages", ""))

        if inspect.iscoroutinefunction(orig_create):

            async def _run_async() -> Any:
                with active.step(
                    step_type=StepType.LLM,
                    name=f"openai:{model_name}",
                    model_name=model_name,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    prompt=prompt_text,
                    tool_purity=ToolPurity.READ_ONLY,
                    metadata={"framework": "openai_sdk", "seed": call_kwargs.get("seed")},
                ) as handle:
                    res = await orig_create(*args, **call_kwargs)
                    text, tok_in, tok_out, sim_ms = _extract_openai_response(res)
                    handle.set_result(
                        response=text,
                        tokens_in=tok_in,
                        tokens_out=tok_out,
                        simulated_time_ms=sim_ms,
                    )
                    return res

            return _run_async()

        with active.step(
            step_type=StepType.LLM,
            name=f"openai:{model_name}",
            model_name=model_name,
            max_tokens=max_tokens,
            temperature=temperature,
            prompt=prompt_text,
            tool_purity=ToolPurity.READ_ONLY,
            metadata={"framework": "openai_sdk", "seed": call_kwargs.get("seed")},
        ) as handle:
            res = orig_create(*args, **call_kwargs)
            text, tok_in, tok_out, sim_ms = _extract_openai_response(res)
            handle.set_result(
                response=text,
                tokens_in=tok_in,
                tokens_out=tok_out,
                simulated_time_ms=sim_ms,
            )
            return res


class _WrappedChat:
    def __init__(
        self,
        chat: Any,
        *,
        recorder: TraceRecorder | None,
        default_seed: int | None,
    ) -> None:
        self._chat = chat
        self.completions = _WrappedCompletions(
            chat.completions, recorder=recorder, default_seed=default_seed
        )

    def __getattr__(self, item: str) -> Any:
        return getattr(self._chat, item)


class InstrumentedOpenAIClient:
    """Non-invasive proxy wrapping `client.chat.completions.create` (sync or async)."""

    def __init__(
        self,
        client: Any,
        *,
        recorder: TraceRecorder | None = None,
        default_seed: int | None = None,
    ) -> None:
        self._client = client
        self.chat = _WrappedChat(client.chat, recorder=recorder, default_seed=default_seed)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)


def instrument_openai_client(
    client: Any,
    *,
    recorder: TraceRecorder | None = None,
    default_seed: int | None = None,
) -> InstrumentedOpenAIClient:
    """Wrap an OpenAI-compatible SDK client without mutating the original object."""
    return InstrumentedOpenAIClient(client, recorder=recorder, default_seed=default_seed)


@dataclass
class _PendingSpan:
    step_id: UUID
    parent_step_id: UUID | None
    step_type: StepType
    name: str
    started_at: datetime
    perf_start: float
    model_name: str | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    prompt: str | None = None
    tool_name: str | None = None
    tool_input: Any = None
    tool_purity: ToolPurity = ToolPurity.UNKNOWN
    metadata: dict[str, Any] | None = None


class ProfilerCallbackHandler:
    """LangChain-compatible callback handler mapping run_id/parent_run_id to TraceSteps.

    Works with `langchain-core` callbacks and standalone in deterministic tests without requiring
    `langchain` to be installed in baseline CI.
    """

    def __init__(
        self,
        *,
        recorder: TraceRecorder | None = None,
        tool_purities: dict[str, ToolPurity] | None = None,
    ) -> None:
        self._recorder = recorder
        self._tool_purities = dict(tool_purities or {})
        self._pending: dict[UUID, _PendingSpan] = {}

    def _get_recorder(self) -> TraceRecorder:
        active = self._recorder or TraceRecorder.current()
        if active is None:
            raise RuntimeError("ProfilerCallbackHandler requires an active TraceRecorder")
        return active

    def on_chain_start(
        self,
        serialized: dict[str, Any],
        inputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        chain_name = str(serialized.get("name") or serialized.get("id", ["chain"])[-1])
        self._pending[run_id] = _PendingSpan(
            step_id=run_id,
            parent_step_id=parent_run_id,
            step_type=StepType.CHAIN,
            name=chain_name,
            started_at=datetime.now(UTC),
            perf_start=time.perf_counter(),
            tool_input=inputs,
            metadata={"framework": "langchain"},
        )

    def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._finish_span(run_id=run_id, tool_output=outputs)

    def on_chain_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish_span(
            run_id=run_id,
            status=StepStatus.ERROR,
            error_message=f"{type(error).__name__}: {error}",
        )

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        invocation_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        params = invocation_params or {}
        model_name = str(
            params.get("model_name")
            or params.get("model")
            or serialized.get("name")
            or "langchain-llm"
        )
        max_tokens_raw = params.get("max_tokens")
        temp_raw = params.get("temperature")
        self._pending[run_id] = _PendingSpan(
            step_id=run_id,
            parent_step_id=parent_run_id,
            step_type=StepType.LLM,
            name=f"langchain:{model_name}",
            started_at=datetime.now(UTC),
            perf_start=time.perf_counter(),
            model_name=model_name,
            max_tokens=int(max_tokens_raw) if max_tokens_raw is not None else None,
            temperature=float(temp_raw) if temp_raw is not None else None,
            prompt="\n---\n".join(prompts),
            tool_purity=ToolPurity.READ_ONLY,
            metadata={"framework": "langchain"},
        )

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        invocation_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        serialized_prompts = [_serialize_messages(batch) for batch in messages]
        self.on_llm_start(
            serialized,
            serialized_prompts,
            run_id=run_id,
            parent_run_id=parent_run_id,
            invocation_params=invocation_params,
            **kwargs,
        )

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        text: str | None = None
        tokens_in = 0
        tokens_out = 0
        generations = getattr(response, "generations", None)
        if generations and generations[0]:
            text = getattr(generations[0][0], "text", None)
        llm_output = getattr(response, "llm_output", None)
        if isinstance(llm_output, dict):
            usage = llm_output.get("token_usage") or llm_output.get("usage") or {}
            if isinstance(usage, dict):
                tokens_in = int(usage.get("prompt_tokens", 0) or 0)
                tokens_out = int(usage.get("completion_tokens", 0) or 0)
        self._finish_span(
            run_id=run_id,
            response=text,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish_span(
            run_id=run_id,
            status=StepStatus.ERROR,
            error_message=f"{type(error).__name__}: {error}",
        )

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        tool_name = str(serialized.get("name") or "tool")
        self._pending[run_id] = _PendingSpan(
            step_id=run_id,
            parent_step_id=parent_run_id,
            step_type=StepType.TOOL,
            name=tool_name,
            started_at=datetime.now(UTC),
            perf_start=time.perf_counter(),
            tool_name=tool_name,
            tool_input=input_str,
            tool_purity=self._tool_purities.get(tool_name, ToolPurity.UNKNOWN),
            metadata={"framework": "langchain"},
        )

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish_span(run_id=run_id, tool_output=output)

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish_span(
            run_id=run_id,
            status=StepStatus.ERROR,
            error_message=f"{type(error).__name__}: {error}",
        )

    def _finish_span(
        self,
        *,
        run_id: UUID,
        response: str | None = None,
        tool_output: Any = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        status: StepStatus = StepStatus.OK,
        error_message: str | None = None,
    ) -> None:
        span = self._pending.pop(run_id, None)
        if span is None:
            return
        elapsed_ms = (time.perf_counter() - span.perf_start) * 1000.0
        self._get_recorder().record_external_step(
            step_id=span.step_id,
            parent_step_id=span.parent_step_id,
            step_type=span.step_type,
            name=span.name,
            started_at=span.started_at,
            ended_at=datetime.now(UTC),
            time_ms=elapsed_ms,
            model_name=span.model_name,
            max_tokens=span.max_tokens,
            temperature=span.temperature,
            prompt=span.prompt,
            response=response,
            tool_name=span.tool_name,
            tool_input=span.tool_input,
            tool_output=tool_output,
            tool_purity=span.tool_purity,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            status=status,
            error_message=error_message,
            metadata=span.metadata,
        )


@dataclass(frozen=True)
class ScriptedReply:
    """Deterministic mock reply fixture for offline CI and demos."""

    content: str
    tokens_in: int
    tokens_out: int
    simulated_time_ms: float = 120.0


@dataclass(frozen=True)
class _MockMessage:
    content: str


@dataclass(frozen=True)
class _MockChoice:
    message: _MockMessage


@dataclass(frozen=True)
class _MockUsage:
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True)
class _MockCompletion:
    model: str
    choices: tuple[_MockChoice, ...]
    usage: _MockUsage
    simulated_time_ms: float


class _ScriptedCompletions:
    def __init__(self, replies: dict[str, ScriptedReply], default_reply: ScriptedReply) -> None:
        self._replies = replies
        self._default_reply = default_reply

    def create(
        self,
        *,
        model: str = "mock-deterministic-v1",
        messages: Sequence[dict[str, Any]],
        **kwargs: Any,
    ) -> _MockCompletion:
        serialized = _serialize_messages(messages)
        reply = self._default_reply
        for substring, candidate in self._replies.items():
            if substring in serialized:
                reply = candidate
                break
        return _MockCompletion(
            model=model,
            choices=(_MockChoice(message=_MockMessage(content=reply.content)),),
            usage=_MockUsage(prompt_tokens=reply.tokens_in, completion_tokens=reply.tokens_out),
            simulated_time_ms=reply.simulated_time_ms,
        )


class _ScriptedChat:
    def __init__(self, replies: dict[str, ScriptedReply], default_reply: ScriptedReply) -> None:
        self.completions = _ScriptedCompletions(replies, default_reply)


class ScriptedLLM:
    """Deterministic OpenAI-shaped mock client requiring zero API keys or network calls."""

    def __init__(
        self,
        replies: dict[str, ScriptedReply] | None = None,
        *,
        default_reply: ScriptedReply | None = None,
    ) -> None:
        fallback = default_reply or ScriptedReply(
            content="Mock deterministic response.",
            tokens_in=64,
            tokens_out=32,
            simulated_time_ms=80.0,
        )
        self.chat = _ScriptedChat(dict(replies or {}), fallback)


async def run_parallel_steps(coros: Sequence[Any]) -> list[Any]:
    """Helper preserving contextvars propagation when benchmarking parallel branches."""
    return list(await asyncio.gather(*coros))
