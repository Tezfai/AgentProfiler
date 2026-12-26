"""Async-safe trace recorder with contextvars span nesting, budget guards, and JSONL I/O."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from awpo.config import Settings
from awpo.models import StepStatus, StepType, ToolPurity, TraceRun, TraceStep, compute_prompt_hash
from awpo.pricing import estimate_step_cost_usd
from awpo.redaction import redact_payload, redact_text

_ACTIVE_RECORDER: ContextVar[TraceRecorder | None] = ContextVar(
    "awpo_active_recorder", default=None
)
_ACTIVE_RUN_ID: ContextVar[UUID | None] = ContextVar("awpo_active_run_id", default=None)
_ACTIVE_STEP_ID: ContextVar[UUID | None] = ContextVar("awpo_active_step_id", default=None)


class BudgetExceededError(RuntimeError):
    """Raised when a profiled run exceeds configured per-run LLM call or token safety caps."""


class StepHandle:
    """Mutable builder bound to an active step span, finalized on context exit."""

    def __init__(
        self,
        *,
        step_id: UUID,
        run_id: UUID,
        parent_step_id: UUID | None,
        sequence_index: int,
        step_type: StepType,
        name: str,
        model_name: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        prompt: str | None = None,
        tool_name: str | None = None,
        tool_input: Any = None,
        tool_purity: ToolPurity = ToolPurity.UNKNOWN,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.step_id = step_id
        self.run_id = run_id
        self.parent_step_id = parent_step_id
        self.sequence_index = sequence_index
        self.step_type = step_type
        self.name = name
        self.model_name = model_name
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.prompt = prompt
        self.response: str | None = None
        self.tool_name = tool_name
        self.tool_input = tool_input
        self.tool_output: Any = None
        self.tool_purity = tool_purity
        self.tokens_in = 0
        self.tokens_out = 0
        self.status = StepStatus.OK
        self.error_message: str | None = None
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.started_at = datetime.now(UTC)
        self._perf_start = time.perf_counter()
        self.simulated_time_ms: float | None = None

    def set_result(
        self,
        *,
        response: str | None = None,
        tool_output: Any = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        status: StepStatus | None = None,
        simulated_time_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Record completion outputs and token usage for the active step."""
        if response is not None:
            self.response = response
        if tool_output is not None:
            self.tool_output = tool_output
        if tokens_in is not None:
            self.tokens_in = tokens_in
        if tokens_out is not None:
            self.tokens_out = tokens_out
        if status is not None:
            self.status = status
        if simulated_time_ms is not None:
            self.simulated_time_ms = simulated_time_ms
        if metadata:
            self.metadata.update(metadata)


class RunHandle:
    """Handle to an active or completed profiled workflow run."""

    def __init__(self, *, run_id: UUID, recorder: TraceRecorder) -> None:
        self.run_id = run_id
        self._recorder = recorder
        self.final_output: str | None = None
        self._completed: TraceRun | None = None

    @property
    def trace_run(self) -> TraceRun:
        if self._completed is None:
            raise RuntimeError("TraceRun is only available after the run context exits")
        return self._completed

    def _set_completed(self, run: TraceRun) -> None:
        self._completed = run


class TraceRecorder:
    """Records parent-linked redacted workflow traces with optional JSONL persistence."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        extra_secrets: tuple[str, ...] = (),
    ) -> None:
        self.settings = settings if settings is not None else Settings()
        self._extra_secrets = tuple(
            dict.fromkeys((*self.settings.extra_secret_values(), *extra_secrets))
        )
        self._lock = threading.Lock()
        self._steps_by_run: dict[UUID, list[TraceStep]] = {}
        self._seq_by_run: dict[UUID, int] = {}
        self._llm_calls_by_run: dict[UUID, int] = {}
        self._tokens_by_run: dict[UUID, int] = {}
        self._completed_runs: dict[UUID, TraceRun] = {}

    @staticmethod
    def current() -> TraceRecorder | None:
        """Return the active TraceRecorder in the current execution context, if any."""
        return _ACTIVE_RECORDER.get()

    @staticmethod
    def current_run_id() -> UUID | None:
        """Return the active run UUID in the current execution context, if any."""
        return _ACTIVE_RUN_ID.get()

    @staticmethod
    def current_step_id() -> UUID | None:
        """Return the active enclosing step UUID in the current execution context, if any."""
        return _ACTIVE_STEP_ID.get()

    def _next_sequence(self, run_id: UUID) -> int:
        with self._lock:
            seq = self._seq_by_run.get(run_id, 0)
            self._seq_by_run[run_id] = seq + 1
            return seq

    def _check_llm_call_budget(self, run_id: UUID) -> None:
        with self._lock:
            calls = self._llm_calls_by_run.get(run_id, 0) + 1
            if calls > self.settings.llm_max_calls_per_run:
                raise BudgetExceededError(
                    f"Run exceeded LLM_MAX_CALLS_PER_RUN ({self.settings.llm_max_calls_per_run})"
                )
            self._llm_calls_by_run[run_id] = calls

    def _record_step(self, step: TraceStep) -> None:
        with self._lock:
            if step.step_type == StepType.LLM:
                used = self._tokens_by_run.get(step.run_id, 0) + step.tokens_in + step.tokens_out
                self._tokens_by_run[step.run_id] = used
                if used > self.settings.llm_max_tokens_per_run:
                    self._steps_by_run.setdefault(step.run_id, []).append(step)
                    raise BudgetExceededError(
                        "Run exceeded LLM_MAX_TOKENS_PER_RUN "
                        f"({self.settings.llm_max_tokens_per_run})"
                    )
            self._steps_by_run.setdefault(step.run_id, []).append(step)

    @contextmanager
    def run(
        self,
        *,
        name: str,
        workflow_ref: str | None = None,
        variant: str = "baseline",
        dataset_split: str = "adhoc",
        input_payload: Any = None,
        seed: int | None = None,
        output_path: Path | None = None,
    ) -> Iterator[RunHandle]:
        """Start a profiled workflow run and persist its redacted JSONL trace if requested."""
        run_id = uuid4()
        started_at = datetime.now(UTC)
        perf_start = time.perf_counter()
        with self._lock:
            self._steps_by_run[run_id] = []
            self._seq_by_run[run_id] = 0
            self._llm_calls_by_run[run_id] = 0
            self._tokens_by_run[run_id] = 0

        handle = RunHandle(run_id=run_id, recorder=self)
        rec_tok = _ACTIVE_RECORDER.set(self)
        run_tok = _ACTIVE_RUN_ID.set(run_id)
        step_tok = _ACTIVE_STEP_ID.set(None)
        status = "completed"
        try:
            yield handle
        except Exception:
            status = "failed"
            raise
        finally:
            _ACTIVE_STEP_ID.reset(step_tok)
            _ACTIVE_RUN_ID.reset(run_tok)
            _ACTIVE_RECORDER.reset(rec_tok)
            completed_at = datetime.now(UTC)
            wall_ms = (time.perf_counter() - perf_start) * 1000.0
            with self._lock:
                steps = tuple(
                    sorted(self._steps_by_run.get(run_id, ()), key=lambda s: s.sequence_index)
                )
            total_tokens_in = sum(s.tokens_in for s in steps)
            total_tokens_out = sum(s.tokens_out for s in steps)
            total_cost = sum((s.cost_usd_est for s in steps), start=Decimal("0"))
            redacted_input = redact_payload(input_payload, extra_secrets=self._extra_secrets)
            redacted_output = (
                redact_text(handle.final_output, extra_secrets=self._extra_secrets)
                if handle.final_output is not None
                else None
            )
            trace_run = TraceRun(
                id=run_id,
                name=name,
                workflow_ref=workflow_ref,
                variant=variant,
                dataset_split=dataset_split,
                status=status,
                input_payload_json=redacted_input,
                final_output=redacted_output,
                total_tokens_in=total_tokens_in,
                total_tokens_out=total_tokens_out,
                total_time_ms=round(wall_ms, 3),
                total_cost_usd_est=total_cost,
                rate_card_version=self.settings.rate_card_version,
                seed=seed if seed is not None else self.settings.llm_seed,
                created_at=started_at,
                completed_at=completed_at,
                steps=steps,
            )
            with self._lock:
                self._completed_runs[run_id] = trace_run
            handle._set_completed(trace_run)
            if output_path is not None:
                write_trace_jsonl(trace_run, output_path)

    @contextmanager
    def step(
        self,
        *,
        step_type: StepType,
        name: str,
        step_id: UUID | None = None,
        parent_step_id: UUID | None = None,
        model_name: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        prompt: str | None = None,
        tool_name: str | None = None,
        tool_input: Any = None,
        tool_purity: ToolPurity = ToolPurity.UNKNOWN,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[StepHandle]:
        """Trace a single nested step inside an active workflow run."""
        run_id = _ACTIVE_RUN_ID.get()
        if run_id is None:
            raise RuntimeError("TraceRecorder.step() requires an active TraceRecorder.run()")

        if step_type == StepType.LLM:
            self._check_llm_call_budget(run_id)

        resolved_step_id = step_id or uuid4()
        resolved_parent_id = parent_step_id if parent_step_id is not None else _ACTIVE_STEP_ID.get()
        seq = self._next_sequence(run_id)
        handle = StepHandle(
            step_id=resolved_step_id,
            run_id=run_id,
            parent_step_id=resolved_parent_id,
            sequence_index=seq,
            step_type=step_type,
            name=name,
            model_name=model_name,
            max_tokens=max_tokens,
            temperature=temperature,
            prompt=prompt,
            tool_name=tool_name,
            tool_input=tool_input,
            tool_purity=tool_purity,
            metadata=metadata,
        )
        step_tok = _ACTIVE_STEP_ID.set(resolved_step_id)
        try:
            yield handle
        except Exception as exc:
            handle.status = StepStatus.ERROR
            handle.error_message = redact_text(
                f"{type(exc).__name__}: {exc}", extra_secrets=self._extra_secrets
            )
            raise
        finally:
            _ACTIVE_STEP_ID.reset(step_tok)
            ended_at = datetime.now(UTC)
            elapsed_ms = (
                handle.simulated_time_ms
                if handle.simulated_time_ms is not None
                else (time.perf_counter() - handle._perf_start) * 1000.0
            )
            redacted_prompt = (
                redact_text(handle.prompt, extra_secrets=self._extra_secrets)
                if handle.prompt is not None
                else None
            )
            redacted_response = (
                redact_text(handle.response, extra_secrets=self._extra_secrets)
                if handle.response is not None
                else None
            )
            redacted_tool_in = redact_payload(handle.tool_input, extra_secrets=self._extra_secrets)
            redacted_tool_out = redact_payload(
                handle.tool_output, extra_secrets=self._extra_secrets
            )
            redacted_meta = redact_payload(handle.metadata, extra_secrets=self._extra_secrets)
            prompt_hash = compute_prompt_hash(
                step_type=handle.step_type,
                prompt=redacted_prompt,
                model_name=handle.model_name,
                tool_name=handle.tool_name,
                tool_input=redacted_tool_in,
            )
            cost = estimate_step_cost_usd(
                model_name=handle.model_name,
                tokens_in=handle.tokens_in,
                tokens_out=handle.tokens_out,
                rate_card_version=self.settings.rate_card_version,
            )
            record = TraceStep(
                id=handle.step_id,
                run_id=handle.run_id,
                parent_step_id=handle.parent_step_id,
                sequence_index=handle.sequence_index,
                step_type=handle.step_type,
                name=handle.name,
                model_name=handle.model_name,
                max_tokens=handle.max_tokens,
                temperature=handle.temperature,
                prompt=redacted_prompt,
                prompt_hash=prompt_hash,
                response=redacted_response,
                tool_name=handle.tool_name,
                tool_input_json=redacted_tool_in,
                tool_output_json=redacted_tool_out,
                tool_purity=handle.tool_purity,
                tokens_in=handle.tokens_in,
                tokens_out=handle.tokens_out,
                time_ms=round(elapsed_ms, 3),
                started_at=handle.started_at,
                ended_at=ended_at,
                cost_usd_est=cost,
                status=handle.status,
                error_message=handle.error_message,
                metadata_json=redacted_meta if isinstance(redacted_meta, dict) else {},
            )
            self._record_step(record)

    def record_external_step(
        self,
        *,
        step_id: UUID,
        parent_step_id: UUID | None,
        step_type: StepType,
        name: str,
        started_at: datetime,
        ended_at: datetime,
        time_ms: float,
        model_name: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        prompt: str | None = None,
        response: str | None = None,
        tool_name: str | None = None,
        tool_input: Any = None,
        tool_output: Any = None,
        tool_purity: ToolPurity = ToolPurity.UNKNOWN,
        tokens_in: int = 0,
        tokens_out: int = 0,
        status: StepStatus = StepStatus.OK,
        error_message: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceStep:
        """Persist a completed step produced by an external callback API (e.g. LangChain)."""
        run_id = _ACTIVE_RUN_ID.get()
        if run_id is None:
            raise RuntimeError("External callback recording requires an active TraceRecorder.run()")
        if step_type == StepType.LLM:
            self._check_llm_call_budget(run_id)
        seq = self._next_sequence(run_id)
        redacted_prompt = (
            redact_text(prompt, extra_secrets=self._extra_secrets) if prompt is not None else None
        )
        redacted_response = (
            redact_text(response, extra_secrets=self._extra_secrets)
            if response is not None
            else None
        )
        redacted_tool_in = redact_payload(tool_input, extra_secrets=self._extra_secrets)
        redacted_tool_out = redact_payload(tool_output, extra_secrets=self._extra_secrets)
        redacted_meta = redact_payload(metadata or {}, extra_secrets=self._extra_secrets)
        redacted_error = (
            redact_text(error_message, extra_secrets=self._extra_secrets)
            if error_message is not None
            else None
        )
        prompt_hash = compute_prompt_hash(
            step_type=step_type,
            prompt=redacted_prompt,
            model_name=model_name,
            tool_name=tool_name,
            tool_input=redacted_tool_in,
        )
        cost = estimate_step_cost_usd(
            model_name=model_name,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            rate_card_version=self.settings.rate_card_version,
        )
        record = TraceStep(
            id=step_id,
            run_id=run_id,
            parent_step_id=parent_step_id,
            sequence_index=seq,
            step_type=step_type,
            name=name,
            model_name=model_name,
            max_tokens=max_tokens,
            temperature=temperature,
            prompt=redacted_prompt,
            prompt_hash=prompt_hash,
            response=redacted_response,
            tool_name=tool_name,
            tool_input_json=redacted_tool_in,
            tool_output_json=redacted_tool_out,
            tool_purity=tool_purity,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            time_ms=round(time_ms, 3),
            started_at=started_at,
            ended_at=ended_at,
            cost_usd_est=cost,
            status=status,
            error_message=redacted_error,
            metadata_json=redacted_meta if isinstance(redacted_meta, dict) else {},
        )
        self._record_step(record)
        return record


def write_trace_jsonl(trace_run: TraceRun, path: Path) -> None:
    """Write a TraceRun header followed by one JSON object per TraceStep."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = trace_run.model_dump(mode="json", exclude={"steps"})
    lines = [json.dumps({"record_type": "run", "data": header}, sort_keys=True)]
    for step in trace_run.steps:
        lines.append(
            json.dumps(
                {"record_type": "step", "data": step.model_dump(mode="json")},
                sort_keys=True,
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_trace_jsonl(path: Path) -> TraceRun:
    """Load a TraceRun and its ordered TraceSteps from a JSONL file."""
    run_data: dict[str, Any] | None = None
    steps: list[TraceStep] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        envelope = json.loads(raw_line)
        record_type = envelope.get("record_type")
        if record_type == "run":
            run_data = envelope["data"]
        elif record_type == "step":
            steps.append(TraceStep.model_validate(envelope["data"]))
        else:
            raise ValueError(f"Unsupported trace record_type: {record_type!r}")
    if run_data is None:
        raise ValueError(f"Trace file {path} is missing a 'run' header record")
    ordered_steps = tuple(sorted(steps, key=lambda s: s.sequence_index))
    return TraceRun.model_validate({**run_data, "steps": ordered_steps})
