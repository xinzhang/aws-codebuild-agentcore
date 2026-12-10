from coding_eval.judge import assess


def test_parses_a_score(monkeypatch) -> None:
    monkeypatch.setattr(
        "coding_eval.judge.converse",
        lambda client, model_id, prompt: (
            '{"correctness": 5, "minimality": 4, "readability": 4, '
            '"score": 4, "reason": "Correct and small."}'
        ),
    )
    verdict = assess(object(), model_id="amazon.nova-micro-v1:0", task_prompt="add", diff="+return")
    assert verdict.score == 4
    assert verdict.error is None
    assert "Correct" in verdict.reason


def test_throttle_retries_then_succeeds(monkeypatch) -> None:
    calls = {"n": 0}
    sleeps: list[float] = []

    def fake(client: object, model_id: str, prompt: str) -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("ThrottlingException: slow down")
        return '{"score": 3, "reason": "ok"}'

    monkeypatch.setattr("coding_eval.judge.converse", fake)
    verdict = assess(
        object(),
        model_id="amazon.nova-micro-v1:0",
        task_prompt="add",
        diff="+return",
        sleep=sleeps.append,
    )
    assert verdict.score == 3
    assert calls["n"] == 3
    assert sleeps == [0.5, 1.0]


def test_non_throttle_is_not_retried(monkeypatch) -> None:
    calls = {"n": 0}

    def fake(client: object, model_id: str, prompt: str) -> str:
        calls["n"] += 1
        raise ValueError("bad json")

    monkeypatch.setattr("coding_eval.judge.converse", fake)
    verdict = assess(
        object(),
        model_id="amazon.nova-micro-v1:0",
        task_prompt="add",
        diff="",
        sleep=lambda _seconds: (_ for _ in ()).throw(AssertionError("should not sleep")),
    )
    assert verdict.score is None
    assert verdict.error is not None
    assert "ValueError" in verdict.error
    assert calls["n"] == 1


def test_failed_judge_is_excluded_from_the_mean() -> None:
    from coding_eval.models import TaskScore
    from coding_eval.scoring import aggregate

    scores = [
        TaskScore("a", 1, 1, 1, 0, 2, 1, 1.0, 0, 5, None),
        TaskScore("b", 1, 1, 1, 0, 2, 1, 1.0, 0, None, "Judge failed: Timeout"),
    ]
    stats = aggregate(scores)
    assert stats["mean_judge_score"] == 5
    assert stats["judge_failures"] == 1
