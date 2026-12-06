from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class ResponseSchema(Metric):
    """Successful responses have the expected shape and values.

    Params:
      architecture: expected ``agentResult.architecture`` (default ``aarch64``)
    """

    name = "response_schema"

    BODY_FIELDS = {"status": str, "sessionId": str, "qualifier": str, "agentResult": dict}

    AGENT_FIELDS = {
        "status": str,
        "agent": str,
        "version": str,
        "input": str,
        "response": str,
        "architecture": str,
        "timestamp": str,
    }

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        if not observation.ok:
            return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

        problems: list[str] = []

        if observation.status_code != 200:
            problems.append(f"statusCode={observation.status_code}")

        problems += _check_fields("body", observation.body, self.BODY_FIELDS)
        problems += _check_fields("agentResult", observation.agent_result, self.AGENT_FIELDS)

        if observation.body.get("status") != "success":
            problems.append(f"body.status={observation.body.get('status')!r}")

        if observation.agent_result.get("status") != "success":
            problems.append(f"agentResult.status={observation.agent_result.get('status')!r}")

        expected_arch = self.params.get("architecture", "aarch64")
        if observation.agent_result.get("architecture") != expected_arch:
            problems.append(
                f"architecture={observation.agent_result.get('architecture')!r}, "
                f"expected {expected_arch!r}"
            )

        if case.session_id and observation.body.get("sessionId") != case.session_id:
            problems.append(
                f"sessionId={observation.body.get('sessionId')!r}, sent {case.session_id!r}"
            )

        return MetricResult.check(not problems, "; ".join(problems) or "Schema valid")


def _check_fields(prefix: str, data: dict, fields: dict[str, type]) -> list[str]:
    problems = []
    for key, expected_type in fields.items():
        if key not in data:
            problems.append(f"{prefix}.{key} missing")
        elif not isinstance(data[key], expected_type):
            problems.append(
                f"{prefix}.{key} is {type(data[key]).__name__}, expected {expected_type.__name__}"
            )
    return problems
