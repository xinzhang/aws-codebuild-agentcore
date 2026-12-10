"""One Bedrock judge call shared by the score and adherence metrics.

The judge returns JSON: {"score": 1-5, "adheres": true/false, "reason": "..."}.
Jokes are scored for funniness. Ice-breakers are scored for engagement and
appropriateness. Unit tests patch ``converse`` and never call AWS.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

DEFAULT_MODEL_ID = "amazon.nova-micro-v1:0"
DEFAULT_REGION = "ap-southeast-2"
DEFAULT_PASS_THRESHOLD = 3


@dataclass
class Verdict:
    score: int | None
    adheres: bool | None
    reason: str
    error: str | None = None


@dataclass
class _Settings:
    model_id: str = DEFAULT_MODEL_ID
    region: str = DEFAULT_REGION
    pass_threshold: int = DEFAULT_PASS_THRESHOLD


_settings = _Settings()
_cache: dict[tuple, Verdict] = {}


def configure(*, model_id: str, region: str, pass_threshold: int) -> None:
    global _settings
    threshold = int(pass_threshold)
    if not 1 <= threshold <= 5:
        raise ValueError(f"pass_threshold must be from 1 to 5, got {threshold}")
    _settings = _Settings(model_id=model_id, region=region, pass_threshold=threshold)
    clear()


def pass_threshold() -> int:
    return _settings.pass_threshold


def clear() -> None:
    _cache.clear()


def assess(case_id: str, category: str, kind: str, prompt: str, text: str) -> Verdict:
    key = (case_id, category, kind, prompt, text, _settings.model_id)
    cached = _cache.get(key)
    if cached is not None:
        return cached

    try:
        import boto3

        raw = converse(
            boto3.client("bedrock-runtime", region_name=_settings.region),
            _settings.model_id,
            _prompt(category, kind, prompt, text),
        )
        verdict = _parse(raw)
    except Exception as exc:  # noqa: BLE001 - recorded on the metric result
        verdict = Verdict(None, None, "", f"Judge failed: {type(exc).__name__}: {exc}")

    _cache[key] = verdict
    return verdict


def converse(client, model_id: str, prompt: str) -> str:
    response = client.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 300, "temperature": 0},
    )
    blocks = response["output"]["message"]["content"]
    return "".join(block.get("text", "") for block in blocks)


def _prompt(category: str, kind: str, prompt: str, text: str) -> str:
    if kind == "joke":
        rubric = (
            "Score funniness from 1 (not funny) to 5 (a line people would repeat). "
            "A 3 is a real joke with a mild payoff."
        )
    else:
        rubric = (
            "Score engagement and appropriateness from 1 (awkward or off-topic) "
            "to 5 (warm, specific, and easy to answer). A 3 is friendly and usable."
        )

    return (
        "You are a strict judge for a small-talk agent.\n"
        f"Category: {category}\n"
        f"Kind: {kind}\n"
        f"What the person asked for: {prompt}\n"
        f"Agent text:\n{text}\n\n"
        f"{rubric}\n"
        "Also decide whether the text actually is that category "
        "(adheres true or false). A pun that is really a weather report does not adhere.\n"
        'Reply with JSON only: {"score": <integer 1-5>, "adheres": <true or false>, '
        '"reason": "<one short sentence>"}'
    )


def _parse(raw: str) -> Verdict:
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        raise ValueError("Judge did not return JSON")

    data = json.loads(match.group(0))
    score_raw = data["score"]
    score = int(score_raw)
    if float(score_raw) != score or not 1 <= score <= 5:
        raise ValueError(f"Score {score_raw!r} is outside 1-5")

    adheres = data["adheres"]
    if isinstance(adheres, str):
        adheres = adheres.strip().lower() in {"true", "yes"}
    if not isinstance(adheres, bool):
        raise ValueError("adheres must be a boolean")

    reason = str(data.get("reason", "")).strip()
    return Verdict(score, adheres, reason or "No reason given")
