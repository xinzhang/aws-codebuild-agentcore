"""Run one coding task and return the diff. I/O stays behind the runners passed in."""

from __future__ import annotations

import logging
import os
import platform
import shutil
import tarfile
import time
import zipfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from claude_run import (
    ClaudeReport,
    CommandResult,
    claude_command,
    claude_env,
    parse_claude_stdout,
    positive_int,
    run_command,
)
from request import Rejected, RunRequest, parse_request
from spans import default_tracer, set_eval_attributes
from workspace import (
    collect_diff,
    copy_workspace,
    diff_stats,
    extract_snapshot,
    init_git_repo,
    task_workspace,
)

logger = logging.getLogger(__name__)

APP_NAME = "coding-agent"
APP_VERSION = "1.0.0"

Runner = Callable[[list[str], Path, dict[str, str], float], CommandResult]
Downloader = Callable[[str], bytes]


class RunStats:
    def __init__(self) -> None:
        self.task_id = ""
        self.diff_lines = 0
        self.files_changed = 0
        self.duration_s = 0.0
        self.exit_code = -1
        self.model_id = ""


def handle(
    payload: object,
    *,
    runner: Runner = run_command,
    tasks_root: Path | None = None,
    workspace_parent: Path | None = None,
    tracer: Any = None,
    snapshot_downloader: Downloader | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    env_map = dict(environ) if environ is not None else dict(os.environ)
    span_tracer = tracer if tracer is not None else default_tracer()
    stats = RunStats()
    stats.model_id = env_map.get("ANTHROPIC_MODEL", "").strip()
    if isinstance(payload, dict):
        raw_task = payload.get("task_id")
        if isinstance(raw_task, str):
            stats.task_id = raw_task

    created: list[Path] = []
    with span_tracer.start_as_current_span("invoke_agent") as span:
        try:
            body = _run(
                payload,
                runner=runner,
                tasks_root=tasks_root,
                workspace_parent=workspace_parent,
                snapshot_downloader=snapshot_downloader,
                environ=env_map,
                stats=stats,
                created=created,
            )
        except Rejected as exc:
            logger.info("Rejected request: %s", exc.message)
            body = _error(exc.message, stats.task_id)
        except Exception as exc:  # noqa: BLE001 - entrypoint returns an error payload
            logger.exception("Coding agent failed: %s", type(exc).__name__)
            body = _error("The coding agent failed", stats.task_id)
        finally:
            for path in created:
                shutil.rmtree(path, ignore_errors=True)
            set_eval_attributes(
                span,
                task_id=stats.task_id,
                diff_lines=stats.diff_lines,
                files_changed=stats.files_changed,
                duration_s=stats.duration_s,
                exit_code=stats.exit_code,
                model_id=stats.model_id,
            )
    return body


def _run(
    payload: object,
    *,
    runner: Runner,
    tasks_root: Path | None,
    workspace_parent: Path | None,
    snapshot_downloader: Downloader | None,
    environ: dict[str, str],
    stats: RunStats,
    created: list[Path],
) -> dict[str, Any]:
    request = parse_request(payload)
    if request.task_id:
        stats.task_id = request.task_id

    try:
        child_env = claude_env(environ)
    except RuntimeError as exc:
        raise Rejected(str(exc)) from exc
    stats.model_id = child_env["ANTHROPIC_MODEL"]

    root = tasks_root or Path(environ.get("TASKS_ROOT", "/opt/tasks"))
    parent = workspace_parent or Path("/tmp/coding-agent")
    work = parent / uuid4().hex
    repo = work / "repo"
    work.mkdir(parents=True, exist_ok=True)
    created.append(work)

    if request.task_id:
        try:
            source = task_workspace(root, request.task_id)
        except FileNotFoundError as exc:
            raise Rejected(f"Unknown task_id '{request.task_id}'") from exc
        except ValueError as exc:
            raise Rejected(str(exc)) from exc
        copy_workspace(source, repo)
    else:
        assert request.snapshot_s3_uri is not None
        data = _download(request.snapshot_s3_uri, snapshot_downloader)
        try:
            extract_snapshot(data, repo, request.snapshot_s3_uri)
        except (ValueError, OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
            raise Rejected(str(exc)) from exc

    init_git_repo(repo)

    timeout = float(positive_int(environ, "CLAUDE_TIMEOUT_SECONDS", 600))
    max_turns = positive_int(environ, "CLAUDE_MAX_TURNS", 20)
    command = claude_command(request.prompt, max_turns=max_turns)

    started = time.perf_counter()
    completed = runner(command, repo, child_env, timeout)
    stats.duration_s = round(time.perf_counter() - started, 3)
    stats.exit_code = completed.returncode

    diff, truncated = collect_diff(repo)
    stats.diff_lines, stats.files_changed = diff_stats(diff)
    report = parse_claude_stdout(completed.stdout)
    if completed.returncode == 124 and not report.message:
        report = ClaudeReport("Timed out", report.cost_usd, report.usage, True)

    logger.info(
        "Claude finished task=%s exit=%s duration_s=%s diff_lines=%s",
        stats.task_id or "snapshot",
        stats.exit_code,
        stats.duration_s,
        stats.diff_lines,
    )
    return _success(request, report, diff, truncated, stats)


def _download(uri: str, downloader: Downloader | None) -> bytes:
    if downloader is not None:
        return downloader(uri)
    return _download_s3(uri)


def _download_s3(uri: str) -> bytes:
    import boto3

    bucket, key = _split_s3(uri)
    client = boto3.client("s3")
    response = client.get_object(Bucket=bucket, Key=key)
    body = response["Body"].read(20 * 1024 * 1024 + 1)
    if not isinstance(body, bytes):
        raise ValueError("snapshot body was not bytes")
    return body


def _split_s3(uri: str) -> tuple[str, str]:
    without = uri[len("s3://") :]
    bucket, _, key = without.partition("/")
    return bucket, key


def _success(
    request: RunRequest,
    report: ClaudeReport,
    diff: str,
    truncated: bool,
    stats: RunStats,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "status": "success",
        "agent": APP_NAME,
        "version": APP_VERSION,
        "task_id": request.task_id,
        "snapshot_s3_uri": request.snapshot_s3_uri,
        "message": report.message,
        "diff": diff,
        "diff_truncated": truncated,
        "exit_code": stats.exit_code,
        "duration_s": stats.duration_s,
        "diff_lines": stats.diff_lines,
        "files_changed": stats.files_changed,
        "architecture": platform.machine(),
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if report.usage is not None:
        body["usage"] = report.usage
    if report.cost_usd is not None:
        body["cost_usd"] = report.cost_usd
    return body


def _error(message: str, task_id: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "status": "error",
        "agent": APP_NAME,
        "version": APP_VERSION,
        "message": message,
    }
    if task_id:
        body["task_id"] = task_id
    return body
