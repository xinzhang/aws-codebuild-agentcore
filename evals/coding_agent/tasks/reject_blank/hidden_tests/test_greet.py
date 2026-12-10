import pytest

from greet import greet


def test_strips() -> None:
    assert greet("  Ada  ") == "Hello, Ada"


def test_blank() -> None:
    with pytest.raises(ValueError):
        greet("   ")
    with pytest.raises(ValueError):
        greet("")
