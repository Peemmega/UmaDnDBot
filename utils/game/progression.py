from utils.race.race_dice import (
    get_phase_from_turn,
)
from utils.dice.dice_presets import MAX_SPEED_PHASE
from utils.race.race_weather import is_wet_lane

ACCELERATION_SCALE = {
    "Front": (0.12, 0.1, 0.08, 0.08),
    "Pace": (0.10, 0.10, 0.10, 0.10),
    "Late": (0.08, 0.08, 0.12, 0.1),
    "End": (0.08, 0.08, 0.11, 0.11),
}

ACCELERATION_BASE = 0.8
ACCELERATION_BASE_SCALER = 2


def acceleration_power_factor(game) -> float:
    """Power multiplier for acceleration; testNewBalance room rule doubles it."""
    rules = (game or {}).get("game_rules") or {}
    return 3.0 if rules.get("testNewBalance") else ACCELERATION_BASE_SCALER


def acceleration_aptitude_modifier(player: dict) -> float:
    """Track aptitude multiplier, applied last on acceleration only."""
    effective_stats = (player or {}).get("effective_race_stats") or {}
    return float(effective_stats.get("track_modifier", 1) or 1)


def incrase_speed_by_acceleration(game, player: dict, multiple):
    race_profile = player.get("race_profile", {})
    effective_stats = player.get("effective_race_stats") or {}
    style = player["style"]
    current_max_speed = player.get("current_max_speed", 0)

    power_stat = race_profile.get("power", 1) * acceleration_power_factor(game)

    speed_cap_base = 0
    phase = get_phase_from_turn(game["turn"], game["max_turn"])

    style_rule = MAX_SPEED_PHASE[style]
    scale_up = ACCELERATION_SCALE[style][phase - 1]

    if phase == 4:
        speed_cap_base = style_rule["last_spurt"]
    elif phase == 3:
        speed_cap_base = style_rule["late"]
    else:
        speed_cap_base = style_rule["mid"]

    max_speed_cap = (
        speed_cap_base
        + effective_stats.get("effective_speed", race_profile.get("speed", 0))
        + max(0, int(player.get("zone_speed_cap_bonus", 0) or 0))
    )

    increase_speed = (ACCELERATION_BASE + (scale_up * power_stat)) * multiple
    if is_wet_lane(game, player.get("current_lane")):
        increase_speed *= 0.50
    increase_speed *= acceleration_aptitude_modifier(player)

    new_speed = min(max_speed_cap, current_max_speed + increase_speed)
    player["current_max_speed"] = new_speed
