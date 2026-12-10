"""OpenTelemetry attributes for one coding-agent run.

The process does not create a TracerProvider. opentelemetry-instrument
registers one, and these attributes are set on that provider's span.
"""

from __future__ import annotations

from typing import Any


def set_eval_attributes(
    span: Any,
    *,
    task_id: str,
    diff_lines: int,
    files_changed: int,
    duration_s: float,
    exit_code: int,
    model_id: str,
) -> None:
    span.set_attribute("eval.task_id", task_id)
    span.set_attribute("eval.diff_lines", diff_lines)
    span.set_attribute("eval.files_changed", files_changed)
    span.set_attribute("eval.duration_s", duration_s)
    span.set_attribute("eval.exit_code", exit_code)
    span.set_attribute("gen_ai.operation.name", "invoke_agent")
    span.set_attribute("gen_ai.system", "aws.bedrock")
    if model_id:
        span.set_attribute("gen_ai.request.model", model_id)


def default_tracer() -> Any:
    from opentelemetry import trace

    return trace.get_tracer("coding-agent")
