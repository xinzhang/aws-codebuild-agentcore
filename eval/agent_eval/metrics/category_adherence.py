from agent_eval.metrics.base import Metric, register_metric
from agent_eval.metrics.llm_judge import _verdict
from agent_eval.models import Case, MetricResult, Observation


@register_metric
class CategoryAdherence(Metric):
    """The judge decides whether the text is actually the requested category."""

    name = "category_adherence"

    def applies_to(self, case: Case) -> bool:
        return not case.expects_error

    def evaluate(self, case: Case, observation: Observation) -> MetricResult:
        verdict = _verdict(case, observation)
        if isinstance(verdict, MetricResult):
            return verdict

        return MetricResult.check(
            bool(verdict.adheres),
            verdict.reason if verdict.adheres else f"Off category: {verdict.reason}",
        )
