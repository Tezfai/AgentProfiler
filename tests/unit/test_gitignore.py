"""Check representative private and publishable paths without creating secrets."""

from __future__ import annotations

import subprocess
from pathlib import Path


def test_repository_exclusions() -> None:
    private = {
        "ARCHITECTURE_GUIDE.md",
        "TECH_STACK.md",
        "PROJECT_INITIALIZATION.md",
        "AGENTS.md",
        "JOURNAL.md",
        "ROADMAP.md",
        "DECISIONS.md",
        "INTEGRATIONS.md",
        "BENCHMARK_PLAN.md",
        "notes.md",
        "docs/DECISIONS.md",
        "docs/ROADMAP.md",
        "docs/notes.private.md",
        ".env",
        ".env.local",
        "apps/web/.env.production",
        ".local/traces/demo.trace.jsonl",
        "traces.sqlite",
        "traces.sqlite3",
        "local.db",
        "benchmarks/raw/run.json",
        "benchmarks/reports/summary.md",
        "benchmarks/results/unreviewed.json",
        "artifacts/run.json",
        "dist/agentprofiler-0.1.0-py3-none-any.whl",
        ".venv/pyvenv.cfg",
        "coverage.xml",
    }
    public = {
        "README.md",
        "ARCHITECTURE.md",
        "BENCHMARK.md",
        "SECURITY.md",
        "THREAT_MODEL.md",
        ".env.example",
        ".gitignore",
        ".gitattributes",
        "pyproject.toml",
        "uv.lock",
        ".github/workflows/ci.yml",
        "benchmarks/results/.gitkeep",
    }
    repo_root = Path(__file__).resolve().parents[2]
    paths = subprocess.check_output(
        ["git", "check-ignore", "--no-index", "--", *sorted(private | public)],
        cwd=repo_root,
        text=True,
    )
    assert set(paths.splitlines()) == private


def test_no_ignored_files_in_index() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    tracked = subprocess.check_output(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-from=.gitignore"],
        cwd=repo_root,
        text=True,
    )
    assert not tracked, f"Files tracked despite repository exclusions: {tracked}"
