"""Metric plugins. Importing a module registers its metric."""

from agent_eval.metrics import (  # noqa: F401
    echo_exact_match,
    error_handling,
    input_preserved,
    latency,
    response_schema,
)
from agent_eval.metrics.base import (
    Metric,
    get_metric,
    register_metric,
    registered_metrics,
)

__all__ = ["Metric", "get_metric", "register_metric", "registered_metrics"]
