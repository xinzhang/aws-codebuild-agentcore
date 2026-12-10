"""Bedrock judge for a coding diff. Failed calls are recorded, not raised.

Retry and backoff match evals/small_talker/agent_eval/judge.py: five attempts,
and only throttling is retried. Unit tests pass a fake converse and never call AWS.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from coding_eval.models import Verdict

MAX_DIFF_CHARS = 8_000


def assess(
    client: Any,
    *,
    model_id: str,
    task_prompt: str,
    diff: str,
    sleep: Callable[[float], None] = time.sleep,
) -> Verdict:
    last_error: Exception | None = None
    prompt = _prompt(task_prompt, diff)
    for attempt in range(5):
        try:
            raw = converse(client, model_id, prompt)
            return _parse(raw)
        except Exception as exc:  # noqa: BLE001 - retried, then recorded on the score
            last_error = exc
            if not _is_throttle(exc) or attempt == 4:
                break
            sleep(0.5 * (2**attempt))

    error = last_error or RuntimeError("judge failed")
    return Verdict(None, "", f"Judge failed: {type(error).__name__}: {error}")


def converse(client: Any, model_id: str, prompt: str) -> str:
    response = client.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 300, "temperature": 0},
    )
    blocks = response["output"]["message"]["content"]
    return "".join(block.get("text", "") for block in blocks)


def _prompt(task_prompt: str, diff: str) -> str:
    shown = diff
    if len(shown) > MAX_DIFF_CHARS:
        shown = shown[:MAX_DIFF_CHARS] + "\n...[diff truncated]"
    return (
        "You are a strict judge of a coding agent's git diff.\n"
        f"Task:\n{task_prompt}\n\n"
        f"Diff:\n{shown or '(empty diff)'}\n\n"
        "Score the diff from 1 to 5 on correctness (does it do the task), "
        "minimality (no unrelated edits), and readability. "
        "score is the overall integer from 1 (wrong or empty) to 5 (correct, small, clear). "
        "A 3 is a correct change that is a bit larger or rougher than it needed to be.\n"
        'Reply with JSON only: {"correctness": <1-5>, "minimality": <1-5>, '
        '"readability": <1-5>, "score": <1-5>, "reason": "<one short sentence>"}'
    )


def _parse(raw: str) -> Verdict:
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        raise ValueError("Judge did not return JSON")
    data = json.loads(match.group(0))
    score = _score(data["score"])
    for key in ("correctness", "minimality", "readability"):
        if key in data:
            _score(data[key])
    reason = str(data.get("reason", "")).strip()
    return Verdict(score, reason or "No reason given")


def _score(raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ValueError(f"Score {raw!r} is outside 1-5")
    score = int(raw)
    if float(raw) != score or not 1 <= score <= 5:
        raise ValueError(f"Score {raw!r} is outside 1-5")
    return score


def _is_throttle(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}"
    return "Throttl" in text or "Too many requests" in text
