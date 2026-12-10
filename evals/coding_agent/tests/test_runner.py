from pathlib import Path

from coding_eval.invoker import Observation
from coding_eval.models import Task, Verdict
from coding_eval.reporting import publish_cloudwatch, to_markdown
from coding_eval.runner import load_config, load_tasks, run_evaluation
from coding_eval.scoring import diff_stats


class FakeInvoker:
    def __init__(self, diff: str) -> None:
        self.diff = diff
        self.calls: list[str] = []

    def invoke(self, task: Task) -> Observation:
        self.calls.append(task.id)
        if task.id != "add_two":
            body = {
                "agentResult": {
                    "status": "success",
                    "diff": "",
                    "exit_code": 0,
                    "duration_s": 0.1,
                },
            }
            return Observation({"statusCode": 200, "body": body}, 10)
        return Observation(
            {
                "statusCode": 200,
                "body": {
                    "agentResult": {
                        "status": "success",
                        "diff": self.diff,
                        "exit_code": 0,
                        "duration_s": 1.5,
                    }
                },
            },
            20,
        )


def test_run_scores_hidden_tests_and_gates(tmp_path: Path) -> None:
    config = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    tasks = [task for task in load_tasks(config.tasks_dir) if task.id == "add_two"]
    diff = _add_diff(tasks[0], tmp_path)
    judged: list[str] = []

    def judge(task: Task, agent_diff: str) -> Verdict:
        judged.append(task.id)
        if not agent_diff.strip():
            return Verdict(None, "", "Judge failed: empty")
        return Verdict(4, "looks right")

    report = run_evaluation(config, tasks, FakeInvoker(diff), judge)
    assert report.tasks[0]["tests_pass_rate"] == 1
    assert report.tasks[0]["judge_score"] == 4
    assert report.tasks[0]["diff_lines"] == diff_stats(diff)[0]
    assert judged == ["add_two"]
    assert report.stats["tests_pass_rate"] == 1
    assert report.passed


def test_invoke_failure_scores_zero_and_skips_the_judge() -> None:
    config = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    task = next(item for item in load_tasks(config.tasks_dir) if item.id == "add_two")

    class Down:
        def invoke(self, task: Task) -> Observation:
            return Observation(None, 5, "Timeout")

    def forbid(task: Task, diff: str) -> Verdict:
        raise AssertionError("judge should not run")

    report = run_evaluation(config, [task], Down(), forbid)
    assert report.tasks[0]["tests_pass_rate"] == 0
    assert report.tasks[0]["judge_score"] is None
    assert report.tasks[0]["judge_error"] is None
    assert report.passed is False
    assert any("tests_pass_rate" in item for item in report.failures)


def test_publish_does_not_call_aws() -> None:
    config = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    task = next(item for item in load_tasks(config.tasks_dir) if item.id == "word_count")

    class Empty:
        def invoke(self, task: Task) -> Observation:
            return Observation(
                {
                    "statusCode": 200,
                    "body": {
                        "agentResult": {
                            "status": "success",
                            "diff": "",
                            "exit_code": 1,
                            "duration_s": 0.2,
                        }
                    },
                },
                1,
            )

    report = run_evaluation(
        config,
        [task],
        Empty(),
        lambda task, diff: Verdict(None, "", "Judge failed: down"),
    )
    sent: list[dict] = []

    class CloudWatch:
        def put_metric_data(self, **kwargs: object) -> None:
            sent.append(kwargs)

    count = publish_cloudwatch(report, "AgentCoreEval", CloudWatch())
    assert count == 1 + len(report.stats)
    assert sent[0]["Namespace"] == "AgentCoreEval"
    names = {item["MetricName"] for item in sent[0]["MetricData"]}  # type: ignore[index]
    assert "eval_passed" in names
    assert "tests_pass_rate" in names
    assert "mean_judge_score" not in names
    markdown = to_markdown(report)
    assert "FAILED" in markdown


def _add_diff(task: Task, tmp_path: Path) -> str:
    import os
    import subprocess

    dest = tmp_path / "repo"
    dest.mkdir()
    (dest / "math_utils.py").write_text(
        (task.workspace / "math_utils.py").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "coding-agent",
            "GIT_AUTHOR_EMAIL": "coding-agent@localhost",
            "GIT_COMMITTER_NAME": "coding-agent",
            "GIT_COMMITTER_EMAIL": "coding-agent@localhost",
        }
    )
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
    proc = subprocess.run(
        ["git", "diff", "--cached", "--no-color"],
        cwd=dest,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout
