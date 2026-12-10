"""Build and parse a headless Claude Code invocation. Bedrock only."""

from __future__ import annotations

import json
import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Tools the model may call. Web and MCP tools are not in this list.
# --tools limits what exists; --allowedTools auto-approves that same list;
# --permission-mode dontAsk denies anything else that would prompt.
ALLOWED_TOOLS = ("Read", "Edit", "Write", "Bash", "Grep", "Glob")
DISALLOWED_TOOLS = ("WebFetch", "WebSearch")

SYSTEM_PROMPT = (
    "You are a coding agent. The current directory is the repository. "
    "Change only what the task asks for. "
    "Do not add dependencies, network calls, or files outside this directory. "
    "Keep the edit small and the code readable."
)

USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class ClaudeReport:
    message: str
    cost_usd: float | None
    usage: dict[str, int] | None
    is_error: bool


def claude_command(prompt: str, *, max_turns: int) -> list[str]:
    tools = ",".join(ALLOWED_TOOLS)
    denied = ",".join(DISALLOWED_TOOLS)
    return [
        "claude",
        "-p",
        prompt,
        "--output-format",
        "json",
        "--tools",
        tools,
        "--allowedTools",
        tools,
        "--disallowedTools",
        denied,
        "--permission-mode",
        "dontAsk",
        "--max-turns",
        str(max_turns),
        "--bare",
        "--append-system-prompt",
        SYSTEM_PROMPT,
    ]


def claude_env(base: dict[str, str]) -> dict[str, str]:
    """Environment for the CLI. Drops Anthropic API keys so Bedrock is the only path."""

    env = dict(base)
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    env["CLAUDE_CODE_USE_BEDROCK"] = "1"
    env.setdefault("AWS_REGION", "ap-southeast-2")
    env.setdefault("AWS_DEFAULT_REGION", env["AWS_REGION"])
    model = env.get("ANTHROPIC_MODEL", "").strip()
    if not model:
        raise RuntimeError("ANTHROPIC_MODEL is not set")
    env["ANTHROPIC_MODEL"] = model
    env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = model
    env.setdefault("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
    env.setdefault("GIT_AUTHOR_NAME", "coding-agent")
    env.setdefault("GIT_AUTHOR_EMAIL", "coding-agent@localhost")
    env.setdefault("GIT_COMMITTER_NAME", "coding-agent")
    env.setdefault("GIT_COMMITTER_EMAIL", "coding-agent@localhost")
    return env


def parse_claude_stdout(stdout: str) -> ClaudeReport:
    data = _load_json_object(stdout)
    if data is None:
        text = stdout.strip()
        return ClaudeReport(text[:4000], None, None, True)

    message = data.get("result")
    if not isinstance(message, str):
        fallback = data.get("error") or data.get("message") or ""
        message = fallback if isinstance(fallback, str) else ""

    cost_raw = data.get("total_cost_usd")
    cost = float(cost_raw) if isinstance(cost_raw, int | float) else None
    usage = _usage(data.get("usage"))
    return ClaudeReport(message.strip(), cost, usage, bool(data.get("is_error")))


def run_command(
    command: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> CommandResult:
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc.pid)
        stdout, stderr = proc.communicate()
        note = "Timed out"
        err = f"{stderr or ''}{note}"
        return CommandResult(124, stdout or "", err)
    code = proc.returncode if proc.returncode is not None else 1
    return CommandResult(code, stdout or "", stderr or "")


def positive_int(env: dict[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if value < 1:
        return default
    return value


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def _load_json_object(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.rfind("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict):
        return None
    return data


def _usage(raw: object) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    usage: dict[str, int] = {}
    for key in USAGE_KEYS:
        value = raw.get(key)
        if isinstance(value, int):
            usage[key] = value
    return usage or None
