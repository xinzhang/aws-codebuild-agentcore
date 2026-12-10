from billing import tax_amount, total


def test_tax_amount() -> None:
    assert tax_amount(100, 0.1) == 10.0


def test_total_unchanged() -> None:
    assert total(100, 0.1) == 110.0
    assert total(50, 0) == 50.0
