"""Core trace data models and canonical prompt hashing."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

_WHITESPACE_RE = re.compile(r"\s+")


class StepType(StrEnum):
    """Supported execution node categories inside a profiled workflow."""

    LLM = "llm"
    TOOL = "tool"
    CHAIN = "chain"
    RETRIEVAL = "retrieval"


class StepStatus(StrEnum):
    """Completion state of a recorded workflow step."""

    OK = "ok"
    ERROR = "error"
    CACHED = "cached"
    TIMEOUT = "timeout"


class ToolPurity(StrEnum):
    """Side-effect classification used to guard parallelism recommendations."""

    READ_ONLY = "read_only"
    IDEMPOTENT = "idempotent"
    SIDE_EFFECT = "side_effect"
    UNKNOWN = "unknown"


def normalize_prompt(prompt: str) -> str:
    """Normalize prompt whitespace deterministically without altering token order."""
    return _WHITESPACE_RE.sub(" ", prompt.strip())


def compute_prompt_hash(
    *,
    step_type: StepType,
    prompt: str | None,
    model_name: str | None = None,
    tool_name: str | None = None,
    tool_input: Any = None,
) -> str | None:
    """Return a deterministic SHA-256 digest scoped to step type, model/tool, and input payload."""
    if prompt is None and tool_input is None:
        return None
    canonical = {
        "step_type": step_type.value,
        "model_name": model_name or "",
        "tool_name": tool_name or "",
        "prompt": normalize_prompt(prompt) if prompt is not None else None,
        "tool_input": tool_input,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class TraceStep(BaseModel):
    """Immutable telemetry record for one LLM, tool, retrieval, or chain step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    parent_step_id: UUID | None = None
    sequence_index: int = Field(ge=0)
    step_type: StepType
    name: str = Field(min_length=1, max_length=255)
    model_name: str | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    prompt: str | None = None
    prompt_hash: str | None = None
    response: str | None = None
    tool_name: str | None = None
    tool_input_json: Any = None
    tool_output_json: Any = None
    tool_purity: ToolPurity = ToolPurity.UNKNOWN
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    time_ms: float = Field(default=0.0, ge=0.0)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    cost_usd_est: Decimal = Field(default=Decimal("0"))
    status: StepStatus = StepStatus.OK
    error_message: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class TraceRun(BaseModel):
    """Top-level run summary bundling metadata and ordered trace steps."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=255)
    workflow_ref: str | None = None
    variant: str = "baseline"
    dataset_split: str = "adhoc"
    status: str = "completed"
    input_payload_json: Any = None
    final_output: str | None = None
    total_tokens_in: int = Field(default=0, ge=0)
    total_tokens_out: int = Field(default=0, ge=0)
    total_time_ms: float = Field(default=0.0, ge=0.0)
    total_cost_usd_est: Decimal = Field(default=Decimal("0"))
    rate_card_version: str = "llm-usd-v1"
    seed: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    steps: tuple[TraceStep, ...] = ()
