"""Load tasks, invoke the agent, score the diff, and check gates."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from coding_eval.invoker import Invoker, Observation
from coding_eval.models import Task, TaskScore, Verdict, WorkspaceScore
from coding_eval.scoring import aggregate, check_gates, combine, score_applied_diff

Judge = Callable[[Task, str], Verdict]


@dataclass
class EvalConfig:
    agent_name: str
    function_name: str
    tasks_dir: Path
    judge_model_id: str
    judge_region: str
    cloudwatch_namespace: str
    gates: dict[str, dict[str, float]]


@dataclass
class EvalReport:
    agent_name: str
    passed: bool
    stats: dict[str, float]
    failures: list[str]
    tasks: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent_name,
            "passed": self.passed,
            "stats": self.stats,
            "failures": self.failures,
            "tasks": self.tasks,
        }


def load_config(path: Path) -> EvalConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent
    judge = raw.get("judge") or {}
    gates = raw.get("gates") or {}
    return EvalConfig(
        agent_name=raw["agent"]["name"],
        function_name=raw["agent"]["function_name"],
        tasks_dir=base / raw["tasks_dir"],
        judge_model_id=judge.get("model_id", "amazon.nova-micro-v1:0"),
        judge_region=judge.get("region", "ap-southeast-2"),
        cloudwatch_namespace=raw.get("cloudwatch", {}).get("namespace", "AgentCoreEval"),
        gates={name: dict(bounds) for name, bounds in gates.items()},
    )


def load_tasks(tasks_dir: Path) -> list[Task]:
    if not tasks_dir.is_dir():
        raise ValueError(f"missing tasks dir: {tasks_dir}")
    tasks: list[Task] = []
    for path in sorted(item for item in tasks_dir.iterdir() if item.is_dir()):
        prompt_path = path / "prompt.txt"
        workspace = path / "workspace"
        hidden = path / "hidden_tests"
        if not prompt_path.is_file() or not workspace.is_dir() or not hidden.is_dir():
            raise ValueError(f"{path.name} is missing prompt, workspace, or hidden_tests")
        prompt = prompt_path.read_text(encoding="utf-8").strip()
        if not prompt:
            raise ValueError(f"{path.name} has an empty prompt")
        tasks.append(Task(path.name, prompt, workspace, hidden))
    if not tasks:
        raise ValueError(f"no tasks in {tasks_dir}")
    return tasks


def run_evaluation(
    config: EvalConfig,
    tasks: list[Task],
    invoker: Invoker,
    judge_task: Judge,
) -> EvalReport:
    scores: list[TaskScore] = []
    with tempfile.TemporaryDirectory(prefix="coding-eval-") as tmp:
        work_root = Path(tmp)
        for task in tasks:
            observation = invoker.invoke(task)
            scores.append(_score_one(task, observation, work_root, judge_task))

    stats = aggregate(scores)
    failures = check_gates(stats, config.gates)
    return EvalReport(
        agent_name=config.agent_name,
        passed=not failures,
        stats=stats,
        failures=failures,
        tasks=[_row(score) for score in scores],
    )


def _score_one(
    task: Task,
    observation: Observation,
    work_root: Path,
    judge_task: Judge,
) -> TaskScore:
    result = observation.agent_result
    raw_diff = result.get("diff")
    diff = raw_diff if isinstance(raw_diff, str) else ""
    duration_raw = result.get("duration_s")
    duration_s = float(duration_raw) if isinstance(duration_raw, int | float) else 0.0
    exit_code = result.get("exit_code") if isinstance(result.get("exit_code"), int) else None
    ok = (
        observation.ok
        and observation.status_code == 200
        and result.get("status") == "success"
    )
    if not ok:
        note = observation.invoke_error or _message(result) or "invoke failed"
        workspace = WorkspaceScore(0.0, 0, 0, None, note)
        return combine(
            task.id,
            workspace,
            diff="",
            duration_s=duration_s,
            exit_code=exit_code,
            verdict=None,
        )

    workspace = score_applied_diff(task, diff, work_root)
    verdict = judge_task(task, diff)
    return combine(
        task.id,
        workspace,
        diff=diff,
        duration_s=duration_s,
        exit_code=exit_code,
        verdict=verdict,
    )


def _message(result: dict[str, Any]) -> str:
    message = result.get("message")
    return message if isinstance(message, str) else ""


def _row(score: TaskScore) -> dict[str, Any]:
    return {
        "task_id": score.task_id,
        "tests_pass_rate": score.tests_pass_rate,
        "tests_passed": score.tests_passed,
        "tests_total": score.tests_total,
        "lint_errors": score.lint_errors,
        "diff_lines": score.diff_lines,
        "files_changed": score.files_changed,
        "duration_s": score.duration_s,
        "exit_code": score.exit_code,
        "judge_score": score.judge_score,
        "judge_error": score.judge_error,
        "note": score.note,
    }
