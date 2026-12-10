"""Validate the AgentCore HTTP payload. No I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Keep in sync with agents/coding_agent/invoker/coding_handler.py.
TASK_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
SNAPSHOT_URI_PATTERN = re.compile(
    r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]/[A-Za-z0-9._~/-]+\.(?:zip|tar\.gz|tgz)\Z"
)

MAX_PROMPT_CHARS = 16_000


class Rejected(Exception):
    """The caller sent a payload this agent will not run."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class RunRequest:
    prompt: str
    task_id: str | None
    snapshot_s3_uri: str | None

    @property
    def label(self) -> str:
        if self.task_id:
            return self.task_id
        return self.snapshot_s3_uri or ""


def parse_request(payload: object) -> RunRequest:
    if not isinstance(payload, dict):
        raise Rejected("payload must be an object")

    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise Rejected("prompt is required")
    prompt = prompt.strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        raise Rejected("prompt is too long")

    task_id = payload.get("task_id")
    snapshot = payload.get("snapshot_s3_uri")
    if (task_id is None) == (snapshot is None):
        raise Rejected("provide exactly one of task_id or snapshot_s3_uri")

    if task_id is not None:
        if not isinstance(task_id, str) or not TASK_ID_PATTERN.fullmatch(task_id):
            raise Rejected("task_id must be a short lowercase id")
        return RunRequest(prompt, task_id, None)

    if not isinstance(snapshot, str) or not SNAPSHOT_URI_PATTERN.fullmatch(snapshot):
        raise Rejected(
            "snapshot_s3_uri must be s3://bucket/key ending in .zip, .tar.gz, or .tgz"
        )
    return RunRequest(prompt, None, snapshot)
