"""Report outputs: JSON file, Markdown summary and CloudWatch metrics."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_eval.runner import EvalReport


def write_json(report: EvalReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def to_markdown(report: EvalReport) -> str:
    lines = [
        f"## Agent Evaluation: {'✅ PASSED' if report.passed else '❌ FAILED'}",
        "",
        f"Agent: `{report.agent_name}` · Dataset: `{report.dataset}` · Cases: {len(report.cases)}",
        "",
        "| Metric | Result | Stats | Thresholds |",
        "|---|---|---|---|",
    ]

    for metric in report.metrics:
        stats = ", ".join(f"{k}={_fmt(v)}" for k, v in metric.stats.items())
        thresholds = ", ".join(
            f"{stat} {op} {_fmt(v)}"
            for stat, bounds in metric.thresholds.items()
            for op, v in (("≥", bounds.get("min")), ("≤", bounds.get("max")))
            if v is not None
        ) or "—"
        result = "✅" if metric.passed else "❌ " + "; ".join(metric.failures)
        lines.append(f"| `{metric.name}` | {result} | {stats} | {thresholds} |")

    failed_cases = [
        (case["id"], name, result["explanation"])
        for case in report.cases
        for name, result in case["metrics"].items()
        if result["label"] == "FAIL"
    ]

    if failed_cases:
        lines += ["", "### Failed cases", "", "| Case | Metric | Explanation |", "|---|---|---|"]
        lines += [f"| `{cid}` | `{name}` | {_escape(text)} |" for cid, name, text in failed_cases]

    return "\n".join(lines) + "\n"


def publish_cloudwatch(
    report: EvalReport,
    namespace: str,
    client: Any,
    extra_dimensions: dict[str, str] | None = None,
) -> int:
    """Publish every aggregate stat as a CloudWatch metric.

    MetricName = stat (e.g. pass_rate, p95_ms); dimensions Agent + Metric.
    Also publishes an overall ``eval_passed`` (1/0). Returns datapoints sent.
    """
    timestamp = datetime.now(timezone.utc)
    base_dims = {"Agent": report.agent_name, **(extra_dimensions or {})}

    data = [
        _datum("eval_passed", 1.0 if report.passed else 0.0, base_dims, timestamp)
    ]

    for metric in report.metrics:
        dims = {**base_dims, "Metric": metric.name}
        for stat, value in metric.stats.items():
            data.append(_datum(stat, value, dims, timestamp))

    # PutMetricData accepts up to 1000 datums per call; batch defensively.
    for start in range(0, len(data), 500):
        client.put_metric_data(Namespace=namespace, MetricData=data[start:start + 500])

    return len(data)


def _datum(name: str, value: float, dims: dict[str, str], timestamp: datetime) -> dict[str, Any]:
    return {
        "MetricName": name,
        "Dimensions": [{"Name": k, "Value": v} for k, v in dims.items()],
        "Timestamp": timestamp,
        "Value": float(value),
        "Unit": "Milliseconds" if name.endswith("_ms") else "None",
    }


def _fmt(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.0f}" if float(value).is_integer() or abs(value) >= 100 else f"{value:.3g}"


def _escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
