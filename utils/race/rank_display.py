BASE_GOLD_RANGE = 20
GOLD_RANGE_MARKER = "✨"
GOLD_LANE_TOLERANCE = 1


def get_position_group_rank_ranges(total: int) -> dict[str, tuple[int, int] | None]:
    """Rank range (inclusive) of each position group for ``total`` racers.

    Mirrors the ratio rules in ``get_position_groups`` (rank / total):
    front <= 0.55, middle 0.25..0.80, back >= 0.45.
    """
    total = int(total or 0)
    if total <= 0:
        return {"front": None, "middle": None, "back": None}
    if total == 1:
        return {"front": (1, 1), "middle": None, "back": None}

    rules = {
        "front": lambda r: r <= 0.55,
        "middle": lambda r: 0.25 <= r <= 0.80,
        "back": lambda r: r >= 0.45,
    }
    ranges: dict[str, tuple[int, int] | None] = {}
    for name, rule in rules.items():
        ranks = [rank for rank in range(1, total + 1) if rule(rank / total)]
        ranges[name] = (ranks[0], ranks[-1]) if ranks else None
    return ranges


def get_player_lane(info: dict) -> int:
    try:
        return int(info.get("current_lane", info.get("entry_number", 1)) or 1)
    except (TypeError, ValueError):
        return 1


def get_gold_range_value(info: dict, base_range: int = BASE_GOLD_RANGE) -> int:
    bonus = int(info.get("gold_range_bonus_this_turn", 0) or 0)
    penalty = abs(int(info.get("enemy_gold_range_penalty_next_turn", 0) or 0))
    weather_penalty = int(info.get("weather_gold_range_penalty", 0) or 0)
    return max(1, base_range + bonus - penalty - weather_penalty)


def get_gold_lane_tolerance(
    info: dict, base_tolerance: int = GOLD_LANE_TOLERANCE
) -> int:
    bonus = int(info.get("gold_lane_bonus_this_turn", 0) or 0)
    penalty = abs(int(info.get("enemy_gold_lane_penalty_next_turn", 0) or 0))
    return max(0, base_tolerance + bonus - penalty)


def is_in_gold_range_against(
    info: dict,
    other_info: dict,
    *,
    base_range: int = BASE_GOLD_RANGE,
    lane_tolerance: int = GOLD_LANE_TOLERANCE,
) -> bool:
    score = int(info.get("score", 0) or 0)
    other_score = int(other_info.get("score", 0) or 0)
    if abs(score - other_score) > get_gold_range_value(info, base_range):
        return False
    effective_lane_tolerance = get_gold_lane_tolerance(info, lane_tolerance)
    return (
        abs(get_player_lane(info) - get_player_lane(other_info))
        <= effective_lane_tolerance
    )


def count_gold_range_players(
    user_id,
    info: dict,
    ranked_players,
    base_range: int = BASE_GOLD_RANGE,
) -> int:
    return sum(
        1
        for other_id, other_info in ranked_players
        if other_id != user_id
        and is_in_gold_range_against(info, other_info, base_range=base_range)
    )


def is_in_gold_range(
    user_id, info: dict, ranked_players, base_range: int = BASE_GOLD_RANGE
) -> bool:
    return count_gold_range_players(user_id, info, ranked_players, base_range) > 0


def gold_range_marker(user_id, info: dict, ranked_players) -> str:
    if is_in_gold_range(user_id, info, ranked_players):
        return f" {GOLD_RANGE_MARKER}"
    return ""
