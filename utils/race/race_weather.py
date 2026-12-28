from __future__ import annotations

import random

from utils.race.race_preset_data import RACE_PRESET


WEATHER_RULE = "Weather"
WEATHER_NONE = "none"
WEATHER_RANDOM = "random"
WEATHER_WARM = "warm"
WEATHER_SUNNY = "sunny"
WEATHER_RAIN = "rainy"
WEATHER_SNOW = "snowy"
# Snow shortens the In Pack score range (base 20 -> 15).
SNOW_PACK_RANGE_PENALTY = 5
WEATHER_TYPES = (WEATHER_WARM, WEATHER_SUNNY, WEATHER_RAIN, WEATHER_SNOW)
# Random roll for stages without seasonal data (Debut and practice tracks).
DEFAULT_RANDOM_WEATHERS = (WEATHER_WARM, WEATHER_SUNNY, WEATHER_RAIN)
WEATHER_RULE_OPTIONS = (WEATHER_NONE, WEATHER_RANDOM, *WEATHER_TYPES)
WEATHER_LABELS = {
    WEATHER_NONE: "ไม่มีสภาพอากาศ",
    WEATHER_WARM: "อบอุ่น",
    WEATHER_SUNNY: "แดดจัด",
    WEATHER_RAIN: "ฝนตก",
    WEATHER_SNOW: "หิมะตก",
}
LANE_COUNT = 6
WET_LANE_COUNT = 2


def roll_weather(stage_key: str | None) -> str:
    """Pick weather that fits the stage's month and time of day."""
    weights = (RACE_PRESET.get(stage_key) or {}).get("weather_weights")
    if not weights:
        return random.choice(DEFAULT_RANDOM_WEATHERS)
    return random.choices(list(weights), weights=list(weights.values()))[0]


def initialize_race_weather(game: dict) -> str:
    """Choose the race weather once, after the room rules have been locked."""
    rules = game.get("game_rules") or {}
    selection = str(rules.get(WEATHER_RULE, WEATHER_NONE) or WEATHER_NONE).lower()
    weather = roll_weather(game.get("stage_key")) if selection == WEATHER_RANDOM else selection
    if weather not in WEATHER_TYPES:
        weather = WEATHER_NONE
    game["weather"] = weather
    # The pack range is read from each racer, so carry the weather penalty there.
    penalty = SNOW_PACK_RANGE_PENALTY if weather == WEATHER_SNOW else 0
    for player in (game.get("players") or {}).values():
        player["weather_gold_range_penalty"] = penalty
    game["wet_lanes"] = []
    game["next_wet_lanes"] = []
    return weather


def weather_label(game: dict) -> str:
    return WEATHER_LABELS.get(game.get("weather"), WEATHER_LABELS[WEATHER_NONE])


def is_sunny(game: dict) -> bool:
    return game.get("weather") == WEATHER_SUNNY


def is_raining(game: dict) -> bool:
    return game.get("weather") == WEATHER_RAIN


def schedule_next_wet_lanes(game: dict) -> list[int]:
    """Pick exactly two lanes that will be wet on the next non-final turn."""
    if not is_raining(game) or int(game.get("turn", 0) or 0) >= int(game.get("max_turn", 0) or 0):
        game["next_wet_lanes"] = []
        return []

    lanes = sorted(random.sample(range(1, LANE_COUNT + 1), k=WET_LANE_COUNT))
    game["next_wet_lanes"] = lanes
    return lanes


def advance_weather_turn(game: dict) -> list[int]:
    """Activate the lanes previewed at the end of the previous turn."""
    active_lanes = list(game.get("next_wet_lanes") or []) if is_raining(game) else []
    game["wet_lanes"] = active_lanes
    game["next_wet_lanes"] = []
    return active_lanes


def display_wet_lanes(game: dict) -> list[int]:
    """Use the next-turn preview during confirmation, otherwise active lanes."""
    if game.get("awaiting_turn_confirm"):
        return list(game.get("next_wet_lanes") or [])
    return list(game.get("wet_lanes") or [])


def is_wet_lane(game: dict, lane: int) -> bool:
    return is_raining(game) and int(lane or 0) in set(game.get("wet_lanes") or [])
