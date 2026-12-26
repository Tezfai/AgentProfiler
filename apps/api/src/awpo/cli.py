"""Offline CLI entry point for AgentProfiler (`awpo`)."""

from __future__ import annotations

import argparse
import importlib.util
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from awpo.instrumentation import load_trace_jsonl
from awpo.models import TraceRun


def _load_workflow_callable(workflow_path: Path, entry: str) -> Callable[..., TraceRun]:
    resolved = workflow_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Workflow file not found: {resolved}")
    spec = importlib.util.spec_from_file_location("awpo_user_workflow", resolved)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load workflow module from {resolved}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, entry, None)
    if not callable(fn):
        raise AttributeError(f"Workflow {resolved} does not expose callable '{entry}'")
    return cast(Callable[..., TraceRun], fn)


def _cmd_demo(workflow_path: Path, entry: str, out_path: Path) -> int:
    runner = _load_workflow_callable(workflow_path, entry)
    trace_run = runner(output_path=out_path)
    print(f"Wrote deterministic trace to {out_path}")
    print(
        f"Run {trace_run.id} ({trace_run.name}): "
        f"{len(trace_run.steps)} steps | "
        f"{trace_run.total_tokens_in + trace_run.total_tokens_out} tokens | "
        f"${trace_run.total_cost_usd_est} modeled USD"
    )
    return 0


def _cmd_inspect(trace_path: Path) -> int:
    trace_run = load_trace_jsonl(trace_path)
    hashes = Counter(step.prompt_hash for step in trace_run.steps if step.prompt_hash is not None)
    duplicate_steps = sum(count - 1 for count in hashes.values() if count > 1)
    print(f"Run: {trace_run.name} ({trace_run.id})")
    print(
        f"Variant: {trace_run.variant} | Status: {trace_run.status} | "
        f"Rate Card: {trace_run.rate_card_version}"
    )
    print(
        f"Totals: {len(trace_run.steps)} steps | "
        f"in={trace_run.total_tokens_in} out={trace_run.total_tokens_out} | "
        f"cost=${trace_run.total_cost_usd_est} | "
        f"exact_duplicate_steps={duplicate_steps}"
    )
    for step in trace_run.steps:
        parent_tag = str(step.parent_step_id)[:8] if step.parent_step_id else "root    "
        print(
            f"  [{step.sequence_index:02d}] {str(step.id)[:8]} <- {parent_tag} | "
            f"{step.step_type.value:9s} | {step.name:28s} | "
            f"tok={step.tokens_in + step.tokens_out:4d} | "
            f"ms={step.time_ms:7.1f} | ${step.cost_usd_est}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="awpo",
        description="AgentProfiler (awpo) — local-first AI agent workflow profiler CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    demo_cmd = sub.add_parser("demo", help="Run a local workflow module and record its trace")
    demo_cmd.add_argument(
        "--workflow",
        type=Path,
        default=Path("benchmarks/workflows/hello_agent.py"),
        help="Path to the Python workflow script to run",
    )
    demo_cmd.add_argument(
        "--entry",
        default="run_hello_agent",
        help="Callable entry point inside the workflow script",
    )
    demo_cmd.add_argument(
        "--out",
        type=Path,
        default=Path(".local/traces/demo.trace.jsonl"),
        help="Destination JSONL file for the recorded trace",
    )

    inspect_cmd = sub.add_parser("inspect", help="Inspect a recorded JSONL trace file")
    inspect_cmd.add_argument("trace_path", type=Path, help="Path to a .trace.jsonl file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        return _cmd_demo(args.workflow, args.entry, args.out)
    if args.command == "inspect":
        return _cmd_inspect(args.trace_path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
