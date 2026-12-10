"""Task fixtures and per-task scores. No I/O."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Task:
    id: str
    prompt: str
    workspace: Path
    hidden_tests: Path


@dataclass(frozen=True)
class WorkspaceScore:
    tests_pass_rate: float
    tests_passed: int
    tests_total: int
    lint_errors: int | None
    note: str = ""


@dataclass(frozen=True)
class Verdict:
    score: int | None
    reason: str
    error: str | None = None


@dataclass(frozen=True)
class TaskScore:
    task_id: str
    tests_pass_rate: float
    tests_passed: int
    tests_total: int
    lint_errors: int | None
    diff_lines: int
    files_changed: int
    duration_s: float
    exit_code: int | None
    judge_score: int | None
    judge_error: str | None
    note: str = ""
