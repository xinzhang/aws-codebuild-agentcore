import io
import json
import zipfile
from pathlib import Path

import pytest
from claude_run import CommandResult
from service import handle
from workspace import diff_stats, extract_snapshot


class FakeSpan:
    def __init__(self) -> None:
        self.attributes: dict[str, object] = {}

    def set_attribute(self, key: str, value: object) -> None:
        self.attributes[key] = value

    def __enter__(self) -> "FakeSpan":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class FakeTracer:
    def __init__(self) -> None:
        self.span = FakeSpan()
        self.name = ""

    def start_as_current_span(self, name: str) -> FakeSpan:
        self.name = name
        return self.span


ENV = {
    "ANTHROPIC_MODEL": "au.anthropic.claude-sonnet-4-6",
    "AWS_REGION": "ap-southeast-2",
    "ANTHROPIC_API_KEY": "should-not-leak",
    "PATH": "/usr/bin",
}


def test_validation_does_not_run_claude(tmp_path: Path) -> None:
    def forbid(*args: object, **kwargs: object) -> CommandResult:
        raise AssertionError("claude should not run")

    tracer = FakeTracer()
    result = handle(
        {"prompt": "   "},
        runner=forbid,
        tasks_root=tmp_path,
        workspace_parent=tmp_path / "work",
        tracer=tracer,
        environ=ENV,
    )

    assert result["status"] == "error"
    assert "prompt" in result["message"]
    assert tracer.span.attributes["eval.exit_code"] == -1
    assert tracer.span.attributes["eval.diff_lines"] == 0
    assert tracer.name == "invoke_agent"


def test_requires_exactly_one_source(tmp_path: Path) -> None:
    result = handle(
        {"prompt": "do it", "task_id": "add_two", "snapshot_s3_uri": "s3://b/a.zip"},
        runner=_forbid,
        tasks_root=tmp_path,
        workspace_parent=tmp_path / "work",
        tracer=FakeTracer(),
        environ=ENV,
    )
    assert result["status"] == "error"
    assert "exactly one" in result["message"]


def test_unknown_task_does_not_run_claude(tmp_path: Path) -> None:
    result = handle(
        {"prompt": "do it", "task_id": "missing"},
        runner=_forbid,
        tasks_root=tmp_path,
        workspace_parent=tmp_path / "work",
        tracer=FakeTracer(),
        environ=ENV,
    )
    assert result["status"] == "error"
    assert "missing" in result["message"]


def test_runs_claude_and_returns_the_diff(tmp_path: Path) -> None:
    workspace = tmp_path / "tasks" / "add_two" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "math_utils.py").write_text(
        "def add(a: int, b: int) -> int:\n    raise NotImplementedError\n",
        encoding="utf-8",
    )
    hidden = tmp_path / "tasks" / "add_two" / "hidden_tests"
    hidden.mkdir()
    (hidden / "test_secret.py").write_text("SECRET = True\n", encoding="utf-8")
    seen: dict[str, object] = {}

    def runner(command: list[str], cwd: Path, env: dict[str, str], timeout: float) -> CommandResult:
        seen["command"] = command
        seen["timeout"] = timeout
        seen["env"] = env
        assert not list(cwd.rglob("hidden_tests"))
        assert not list(cwd.rglob("test_secret.py"))
        (cwd / "math_utils.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8",
        )
        stdout = json.dumps(
            {
                "result": "Implemented add.",
                "total_cost_usd": 0.02,
                "usage": {"input_tokens": 11, "output_tokens": 5, "ignored": "nope"},
            }
        )
        return CommandResult(0, stdout, "")

    tracer = FakeTracer()
    result = handle(
        {"prompt": "Implement add", "task_id": "add_two"},
        runner=runner,
        tasks_root=tmp_path / "tasks",
        workspace_parent=tmp_path / "work",
        tracer=tracer,
        environ={**ENV, "CLAUDE_TIMEOUT_SECONDS": "30", "CLAUDE_MAX_TURNS": "4"},
    )

    command = seen["command"]
    assert isinstance(command, list)
    assert command[:3] == ["claude", "-p", "Implement add"]
    assert command[command.index("--output-format") + 1] == "json"
    assert "Read,Edit,Write,Bash,Grep,Glob" in command
    assert "--permission-mode" in command
    assert "dontAsk" in command
    assert "--bare" in command
    assert command[command.index("--max-turns") + 1] == "4"
    env = seen["env"]
    assert isinstance(env, dict)
    assert env["CLAUDE_CODE_USE_BEDROCK"] == "1"
    assert "ANTHROPIC_API_KEY" not in env
    assert env["ANTHROPIC_MODEL"] == "au.anthropic.claude-sonnet-4-6"
    assert seen["timeout"] == 30

    assert result["status"] == "success"
    assert result["agent"] == "coding-agent"
    assert result["task_id"] == "add_two"
    assert result["exit_code"] == 0
    assert "return a + b" in result["diff"]
    assert result["diff_lines"] == diff_stats(result["diff"])[0]
    assert result["files_changed"] == 1
    assert result["cost_usd"] == 0.02
    assert result["usage"] == {"input_tokens": 11, "output_tokens": 5}
    assert result["duration_s"] >= 0
    assert result["message"] == "Implemented add."

    attrs = tracer.span.attributes
    assert attrs["eval.task_id"] == "add_two"
    assert attrs["eval.diff_lines"] == result["diff_lines"]
    assert attrs["eval.files_changed"] == 1
    assert attrs["eval.exit_code"] == 0
    assert attrs["eval.duration_s"] == result["duration_s"]
    assert attrs["gen_ai.operation.name"] == "invoke_agent"
    assert attrs["gen_ai.request.model"] == "au.anthropic.claude-sonnet-4-6"

    # The workspace is removed after the call.
    assert list((tmp_path / "work").glob("*")) == []


def test_timeout_keeps_a_partial_diff(tmp_path: Path) -> None:
    workspace = tmp_path / "tasks" / "add_two" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "math_utils.py").write_text("x = 1\n", encoding="utf-8")

    def runner(command: list[str], cwd: Path, env: dict[str, str], timeout: float) -> CommandResult:
        (cwd / "math_utils.py").write_text("x = 2\n", encoding="utf-8")
        return CommandResult(124, "", "Timed out")

    result = handle(
        {"prompt": "change x", "task_id": "add_two"},
        runner=runner,
        tasks_root=tmp_path / "tasks",
        workspace_parent=tmp_path / "work",
        tracer=FakeTracer(),
        environ=ENV,
    )
    assert result["status"] == "success"
    assert result["exit_code"] == 124
    assert result["message"] == "Timed out"
    assert "x = 2" in result["diff"]


def test_snapshot_zip_is_the_workspace(tmp_path: Path) -> None:
    def runner(command: list[str], cwd: Path, env: dict[str, str], timeout: float) -> CommandResult:
        assert (cwd / "hello.py").read_text(encoding="utf-8") == "VALUE = 1\n"
        assert not (cwd / "hidden_tests").exists()
        return CommandResult(0, json.dumps({"result": "ok"}), "")

    result = handle(
        {"prompt": "look", "snapshot_s3_uri": "s3://tasks/snap.zip"},
        runner=runner,
        tasks_root=tmp_path / "tasks",
        workspace_parent=tmp_path / "work",
        tracer=FakeTracer(),
        snapshot_downloader=lambda uri: _zip_bytes(),
        environ=ENV,
    )
    assert result["status"] == "success"
    assert result["task_id"] is None
    assert result["snapshot_s3_uri"] == "s3://tasks/snap.zip"


def test_zip_slip_is_rejected(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../escape.py", "pwned = True\n")
    with pytest.raises(ValueError, match="escapes"):
        extract_snapshot(buffer.getvalue(), tmp_path / "out", "s3://tasks/snap.zip")


def test_image_copies_every_workspace_and_not_hidden_tests() -> None:
    repo = Path(__file__).resolve().parents[3]
    dockerfile = (repo / "agents" / "coding_agent" / "Dockerfile").read_text(encoding="utf-8")
    tasks = repo / "evals" / "coding_agent" / "tasks"
    names = sorted(path.name for path in tasks.iterdir() if path.is_dir())
    assert names, "expected task fixtures"
    for name in names:
        needle = f"evals/coding_agent/tasks/{name}/workspace"
        assert needle in dockerfile
        assert (tasks / name / "hidden_tests").is_dir()
        assert not list((tasks / name / "workspace").rglob("hidden_tests"))
    copy_lines = [
        line for line in dockerfile.splitlines() if line.startswith("COPY ")
    ]
    assert copy_lines
    assert all("hidden_tests" not in line for line in copy_lines)
    assert "ANTHROPIC_API_KEY" not in dockerfile
    assert "ANTHROPIC_MODEL=au.anthropic.claude-sonnet-4-6" in dockerfile


def _forbid(*args: object, **kwargs: object) -> CommandResult:
    raise AssertionError("claude should not run")


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.py", "VALUE = 1\n")
        archive.writestr("hidden_tests/test_secret.py", "SECRET = True\n")
    return buffer.getvalue()
