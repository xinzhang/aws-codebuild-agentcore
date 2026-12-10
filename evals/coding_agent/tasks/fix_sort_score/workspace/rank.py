def rank(players: list[dict[str, object]]) -> list[str]:
    ordered = sorted(players, key=lambda player: str(player["name"]))
    return [str(player["name"]) for player in ordered]
