from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class ErrorHandling(Metric):
    """Invalid inputs are rejected with the expected status code and error type.

    Uses the case's ``expect.status_code`` (default 400) and ``expect.error_type``.
    """

    name = "error_handling"

    def applies_to(self, case: Case) -> bool:
        return case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

        expected_status = case.expect.get("status_code", 400)
        expected_type = case.expect["error_type"]

        actual_status = observation.status_code
        actual_type = observation.body.get("errorType")

        ok = actual_status == expected_status and actual_type == expected_type

        return MetricResult.check(
            ok,
            f"Got {actual_status} {actual_type}"
            + ("" if ok else f", expected {expected_status} {expected_type}"),
        )
