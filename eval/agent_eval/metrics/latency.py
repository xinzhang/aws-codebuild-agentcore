import math

from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class Latency(Metric):
    """Round-trip latency (client -> Lambda -> AgentCore -> agent -> back).

    Per case it records the latency; thresholds apply to the aggregate
    stats ``p50_ms``, ``p95_ms`` and ``max_ms``. Failed invocations are
    recorded as FAIL and excluded from the percentiles.
    """

    name = "latency"

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult("FAIL", None, f"Invocation failed: {observation.invoke_error}")

        return MetricResult("PASS", round(observation.latency_ms, 1), f"{observation.latency_ms:.0f} ms")

    def aggregate(self, results: list[MetricResult]) -> dict[str, float]:
        values = sorted(r.value for r in results if r.passed and r.value is not None)

        stats = super().aggregate(results)

        if values:
            stats.update(
                p50_ms=_percentile(values, 50),
                p95_ms=_percentile(values, 95),
                max_ms=values[-1],
            )

        return stats


def _percentile(sorted_values: list[float], percent: float) -> float:
    """Nearest-rank percentile."""
    rank = max(1, math.ceil(percent / 100 * len(sorted_values)))
    return sorted_values[rank - 1]
