from evens import filter_even


def test_evens() -> None:
    assert filter_even([1, 2, 0, -4, 5]) == [2, 0, -4]


def test_empty() -> None:
    assert filter_even([]) == []
