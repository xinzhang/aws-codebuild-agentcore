from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class InputPreserved(Metric):
    """The prompt reached the agent unchanged (Unicode, whitespace, quotes...)."""

    name = "input_preserved"

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

        received = observation.agent_result.get("input")

        if received == case.prompt:
            return MetricResult.check(True, f"Preserved {len(case.prompt)} characters")

        return MetricResult.check(
            False, f"Agent received {received!r}, sent {case.prompt!r}"
        )
