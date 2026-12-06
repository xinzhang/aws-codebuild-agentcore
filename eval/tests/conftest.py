import re
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL_DIR))

from agent_eval.models import Observation  # noqa: E402

SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{32,99}")


class FakeEchoInvoker:
    """Mimics agentcore-echo-invoker + the echo agent without AWS.

    ``transform`` lets tests simulate a broken agent.
    """

    def __init__(self, transform=None, latency_ms: float = 100.0):
        self.transform = transform or (lambda prompt: f"Echo: {prompt}")
        self.latency_ms = latency_ms
        self.calls: list[dict[str, Any]] = []

    def invoke(self, payload: dict[str, Any]) -> Observation:
        self.calls.append(payload)
        return Observation(self._respond(payload), self.latency_ms)

    def _respond(self, payload: dict[str, Any]) -> dict[str, Any]:
        prompt = payload.get("prompt")

        if not isinstance(prompt, str) or not prompt.strip():
            return _error(400, "InvalidPrompt")

        session_id = payload.get("sessionId")
        if session_id is not None and not SESSION_ID_PATTERN.fullmatch(str(session_id)):
            return _error(400, "InvalidSessionId")

        return {
            "statusCode": 200,
            "body": {
                "status": "success",
                "sessionId": session_id or str(uuid4()),
                "qualifier": "DEFAULT",
                "agentResult": {
                    "status": "success",
                    "agent": "agentcore-echo-agent",
                    "version": "1.0.0",
                    "input": prompt,
                    "response": self.transform(prompt),
                    "architecture": "aarch64",
                    "timestamp": "2026-12-06T00:00:00+00:00",
                },
            },
        }


def _error(status: int, error_type: str) -> dict[str, Any]:
    return {
        "statusCode": status,
        "body": {"status": "error", "errorType": error_type, "message": "x", "sessionId": None},
    }


@pytest.fixture
def fake_invoker():
    return FakeEchoInvoker()


@pytest.fixture
def eval_dir():
    return EVAL_DIR
