from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class FormatCheck(Metric):
    """Jokes are one line. Ice-breakers are one or two lines.

    Blank lines are ignored. The kind on the agent result selects the limit.
    """

    name = "format_check"

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

        kind = observation.agent_result.get("kind")
        text = observation.text
        lines = _content_lines(text)

        if kind == "joke":
            ok = len(lines) == 1
            limit = "exactly 1 line"
        elif kind == "ice-breaker":
            ok = 1 <= len(lines) <= 2
            limit = "1 or 2 lines"
        else:
            return MetricResult.check(False, f"Unexpected kind {kind!r}")

        return MetricResult.check(
            ok,
            f"{len(lines)} content line(s); {kind} allows {limit}",
        )


def _content_lines(text) -> list[str]:
    if not isinstance(text, str):
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]
