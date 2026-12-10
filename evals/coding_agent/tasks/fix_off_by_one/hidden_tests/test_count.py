from sequence import count_up_to


def test_includes_n() -> None:
    assert count_up_to(3) == [1, 2, 3]


def test_zero_and_negative() -> None:
    assert count_up_to(0) == []
    assert count_up_to(-2) == []
