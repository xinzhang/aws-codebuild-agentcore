import main


def test_style_guide_covers_every_category():

    for category in main.JOKE_CATEGORIES + main.ICEBREAKER_CATEGORIES:
        guide = main.category_style_guide(category)
        assert isinstance(guide, str) and guide.strip()

    assert "Unknown" in main.category_style_guide("limerick")


def test_empty_prompt_does_not_call_the_model(monkeypatch):

    monkeypatch.setattr(main, "generate_small_talk", _forbid_model)

    result = main.handle({"prompt": "   ", "category": "pun"})

    assert result["status"] == "error"
    assert "prompt" in result["message"]


def test_unknown_category_is_a_clear_error(monkeypatch):

    monkeypatch.setattr(main, "generate_small_talk", _forbid_model)

    result = main.handle({"prompt": "hello", "category": "limerick"})

    assert result["status"] == "error"
    assert "limerick" in result["message"]
    assert "pun" in result["message"]
    assert result["category"] == "limerick"


def test_joke_response_schema(monkeypatch):

    monkeypatch.setattr(
        main,
        "generate_small_talk",
        lambda prompt, category: '"Why did the deploy break? It needed a commit-ment."',
    )

    result = main.handle({"prompt": "  deploys  ", "category": " tech "})

    assert result["status"] == "success"
    assert result["agent"] == "small-talker"
    assert result["category"] == "tech"
    assert result["kind"] == "joke"
    assert result["text"] == "Why did the deploy break? It needed a commit-ment."
    assert result["text"].count("\n") == 0
    assert result["architecture"]
    assert result["version"] == main.APP_VERSION
    assert "T" in result["timestamp"]


def test_ice_breaker_kind(monkeypatch):

    monkeypatch.setattr(
        main,
        "generate_small_talk",
        lambda prompt, category: "Welcome in.\nWhat is one thing you want from this review?",
    )

    result = main.handle(
        {"prompt": "a design review", "category": "meeting-opener"}
    )

    assert result["kind"] == "ice-breaker"
    assert result["category"] == "meeting-opener"
    assert result["text"].count("\n") == 1


def test_extra_joke_lines_are_joined(monkeypatch):

    monkeypatch.setattr(
        main,
        "generate_small_talk",
        lambda prompt, category: "Why did the build fail?\nIt could not commit.",
    )

    result = main.handle({"prompt": "deploys", "category": "tech"})

    assert "\n" not in result["text"]
    assert "Why did the build fail?" in result["text"]
    assert "commit" in result["text"]


def test_ice_breaker_keeps_two_lines(monkeypatch):

    monkeypatch.setattr(
        main,
        "generate_small_talk",
        lambda prompt, category: "Welcome.\nWhat do you want from this?\nA third line.",
    )

    result = main.handle({"prompt": "a review", "category": "meeting-opener"})

    assert result["text"] == "Welcome.\nWhat do you want from this?"


def test_model_failure_is_an_error_payload(monkeypatch):

    def explode(prompt, category):
        raise RuntimeError("throttled")

    monkeypatch.setattr(main, "generate_small_talk", explode)

    result = main.handle({"prompt": "hello", "category": "dad"})

    assert result["status"] == "error"
    assert result["message"] == "The model call failed"


def _forbid_model(*args, **kwargs):

    raise AssertionError("model should not be called")
