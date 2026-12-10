import pytest

from netloc import parse_host_port


def test_parses() -> None:
    assert parse_host_port("localhost:8080") == ("localhost", 8080)


def test_last_colon() -> None:
    assert parse_host_port("::1:443") == ("::1", 443)


def test_rejects_bad_port() -> None:
    with pytest.raises(ValueError):
        parse_host_port("localhost:nope")


def test_rejects_empty_host() -> None:
    with pytest.raises(ValueError):
        parse_host_port(":80")
