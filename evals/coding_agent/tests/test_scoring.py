import textwrap
from pathlib import Path

from coding_eval.models import Task, TaskScore, Verdict, WorkspaceScore
from coding_eval.scoring import (
    aggregate,
    check_gates,
    combine,
    diff_stats,
    lint_error_count,
    pass_rate_from_junit,
    score_applied_diff,
)

ROOT = Path(__file__).resolve().parents[1]


def test_diff_stats_counts_files_and_changed_lines() -> None:
    diff = textwrap.dedent(
        """\
        diff --git a/math_utils.py b/math_utils.py
        --- a/math_utils.py
        +++ b/math_utils.py
        @@ -1 +1 @@
        -raise NotImplementedError
        +return a + b
        """
    )
    assert diff_stats(diff) == (2, 1)


def test_junit_pass_rate_counts_failures_and_errors() -> None:
    xml = """<?xml version="1.0" ?>
    <testsuite tests="4" failures="1" errors="1" skipped="0"></testsuite>
    """
    assert pass_rate_from_junit(xml) == (0.5, 2, 4)
    assert pass_rate_from_junit("<testsuite tests=\"0\"></testsuite>") == (0.0, 0, 0)


def test_lint_error_count() -> None:
    assert lint_error_count("[]") == 0
    assert lint_error_count('[{"code": "F401"}, {"code": "E501"}]') == 2


def test_mean_judge_excludes_failed_calls() -> None:
    scores = [
        _score("a", 1.0, judge=4),
        _score("b", 0.5, judge=None, judge_error="Judge failed: ThrottlingException"),
        _score("c", 1.0, judge=2),
    ]
    stats = aggregate(scores)
    assert stats["tests_pass_rate"] == (1.0 + 0.5 + 1.0) / 3
    assert stats["mean_judge_score"] == 3
    assert stats["judge_failures"] == 1


def test_all_judge_failures_omit_the_mean() -> None:
    stats = aggregate([_score("a", 1.0, judge=None, judge_error="Judge failed")])
    assert "mean_judge_score" not in stats
    assert stats["judge_failures"] == 1


def test_gate_on_tests_pass_rate() -> None:
    gates = {"tests_pass_rate": {"min": 0.8}}
    assert check_gates({"tests_pass_rate": 0.8}, gates) == []
    assert check_gates({"tests_pass_rate": 0.79}, gates)


def test_unmodified_add_two_fails_hidden_tests(tmp_path: Path) -> None:
    task = _task("add_two")
    scored = score_applied_diff(task, "", tmp_path)
    assert scored.tests_total >= 1
    assert scored.tests_pass_rate == 0
    assert scored.lint_errors == 0


def test_fixed_add_two_passes_hidden_tests_and_ruff(tmp_path: Path) -> None:
    task = _task("add_two")
    diff = _implement_add(task, tmp_path / "draft")
    scored = score_applied_diff(task, diff, tmp_path / "score")
    assert scored.tests_pass_rate == 1
    assert scored.tests_passed == scored.tests_total
    assert scored.lint_errors == 0
    lines, files = diff_stats(diff)
    assert files == 1
    assert lines > 0


def _task(name: str) -> Task:
    path = ROOT / "tasks" / name
    return Task(
        name,
        (path / "prompt.txt").read_text(encoding="utf-8"),
        path / "workspace",
        path / "hidden_tests",
    )


def _implement_add(task: Task, draft: Path) -> str:
    import os
    import subprocess

    dest = draft / "repo"
    dest.mkdir(parents=True)
    for source in task.workspace.iterdir():
        target = dest / source.name
        target.write_bytes(source.read_bytes())
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "coding-agent"
    env["GIT_AUTHOR_EMAIL"] = "coding-agent@localhost"
    env["GIT_COMMITTER_NAME"] = "coding-agent"
    env["GIT_COMMITTER_EMAIL"] = "coding-agent@localhost"
    for args in (
        ["git", "init", "-b", "main"],
        ["git", "add", "-A"],
        ["git", "commit", "-m", "base"],
    ):
        subprocess.run(args, cwd=dest, env=env, check=True, capture_output=True)
    (dest / "math_utils.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "-A"], cwd=dest, env=env, check=True, capture_output=True)
    diff = subprocess.run(
        ["git", "diff", "--cached", "--no-color"],
        cwd=dest,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return diff.stdout


def _score(
    task_id: str,
    rate: float,
    *,
    judge: int | None,
    judge_error: str | None = None,
) -> TaskScore:
    return combine(
        task_id,
        WorkspaceScore(rate, 1, 1, 0),
        diff="",
        duration_s=1.0,
        exit_code=0,
        verdict=Verdict(judge, "ok", judge_error),
    )
