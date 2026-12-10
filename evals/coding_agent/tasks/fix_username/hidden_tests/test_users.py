from users import display_name


def test_username() -> None:
    assert display_name({"username": "ada"}) == "ada"
