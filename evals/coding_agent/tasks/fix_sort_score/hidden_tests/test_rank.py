from rank import rank


def test_rank_by_score_then_name() -> None:
    players = [
        {"name": "ada", "score": 2},
        {"name": "bea", "score": 5},
        {"name": "cam", "score": 5},
    ]
    assert rank(players) == ["bea", "cam", "ada"]
