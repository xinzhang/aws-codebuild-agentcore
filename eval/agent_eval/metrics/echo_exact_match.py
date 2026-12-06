from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class EchoExactMatch(Metric):
    """The agent reply is exactly ``Echo: <prompt>``."""

    name = "echo_exact_match"

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

        expected = f"Echo: {case.prompt}"
        actual = observation.response

        return MetricResult.check(
            actual == expected,
            "Exact match" if actual == expected else f"Expected {expected!r}, got {actual!r}",
        )
