"""Core data types shared by the runner, invokers and metrics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Case:
    """One evaluation case from a dataset (one JSONL line).

    ``input`` is sent to the invoker Lambda as-is, so cases can also
    exercise invalid payloads (missing or non-string prompt, bad sessionId).
    ``expect`` describes the expected outcome; an ``error_type`` key marks
    a case that is expected to be rejected.
    """

    id: str
    input: dict[str, Any]
    expect: dict[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = ()

    @property
    def prompt(self) -> Any:
        return self.input.get("prompt")

    @property
    def category(self) -> Any:
        return self.input.get("category")

    @property
    def session_id(self) -> str | None:
        return self.input.get("sessionId")

    @property
    def expects_error(self) -> bool:
        return "error_type" in self.expect

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Case":
        if not data.get("id"):
            raise ValueError(f"Case is missing 'id': {data}")
        if not isinstance(data.get("input"), dict):
            raise ValueError(f"Case {data['id']}: 'input' must be an object")
        return cls(
            id=data["id"],
            input=data["input"],
            expect=data.get("expect", {}),
            tags=tuple(data.get("tags", ())),
        )


@dataclass(frozen=True)
class Observation:
    """What came back from invoking the agent for one case."""

    payload: dict[str, Any] | None
    latency_ms: float
    invoke_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.invoke_error is None and self.payload is not None

    @property
    def status_code(self) -> int | None:
        return (self.payload or {}).get("statusCode")

    @property
    def body(self) -> dict[str, Any]:
        body = (self.payload or {}).get("body")
        return body if isinstance(body, dict) else {}

    @property
    def agent_result(self) -> dict[str, Any]:
        result = self.body.get("agentResult")
        return result if isinstance(result, dict) else {}

    @property
    def text(self) -> Any:
        result = self.agent_result
        if "text" in result:
            return result.get("text")
        return result.get("response")

    @property
    def response(self) -> Any:
        return self.text


PASS = "PASS"
FAIL = "FAIL"


@dataclass(frozen=True)
class MetricResult:
    """Per-case metric result.

    Same shape as an AgentCore Evaluations code-based evaluator response
    (label / value / explanation), so metrics can later be reused there.
    """

    label: str
    value: float | None = None
    explanation: str = ""

    @property
    def passed(self) -> bool:
        return self.label == PASS

    @classmethod
    def check(cls, ok: bool, explanation: str = "") -> "MetricResult":
        return cls(PASS if ok else FAIL, 1.0 if ok else 0.0, explanation)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "value": self.value,
            "explanation": self.explanation,
        }
