"""Materialize a task workspace and collect the git diff. No model calls."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

MAX_SNAPSHOT_BYTES = 20 * 1024 * 1024
MAX_DIFF_CHARS = 500_000


def diff_stats(diff: str) -> tuple[int, int]:
    """Return (changed lines, files) for a unified diff."""

    files = 0
    lines = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            files += 1
        elif line.startswith(("+++", "---")):
            continue
        elif line.startswith(("+", "-")):
            lines += 1
    return lines, files


def task_workspace(tasks_root: Path, task_id: str) -> Path:
    root = tasks_root.resolve()
    path = (root / task_id / "workspace").resolve()
    if root not in path.parents:
        raise ValueError("invalid task_id")
    if not path.is_dir():
        raise FileNotFoundError(task_id)
    return path


def copy_workspace(src: Path, dest: Path) -> None:
    """Copy the starting files. Never copy a hidden_tests directory."""

    shutil.copytree(
        src,
        dest,
        ignore=shutil.ignore_patterns("hidden_tests", ".git"),
    )
    strip_hidden_tests(dest)


def strip_hidden_tests(root: Path) -> None:
    if not root.exists():
        return
    for path in sorted(root.rglob("hidden_tests"), reverse=True):
        if path.is_dir():
            shutil.rmtree(path)


def extract_snapshot(data: bytes, dest: Path, uri: str) -> None:
    if len(data) > MAX_SNAPSHOT_BYTES:
        raise ValueError("snapshot is too large")
    dest.mkdir(parents=True, exist_ok=True)
    if uri.endswith(".zip"):
        _extract_zip(data, dest)
    else:
        _extract_tar(data, dest)
    strip_hidden_tests(dest)


def init_git_repo(path: Path) -> None:
    _git(["init", "-b", "main"], path)
    _git(["add", "-A"], path)
    _git(["commit", "--allow-empty", "-m", "task snapshot"], path)


def collect_diff(path: Path) -> tuple[str, bool]:
    """Stage everything and return (diff, truncated)."""

    _git(["add", "-A"], path)
    diff = _git(["diff", "--cached", "--no-color", "--no-ext-diff"], path)
    if len(diff) <= MAX_DIFF_CHARS:
        return diff, False
    return diff[:MAX_DIFF_CHARS], True


def _extract_zip(data: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            _ensure_inside(dest, info.filename)
        archive.extractall(dest)


def _extract_tar(data: bytes, dest: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
        for member in archive.getmembers():
            if member.issym() or member.islnk():
                raise ValueError("snapshot links are not allowed")
            _ensure_inside(dest, member.name)
        archive.extractall(dest, filter="data")


def _ensure_inside(dest: Path, name: str) -> None:
    if not name or name.startswith(("/", "\\")) or ".." in Path(name).parts:
        raise ValueError("snapshot path escapes the workspace")
    root = dest.resolve()
    target = (dest / name).resolve()
    if target != root and root not in target.parents:
        raise ValueError("snapshot path escapes the workspace")


def _git(args: list[str], cwd: Path) -> str:
    env = os.environ.copy()
    env.setdefault("GIT_AUTHOR_NAME", "coding-agent")
    env.setdefault("GIT_AUTHOR_EMAIL", "coding-agent@localhost")
    env.setdefault("GIT_COMMITTER_NAME", "coding-agent")
    env.setdefault("GIT_COMMITTER_EMAIL", "coding-agent@localhost")
    proc = subprocess.run(
        ["git", "-c", "core.autocrlf=false", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "git failed").strip()
        raise RuntimeError(detail)
    return proc.stdout
