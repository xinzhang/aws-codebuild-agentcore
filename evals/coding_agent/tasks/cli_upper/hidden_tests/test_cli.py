from cli import main


def test_plain(capsys) -> None:
    main(["hello"])
    assert capsys.readouterr().out.strip() == "hello"


def test_upper(capsys) -> None:
    main(["--upper", "Hello"])
    assert capsys.readouterr().out.strip() == "HELLO"
