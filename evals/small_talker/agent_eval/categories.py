"""Joke and ice-breaker categories shared by the eval metrics.

Keep this list in sync with agents/small_talker/main.py and lambda/handler.py.
"""

JOKE_CATEGORIES = frozenset({"pun", "dad", "tech", "wordplay", "absurd"})

ICEBREAKER_CATEGORIES = frozenset({
    "meeting-opener",
    "team-standup",
    "networking",
    "first-day",
})

ALL_CATEGORIES = JOKE_CATEGORIES | ICEBREAKER_CATEGORIES


def kind_for(category: str) -> str | None:
    if category in JOKE_CATEGORIES:
        return "joke"
    if category in ICEBREAKER_CATEGORIES:
        return "ice-breaker"
    return None
