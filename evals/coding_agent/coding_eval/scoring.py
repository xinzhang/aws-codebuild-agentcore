"""Score a diff with hidden pytest and ruff. No AWS calls."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from coding_eval.models import Task, TaskScore, Verdict, WorkspaceScore


def diff_stats(diff: str) -> tuple[int, int]:
    """Return (changed lines, files) for a unified diff."""

    files = 0
    lines = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            files += 1
        elif line.startswith(("+++", "---")):
            continue
        elif line.startswith(("+", "-")):
            lines += 1
    return lines, files


def pass_rate_from_junit(xml_text: str) -> tuple[float, int, int]:
    root = ET.fromstring(xml_text)
    suites = list(root.findall("testsuite")) if root.tag == "testsuites" else [root]
    tests = failures = errors = 0
    for suite in suites:
        tests += int(suite.attrib.get("tests", "0"))
        failures += int(suite.attrib.get("failures", "0"))
        errors += int(suite.attrib.get("errors", "0"))
    if tests == 0:
        return 0.0, 0, 0
    passed = tests - failures - errors
    return passed / tests, passed, tests


def lint_error_count(stdout: str) -> int:
    data = json.loads(stdout or "[]")
    if not isinstance(data, list):
        raise ValueError("ruff did not return a list")
    return len(data)


def aggregate(scores: list[TaskScore]) -> dict[str, float]:
    if not scores:
        raise ValueError("no task scores")
    stats: dict[str, float] = {
        "tests_pass_rate": sum(item.tests_pass_rate for item in scores) / len(scores),
        "mean_diff_lines": sum(item.diff_lines for item in scores) / len(scores),
        "mean_duration_s": sum(item.duration_s for item in scores) / len(scores),
    }
    lint_values = [item.lint_errors for item in scores if item.lint_errors is not None]
    if lint_values:
        stats["mean_lint_errors"] = sum(lint_values) / len(lint_values)
    judged = [item.judge_score for item in scores if item.judge_score is not None]
    if judged:
        stats["mean_judge_score"] = sum(judged) / len(judged)
    stats["judge_failures"] = float(sum(1 for item in scores if item.judge_error))
    return stats


def check_gates(
    stats: dict[str, float],
    gates: dict[str, dict[str, float]],
) -> list[str]:
    failures: list[str] = []
    for stat, bounds in gates.items():
        value = stats.get(stat)
        if value is None:
            failures.append(f"{stat} not available")
            continue
        if "min" in bounds and value < bounds["min"]:
            failures.append(f"{stat}={value:g} < min {bounds['min']:g}")
        if "max" in bounds and value > bounds["max"]:
            failures.append(f"{stat}={value:g} > max {bounds['max']:g}")
    return failures


def combine(
    task_id: str,
    workspace: WorkspaceScore,
    *,
    diff: str,
    duration_s: float,
    exit_code: int | None,
    verdict: Verdict | None,
) -> TaskScore:
    lines, files = diff_stats(diff)
    return TaskScore(
        task_id=task_id,
        tests_pass_rate=workspace.tests_pass_rate,
        tests_passed=workspace.tests_passed,
        tests_total=workspace.tests_total,
        lint_errors=workspace.lint_errors,
        diff_lines=lines,
        files_changed=files,
        duration_s=duration_s,
        exit_code=exit_code,
        judge_score=None if verdict is None else verdict.score,
        judge_error=None if verdict is None else verdict.error,
        note=workspace.note,
    )


def score_applied_diff(task: Task, diff: str, work_root: Path) -> WorkspaceScore:
    """Copy the fixture, apply the diff, run hidden tests and ruff."""

    dest = work_root / task.id
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task.workspace, dest)
    _git(["init", "-b", "main"], dest)
    _git(["add", "-A"], dest)
    _git(["commit", "--allow-empty", "-m", "fixture"], dest)

    if diff.strip():
        patch = dest / ".agent.diff"
        text = diff if diff.endswith("\n") else diff + "\n"
        patch.write_text(text, encoding="utf-8")
        applied = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", str(patch.name)],
            cwd=dest,
            check=False,
            capture_output=True,
            text=True,
        )
        patch.unlink(missing_ok=True)
        if applied.returncode != 0:
            detail = (applied.stderr or applied.stdout or "git apply failed").strip()
            return WorkspaceScore(0.0, 0, 0, None, detail)

    shutil.copytree(task.hidden_tests, dest / "hidden_tests")
    junit = dest / "junit.xml"
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "hidden_tests",
            "--junitxml",
            str(junit),
            "-q",
            "--tb=no",
            "--noconftest",
            "-p",
            "no:cacheprovider",
        ],
        cwd=dest,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if junit.is_file():
        rate, passed, total = pass_rate_from_junit(junit.read_text(encoding="utf-8"))
    else:
        rate, passed, total = 0.0, 0, 0

    lint = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "json",
            "--exclude",
            "hidden_tests",
            ".",
        ],
        cwd=dest,
        check=False,
        capture_output=True,
        text=True,
    )
    lint_errors: int | None
    if lint.returncode in {0, 1}:
        try:
            lint_errors = lint_error_count(lint.stdout)
        except (json.JSONDecodeError, ValueError):
            lint_errors = None
    else:
        lint_errors = None
    return WorkspaceScore(rate, passed, total, lint_errors)


def _git(args: list[str], cwd: Path) -> None:
    env = os.environ.copy()
    env.setdefault("GIT_AUTHOR_NAME", "coding-agent")
    env.setdefault("GIT_AUTHOR_EMAIL", "coding-agent@localhost")
    env.setdefault("GIT_COMMITTER_NAME", "coding-agent")
    env.setdefault("GIT_COMMITTER_EMAIL", "coding-agent@localhost")
    proc = subprocess.run(
        ["git", "-c", "core.autocrlf=false", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "git failed").strip()
        raise RuntimeError(detail)
