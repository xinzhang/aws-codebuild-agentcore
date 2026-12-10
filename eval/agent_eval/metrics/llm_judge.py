from agent_eval import judge
from agent_eval.categories import kind_for
from agent_eval.metrics.base import Metric, register_metric
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class LlmJudge(Metric):
    """Bedrock judge score from 1 to 5.

    Jokes are scored for funniness. Ice-breakers are scored for engagement
    and appropriateness. A case passes when the score is at least
    ``pass_threshold`` (config ``judge.pass_threshold``, overridable here).

    Params:
      pass_threshold: optional override of the config threshold (1-5)
    """

    name = "llm_judge"

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        verdict = _verdict(case, observation)
        if isinstance(verdict, MetricResult):
            return verdict

        threshold = int(self.params.get("pass_threshold", judge.pass_threshold()))
        ok = verdict.score is not None and verdict.score >= threshold
        return MetricResult(
            "PASS" if ok else "FAIL",
            float(verdict.score) if verdict.score is not None else None,
            f"score {verdict.score}/5 (pass ≥ {threshold}): {verdict.reason}",
        )

    def aggregate(self, results: list[MetricResult]) -> dict[str, float]:
        stats = super().aggregate(results)
        scores = [result.value for result in results if result.value is not None]
        if scores:
            stats["mean_score"] = sum(scores) / len(scores)
        return stats


def _verdict(case: Case, observation: Observation):
    """Shared pre-check used by the judge metrics. Returns a Verdict or a failure."""

    if not observation.ok:
        return MetricResult.check(False, f"Invocation failed: {observation.invoke_error}")

    if observation.agent_result.get("status") != "success":
        return MetricResult.check(
            False,
            f"Agent status {observation.agent_result.get('status')!r}: "
            f"{observation.agent_result.get('message', '')}",
        )

    category = case.input.get("category")
    kind = kind_for(category) if isinstance(category, str) else None
    text = observation.text

    if not kind or not isinstance(text, str) or not text.strip():
        return MetricResult.check(False, "No category or text to judge")

    verdict = judge.assess(
        case.id,
        category,
        kind,
        str(case.prompt),
        text,
    )

    if verdict.error:
        # Leave the score empty so a throttled call does not pull the mean to zero.
        return MetricResult("FAIL", None, verdict.error)

    return verdict
