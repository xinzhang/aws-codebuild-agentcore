"""Invokers send a case input to the deployed agent and return an Observation.

LambdaInvoker goes through the same Lambda (agentcore-small-talker-invoker) that
callers use, so the whole path Lambda -> AgentCore Runtime -> agent is
evaluated. Another invoker (e.g. calling AgentCore directly) only needs an
``invoke(payload) -> Observation`` method.
"""

from __future__ import annotations

import json
import time
from typing import Any, Protocol

from agent_eval.models import Observation


class Invoker(Protocol):
    def invoke(self, payload: dict[str, Any]) -> Observation: ...


class LambdaInvoker:

    def __init__(self, function_name: str, client: Any) -> None:
        self.function_name = function_name
        self.client = client

    def invoke(self, payload: dict[str, Any]) -> Observation:
        start = time.perf_counter()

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
            return Observation(
                None,
                latency_ms,
                f"Lambda {response['FunctionError']} error: {raw[:500].decode('utf-8', 'replace')}",
            )

        try:
            return Observation(json.loads(raw), latency_ms)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            return Observation(None, latency_ms, f"Invalid Lambda response: {exc}")


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000
