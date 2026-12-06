"""Load config and dataset, run every case through the enabled metrics,
aggregate the results and check thresholds."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agent_eval.invoker import Invoker
from agent_eval.metrics import Metric, get_metric
from agent_eval.models import Case, MetricResult


@dataclass
class MetricSpec:
    metric: Metric
    thresholds: dict[str, dict[str, float]]


@dataclass
class EvalConfig:
    agent_name: str
    function_name: str
    dataset: Path
    warmup_invocations: int
    cloudwatch_namespace: str
    metrics: list[MetricSpec]


@dataclass
class MetricSummary:
    name: str
    stats: dict[str, float]
    thresholds: dict[str, dict[str, float]]
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


@dataclass
class EvalReport:
    agent_name: str
    dataset: str
    cases: list[dict[str, Any]]
    metrics: list[MetricSummary]

    @property
    def passed(self) -> bool:
        return all(metric.passed for metric in self.metrics)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent_name,
            "dataset": self.dataset,
            "passed": self.passed,
            "metrics": [
                {
                    "name": m.name,
                    "passed": m.passed,
                    "stats": m.stats,
                    "thresholds": m.thresholds,
                    "failures": m.failures,
                }
                for m in self.metrics
            ],
            "cases": self.cases,
        }


# ----------------------------------------
# Loading
# ----------------------------------------

def load_config(path: Path) -> EvalConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    base_dir = path.parent

    metrics = [
        MetricSpec(
            metric=get_metric(name, (spec or {}).get("params")),
            thresholds=(spec or {}).get("thresholds", {}),
        )
        for name, spec in raw["metrics"].items()
    ]

    return EvalConfig(
        agent_name=raw["agent"]["name"],
        function_name=raw["agent"]["function_name"],
        dataset=base_dir / raw["dataset"],
        warmup_invocations=raw.get("runner", {}).get("warmup_invocations", 0),
        cloudwatch_namespace=raw.get("cloudwatch", {}).get("namespace", "AgentCoreEval"),
        metrics=metrics,
    )


def load_dataset(path: Path) -> list[Case]:
    cases = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            cases.append(Case.from_dict(json.loads(line)))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"{path}:{line_no}: {exc}") from exc

    ids = [case.id for case in cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"Duplicate case ids in {path}: {sorted(duplicates)}")

    return cases


# ----------------------------------------
# Running
# ----------------------------------------

def run_evaluation(
    config: EvalConfig,
    cases: list[Case],
    invoker: Invoker,
) -> EvalReport:

    # Warm-up calls avoid counting cold starts in latency stats.
    for _ in range(config.warmup_invocations):
        invoker.invoke({"prompt": "warmup"})

    per_metric: dict[str, list[MetricResult]] = {s.metric.name: [] for s in config.metrics}
    case_rows: list[dict[str, Any]] = []

    for case in cases:
        observation = invoker.invoke(case.input)

        row: dict[str, Any] = {
            "id": case.id,
            "tags": list(case.tags),
            "latency_ms": round(observation.latency_ms, 1),
            "invoke_error": observation.invoke_error,
            "metrics": {},
        }

        for spec in config.metrics:
            if not spec.metric.applies_to(case):
                continue
            result = spec.metric.evaluate(case, observation)
            per_metric[spec.metric.name].append(result)
            row["metrics"][spec.metric.name] = result.to_dict()

        case_rows.append(row)

    summaries = []
    for spec in config.metrics:
        stats = spec.metric.aggregate(per_metric[spec.metric.name])
        summaries.append(
            MetricSummary(
                name=spec.metric.name,
                stats=stats,
                thresholds=spec.thresholds,
                failures=check_thresholds(stats, spec.thresholds),
            )
        )

    return EvalReport(
        agent_name=config.agent_name,
        dataset=config.dataset.name,
        cases=case_rows,
        metrics=summaries,
    )


def check_thresholds(
    stats: dict[str, float],
    thresholds: dict[str, dict[str, float]],
) -> list[str]:
    """Return human-readable failures; empty list means all thresholds met."""
    failures = []

    for stat, bounds in thresholds.items():
        value = stats.get(stat)

        if value is None:
            failures.append(f"{stat} not available")
            continue

        if "min" in bounds and value < bounds["min"]:
            failures.append(f"{stat}={value:g} < min {bounds['min']:g}")

        if "max" in bounds and value > bounds["max"]:
            failures.append(f"{stat}={value:g} > max {bounds['max']:g}")

    return failures
