"""Metric plugins. Importing a module registers its metric."""

from agent_eval.metrics import (  # noqa: F401
    category_adherence,
    error_handling,
    format_check,
    latency,
    llm_judge,
    response_schema,
)
from agent_eval.metrics.base import (
    Metric,
    get_metric,
    register_metric,
    registered_metrics,
)

__all__ = ["Metric", "get_metric", "register_metric", "registered_metrics"]
