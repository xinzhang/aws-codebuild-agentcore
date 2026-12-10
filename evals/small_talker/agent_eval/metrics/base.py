"""Metric interface and registry.

To add a metric:
  1. Create a module in this package with a ``Metric`` subclass.
  2. Decorate it with ``@register_metric`` and give it a unique ``name``.
  3. Import the module in ``metrics/__init__.py``.
  4. Enable it in ``evals/small_talker/config.yaml`` with its thresholds.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from agent_eval.models import Case, MetricResult, Observation


class Metric(ABC):

    #: Unique name used in config.yaml, reports and CloudWatch.
    name: ClassVar[str]

    def __init__(self, **params: Any) -> None:
        self.params = params

    def applies_to(self, case: Case) -> bool:
        """Whether this metric scores the given case (default: all)."""
        return True

    @abstractmethod
    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        """Score one case."""

    def aggregate(self, results: list[MetricResult]) -> dict[str, float]:
        """Summarise per-case results into named stats used for thresholds.

        Default: fraction of cases that passed.
        """
        count = len(results)
        passed = sum(result.passed for result in results)
        return {
            "pass_rate": passed / count if count else 0.0,
            "count": float(count),
        }


_REGISTRY: dict[str, type[Metric]] = {}


def register_metric(cls: type[Metric]) -> type[Metric]:
    name = getattr(cls, "name", None)
    if not name:
        raise ValueError(f"{cls.__name__} must define a 'name'")
    if name in _REGISTRY and _REGISTRY[name] is not cls:
        raise ValueError(f"Duplicate metric name: {name}")
    _REGISTRY[name] = cls
    return cls


def get_metric(name: str, params: dict[str, Any] | None = None) -> Metric:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise KeyError(f"Unknown metric '{name}'. Registered: {known}") from None
    return cls(**(params or {}))


def registered_metrics() -> list[str]:
    return sorted(_REGISTRY)
