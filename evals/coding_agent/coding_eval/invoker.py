"""Lambda invoker. Tests pass a fake client and do not call AWS."""

from __future__ import annotations

import json
import time
from typing import Any, Protocol

from coding_eval.models import Task


class Observation:
    def __init__(
        self,
        payload: dict[str, Any] | None,
        latency_ms: float,
        invoke_error: str | None = None,
    ) -> None:
        self.payload = payload
        self.latency_ms = latency_ms
        self.invoke_error = invoke_error

    @property
    def ok(self) -> bool:
        return self.invoke_error is None and self.payload is not None

    @property
    def status_code(self) -> int | None:
        if not isinstance(self.payload, dict):
            return None
        code = self.payload.get("statusCode")
        return code if isinstance(code, int) else None

    @property
    def agent_result(self) -> dict[str, Any]:
        if not isinstance(self.payload, dict):
            return {}
        body = self.payload.get("body")
        if not isinstance(body, dict):
            return {}
        result = body.get("agentResult")
        return result if isinstance(result, dict) else {}


class Invoker(Protocol):
    def invoke(self, task: Task) -> Observation: ...


class LambdaInvoker:
    def __init__(self, function_name: str, client: Any) -> None:
        self.function_name = function_name
        self.client = client

    def invoke(self, task: Task) -> Observation:
        start = time.perf_counter()
        payload = {"prompt": task.prompt, "task_id": task.id}
        try:
            response = self.client.invoke(
                FunctionName=self.function_name,
                Payload=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            )
            raw = response["Payload"].read()
        except Exception as exc:  # noqa: BLE001 - recorded as a failed observation
            return Observation(None, _elapsed_ms(start), f"{type(exc).__name__}: {exc}")

        latency_ms = _elapsed_ms(start)
        if response.get("FunctionError"):
            text = raw[:500].decode("utf-8", "replace")
            kind = response["FunctionError"]
            return Observation(None, latency_ms, f"Lambda {kind} error: {text}")
        try:
            return Observation(json.loads(raw), latency_ms)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            return Observation(None, latency_ms, f"Invalid Lambda response: {exc}")


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000
