from words import word_count


def test_counts() -> None:
    assert word_count("one two  three") == 3


def test_empty() -> None:
    assert word_count("") == 0
    assert word_count("   ") == 0
