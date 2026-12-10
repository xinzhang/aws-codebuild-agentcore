import re
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL_DIR))

from agent_eval.categories import ICEBREAKER_CATEGORIES, kind_for  # noqa: E402
from agent_eval.models import Observation  # noqa: E402

SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{32,99}")

KNOWN = {
    "pun",
    "dad",
    "tech",
    "wordplay",
    "absurd",
    "meeting-opener",
    "team-standup",
    "networking",
    "first-day",
}


class FakeSmallTalkerInvoker:
    """Mimics agentcore-small-talker-invoker plus a well-behaved agent.

    ``extra_lines`` appends lines so format checks can fail.
    """

    def __init__(self, extra_lines: int = 0, latency_ms: float = 100.0):
        self.extra_lines = extra_lines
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

        category = payload.get("category")
        if not isinstance(category, str) or category.strip() not in KNOWN:
            return _error(400, "InvalidCategory")

        category = category.strip()
        kind = kind_for(category)
        if kind == "ice-breaker" or category in ICEBREAKER_CATEGORIES:
            text = f"Hello, let's talk about {prompt.strip()}.\nWhat is one thing you are hoping for?"
        else:
            text = f"A {category} joke about {prompt.strip()}."

        if self.extra_lines:
            text += "\n" + "\n".join(f"extra {i}" for i in range(self.extra_lines))

        return {
            "statusCode": 200,
            "body": {
                "status": "success",
                "sessionId": session_id or str(uuid4()),
                "qualifier": "DEFAULT",
                "agentResult": {
                    "status": "success",
                    "agent": "small-talker",
                    "version": "1.0.0",
                    "category": category,
                    "kind": kind,
                    "text": text,
                    "architecture": "aarch64",
                    "timestamp": "2026-12-10T00:00:00+00:00",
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
    return FakeSmallTalkerInvoker()


@pytest.fixture
def eval_dir():
    return EVAL_DIR
