import random
import math
from utils.dice.dice_presets import DICE_PRESET
from utils.skill.skill_presets import ICON
from utils.dice.dice_table import format_rule
from utils.display_helpers import get_stat_icon
from utils.race.rank_display import (
    get_gold_lane_tolerance,
    get_gold_range_value,
    get_player_lane,
)

# Speed raises the dice minimum by this much per Speed point.
SPEED_DICE_FLOOR_PER_POINT = 1


def _lane_match(
    player_id, other_id, player_map: dict | None, tolerance: int = 1
) -> bool:
    if not player_map:
        return True
    player = player_map.get(player_id)
    other = player_map.get(other_id)
    if not player or not other:
        return True
    return abs(get_player_lane(player) - get_player_lane(other)) <= tolerance


def count_nearby_players(
    player_id: int,
    score_map: dict[int, int],
    radius: int = 20,
    player_map: dict | None = None,
    lane_tolerance: int = 1,
) -> int:
    if player_id not in score_map:
        return 0

    player_score = score_map[player_id]

    count = 0
    for uid, score in score_map.items():
        if uid == player_id:
            continue

        if abs(player_score - score) <= radius and _lane_match(
            player_id, uid, player_map, tolerance=lane_tolerance
        ):
            count += 1

    return count


def get_phase_from_turn(turn: int, max_turn: int) -> int:
    """
    แบ่งสนามเป็น 4 phase ตามจำนวน turn ของสนาม
    เช่น
    max_turn = 8  -> phase ละ 2 turn
    max_turn = 12 -> phase ละ 3 turn
    max_turn = 16 -> phase ละ 4 turn
    """
    if max_turn <= 0:
        return 1

    phase_size = max_turn / 4
    phase = math.ceil(turn / phase_size)
    return min(max(phase, 1), 4)


def get_distance_color(
    player_id: int,
    score_map: dict[int, int],
    skill_effects: list | None = None,
    player_map: dict | None = None,
) -> str:
    """
    score_map = {user_id: score}

    ถ้าระยะห่างจากม้าที่ใกล้ที่สุด <= 20 + bonus => Gold
    ถ้ามากกว่า => White
    """

    if player_id not in score_map:
        return "Gold", 0

    player_score = score_map[player_id]

    other_scores = [score for uid, score in score_map.items() if uid != player_id]

    if not other_scores:
        return "Gold", 0

    skill_effects = skill_effects or []

    bonus = 0
    penalty = 0

    for eff in skill_effects:
        if eff.get("type") == "modify_gold_range":
            bonus += eff.get("value", 0)
        elif eff.get("type") == "modify_enemy_gold_range":
            penalty += abs(eff.get("value", 0))

    player_info = player_map.get(player_id, {}) if player_map else {}
    gold_range = get_gold_range_value(
        {
            "gold_range_bonus_this_turn": bonus,
            "enemy_gold_range_penalty_next_turn": -penalty,
            **player_info,
        }
    )
    lane_tolerance = get_gold_lane_tolerance(player_info)
    umaInRange = count_nearby_players(
        player_id,
        score_map,
        radius=gold_range,
        player_map=player_map,
        lane_tolerance=lane_tolerance,
    )

    if umaInRange > 0:
        return "Gold", umaInRange
    return "White", umaInRange


def get_dice_rule(style: str, distance_color: str, phase: int) -> dict:
    return DICE_PRESET[style][distance_color][phase]


def roll_by_rule(
    rule: dict, player_stats: dict, game_player: dict, context: dict
) -> dict:
    d = rule["d"]
    kh = rule.get("kh")

    skill_effects = context.get("skill_effects", [])

    extra_d = 0
    extra_kh = 0
    extra_floor = 0
    flat_velocity_bonus = 0
    selected_die_bonus = 0
    roll_cap_increase = 0
    total_percent_modifier = 0

    for effect in skill_effects:
        effect_type = effect.get("type")
        value = effect.get("value", 0)
        if effect_type == "add_d":
            extra_d += value
        elif effect_type == "add_kh":
            extra_kh += value
        elif effect_type == "modify_roll_floor":
            extra_floor += value
        elif effect_type == "modify_velocity":
            flat_velocity_bonus += value
        elif effect_type == "modify_roll_cap":
            roll_cap_increase += value
        elif effect_type in {"modify_roll_cap_floor", "cap_floor"}:
            roll_cap_increase += effect.get("cap", value)
            extra_floor += effect.get("floor", value)
        elif effect_type == "modify_total_percent":
            total_percent_modifier += value

    d += extra_d

    path_effect = context.get("path_effect", {})

    # Roll Dice --------------------------------------
    current_max_speed = math.floor(game_player.get("current_max_speed", 0))

    max_dice_value = (
        current_max_speed
        + roll_cap_increase
        + path_effect.get("extra_max_from_wit", 0)
        - path_effect.get("reduce_dice_value", 0)
    )

    max_dice_value
    roll_min = (
        math.floor(max_dice_value * 0.25)
        + path_effect.get("extra_floor_from_wit", 0)
        + extra_floor
        + int(player_stats.get("speed", 1) or 0) * SPEED_DICE_FLOOR_PER_POINT
    )

    max_dice_value = max(max_dice_value, roll_min)

    rolls = [random.randint(roll_min, max_dice_value) for _ in range(d)]
    original_rolls = rolls.copy()

    if kh is not None:
        kh = min(d, kh + extra_kh)
        selected = sorted(rolls, reverse=True)[:kh]
    else:
        selected = rolls.copy()

    # Roll Dice --------------------------------------
    modified_selected = []

    power_total_multiplier = path_effect.get("power_total_multiplier", 1.0)

    speed_Bonus = player_stats.get("speed", 1) * 2
    power_bonus = player_stats.get("power", 1)
    stamina_bonus = player_stats.get("stamina", 1) * 1
    effective_stats = game_player.get("effective_race_stats") or {}
    distance_percent = int(effective_stats.get("distance_percent", 0))

    gut_scale = player_stats.get("gut", 1)
    gut_base_bonus = 0
    # Kept for result compatibility; the Blocked-runner Gut bonus is applied
    # in manager.apply_lane_tactics_to_result where blocked_count is known.
    gut_pack_bonus = 0
    gut_carried_bonus = 0

    if context.get("phase", 1) >= 3:
        gut_base_bonus = gut_scale * 1
        gut_carried_bonus = max(0, int(game_player.get("gut_bonus_carried", 0) or 0))

    total_gut_bonus = max(gut_base_bonus + gut_pack_bonus, gut_carried_bonus)

    total_selected_die_bonus = 0

    for r in selected:
        value = r

        if selected_die_bonus > 0:
            value += selected_die_bonus
            total_selected_die_bonus += selected_die_bonus

        modified_selected.append(value)

    base_total = sum(selected)

    final_power_bonus = int(power_bonus * power_total_multiplier)
    subtotal = (
        sum(modified_selected)
        + final_power_bonus
        + total_gut_bonus
        + flat_velocity_bonus
        + speed_Bonus
        + stamina_bonus
    )
    distance_roll_bonus = int(round(subtotal * (distance_percent / 100)))
    total = subtotal + distance_roll_bonus
    total_percent_adjustment = int(round(total * (total_percent_modifier / 100)))
    total += total_percent_adjustment

    bonus_parts = []
    if speed_Bonus > 0:
        bonus_parts.append(f"+{speed_Bonus}{get_stat_icon('SPD')}")
    if total_gut_bonus > 0:
        bonus_parts.append(f"+{total_gut_bonus}{get_stat_icon('GUT')}")
    if final_power_bonus > 0:
        bonus_parts.append(f"+{final_power_bonus}{get_stat_icon('POW')}")
    if stamina_bonus > 0:
        bonus_parts.append(f"+{stamina_bonus}{get_stat_icon('STA')}")
    if distance_roll_bonus != 0:
        bonus_parts.append(f"{distance_percent:+d}%")
    if total_percent_modifier != 0:
        bonus_parts.append(f"{total_percent_modifier:+d}%TOTAL")
    if flat_velocity_bonus > 0:
        bonus_parts.append(f"+{flat_velocity_bonus}{ICON['Velocity']}")
    if total_selected_die_bonus > 0:
        bonus_parts.append(f"+{total_selected_die_bonus}{ICON['Velocity']}")

    dice_preview_bonus_display = " ".join(bonus_parts) if bonus_parts else "-"

    if roll_cap_increase != 0:
        bonus_parts.append(f"CAP {roll_cap_increase:+d}")
    if extra_floor != 0:
        bonus_parts.append(f"FLOOR {extra_floor:+d}")

    bonus_display = " ".join(bonus_parts) if bonus_parts else "-"
    total_display = str(total)

    display_parts = []
    temp_selected = selected.copy()

    for r in original_rolls:
        if r in temp_selected:
            display_parts.append(f"__{r}__")
            temp_selected.remove(r)
        else:
            display_parts.append(str(r))

    return {
        "rolls": original_rolls,
        "selected": selected,
        "modified_selected": modified_selected,
        "display": " , ".join(display_parts),
        "base_total": base_total,
        "gut_bonus": total_gut_bonus,
        "gut_base_bonus": gut_base_bonus,
        "gut_pack_bonus": gut_pack_bonus,
        "gut_carried_bonus": gut_carried_bonus,
        "total": total,
        "total_display": total_display,
        "bonus_display": bonus_display,
        "dice_preview_bonus_display": dice_preview_bonus_display,
    }


def roll_race_dice(
    game_player: dict,
    player_stats: dict,
    player_id: int,
    score_map: dict[int, int],
    turn: int,
    max_turn: int,
    path_effect: dict | None = None,
    skill_effects: list | None = None,
    minimum_total: int | None = None,
    player_map: dict | None = None,
) -> dict:
    phase = get_phase_from_turn(turn, max_turn)
    distance_color, nearby_count = get_distance_color(
        player_id, score_map, skill_effects or [], player_map
    )
    rule = get_dice_rule(game_player["style"], distance_color, phase)
    roll_context = {
        "distance_color": distance_color,
        "nearby_count": nearby_count,
        "path_effect": path_effect or {},
        "skill_effects": skill_effects or [],
        "turn": turn,
        "phase": phase,
    }

    attempts = 100 if minimum_total is not None else 1
    dice_result = None
    for _ in range(attempts):
        candidate = roll_by_rule(rule, player_stats, game_player, roll_context)
        if dice_result is None or candidate["total"] > dice_result["total"]:
            dice_result = candidate
        if minimum_total is None or candidate["total"] > minimum_total:
            dice_result = candidate
            break

    wit_guarantee_bonus = 0
    if minimum_total is not None and dice_result["total"] <= minimum_total:
        wit_guarantee_bonus = minimum_total + 1 - dice_result["total"]
        dice_result["total"] += wit_guarantee_bonus
        dice_result["total_display"] = str(dice_result["total"])
        wit_bonus_display = f"+{wit_guarantee_bonus}WIT"
        for bonus_key in ("bonus_display", "dice_preview_bonus_display"):
            if dice_result[bonus_key] == "-":
                dice_result[bonus_key] = wit_bonus_display
            else:
                dice_result[bonus_key] += f" {wit_bonus_display}"

    return {
        "phase": phase,
        "turn": turn,
        "distance_color": distance_color,
        "rule": rule,
        "rolls": dice_result["rolls"],
        "selected": dice_result["selected"],
        "modified_selected": dice_result["modified_selected"],
        "display": dice_result["display"],
        "base_total": dice_result["base_total"],
        "gut_bonus": dice_result["gut_bonus"],
        "gut_base_bonus": dice_result["gut_base_bonus"],
        "gut_pack_bonus": dice_result["gut_pack_bonus"],
        "gut_carried_bonus": dice_result["gut_carried_bonus"],
        "total": dice_result["total"],
        "total_display": dice_result["total_display"],
        "bonus_display": dice_result["bonus_display"],
        "dice_preview_bonus_display": dice_result["dice_preview_bonus_display"],
        "wit_guarantee_bonus": wit_guarantee_bonus,
    }


def build_dice_table_grid(dice_preset: dict, color: str) -> str:
    styles = ["Front", "Pace", "Late", "End"]
    phases = [1, 2, 3, 4]

    # header
    lines = []
    header = f"{'Style':<7} {'P1':<6} {'P2':<6} {'P3':<6} {'P4':<6}"
    lines.append(header)
    lines.append("-" * len(header))

    for style in styles:
        row = [f"{style:<7}"]

        for phase in phases:
            rule = format_rule(dice_preset[style][color][phase])
            row.append(f"{rule:<6}")

        lines.append(" ".join(row))

    return "\n".join(lines)


def build_dice_table_text(dice_preset: dict) -> tuple[str, str]:
    styles = ["Front", "Pace", "Late", "End"]
    phases = [1, 2, 3, 4]

    def build_section(color: str) -> str:
        lines = []

        for style in styles:
            parts = [f"**{style}**"]
            for phase in phases:
                rule = format_rule(dice_preset[style][color][phase])
                parts.append(f"P{phase} `{rule}`")
            lines.append(" • ".join(parts))

        return "\n".join(lines)

    white_text = build_section("White")
    gold_text = build_section("Gold")
    return white_text, gold_text
