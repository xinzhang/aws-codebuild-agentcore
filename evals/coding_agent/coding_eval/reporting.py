"""JSON report, Markdown summary, and CloudWatch metrics."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coding_eval.runner import EvalReport


def write_json(report: EvalReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def to_markdown(report: EvalReport) -> str:
    lines = [
        f"## Coding agent evaluation: {'PASSED' if report.passed else 'FAILED'}",
        "",
        f"Agent: `{report.agent_name}` · Tasks: {len(report.tasks)}",
        "",
        "| Stat | Value |",
        "|---|---|",
    ]
    for key, value in report.stats.items():
        lines.append(f"| `{key}` | {_fmt(value)} |")
    if report.failures:
        lines += ["", "### Gates", ""]
        lines += [f"- {item}" for item in report.failures]
    weak = [
        task for task in report.tasks
        if task["tests_pass_rate"] < 1 or task.get("judge_error")
    ]
    if weak:
        lines += [
            "",
            "### Tasks to look at",
            "",
            "| Task | Tests | Lint | Judge | Note |",
            "|---|---|---|---|---|",
        ]
        for task in weak:
            judge = task["judge_score"]
            if judge is None:
                judge = task.get("judge_error") or "—"
            lint = "—" if task["lint_errors"] is None else task["lint_errors"]
            note = str(task.get("note") or "").replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| `{task['task_id']}` | {_fmt(task['tests_pass_rate'])} "
                f"| {lint} | {judge} | {note} |"
            )
    return "\n".join(lines) + "\n"


def publish_cloudwatch(report: EvalReport, namespace: str, client: Any) -> int:
    timestamp = datetime.now(UTC)
    dims = {"Agent": report.agent_name}
    data = [
        _datum("eval_passed", 1.0 if report.passed else 0.0, dims, timestamp),
    ]
    for stat, value in report.stats.items():
        data.append(_datum(stat, value, dims, timestamp))
    for start in range(0, len(data), 500):
        client.put_metric_data(Namespace=namespace, MetricData=data[start:start + 500])
    return len(data)


def _datum(name: str, value: float, dims: dict[str, str], timestamp: datetime) -> dict[str, Any]:
    if name.endswith("_s"):
        unit = "Seconds"
    elif name.endswith("_ms"):
        unit = "Milliseconds"
    else:
        unit = "None"
    return {
        "MetricName": name,
        "Dimensions": [{"Name": key, "Value": item} for key, item in dims.items()],
        "Timestamp": timestamp,
        "Value": float(value),
        "Unit": unit,
    }


def _fmt(value: float | None) -> str:
    if value is None:
        return "—"
    if float(value).is_integer():
        return f"{value:.0f}"
    return f"{value:.3g}"
