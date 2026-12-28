from __future__ import annotations

import copy
import time

from utils.database import get_player
from utils.dice.dice_presets import DICE_PRESET
from utils.profile_images import (
    is_local_filesystem_path,
    resolve_player_avatar_url,
    resolve_public_url,
)
from utils.race.race_dice import get_phase_from_turn
from utils.race.race_presets import (
    PATH_TYPE_ICON,
    PATH_TYPE_TEXT,
    RACE_PRESET,
    get_current_path_type,
)
from utils.race.runtime_stamina import get_runtime_stamina_snapshot
from utils.skill.skill_presets import SKILLS
from utils.race.race_weather import WEATHER_RULE, weather_label


# Per-player fields that the scoreboard never reads; they are big (roll logs,
# skill slots, stat breakdowns) and would otherwise be sent twice per broadcast.
SCOREBOARD_HEAVY_KEYS = frozenset({
    "last_roll",
    "skills",
    "effective_race_stats",
    "aptitude_bonus",
    "buffs",
    "race_stats",
    "zone",
})


def _player_name(user_id, player: dict) -> str:
    return (
        player.get("display_name")
        or player.get("username")
        or player.get("name")
        or str(user_id)
    )


def serialize_player(
    user_id,
    player: dict,
    rank: int | None = None,
    viewer_id: str | None = None,
    current_turn: int | None = None,
) -> dict:
    # Snapshot output must not refresh database/timing/stamina state on the
    # live player object. Several display helpers normalize fields in place.
    player = copy.deepcopy(player)
    if (
        not str(user_id).startswith("mob_")
        and not player.get("is_mob")
        and player.get("profile_role") != "trainer"
    ):
        db_player = get_player(user_id)
        if db_player:
            player["username"] = db_player.get("username") or player.get("username")
            player["profile_image_url"] = db_player.get("profile_image_url") or ""

    skill_slots = player.get("skills") or {}
    skills = []
    for slot in (1, 2, 3, 4):
        skill_id = skill_slots.get(slot) or skill_slots.get(str(slot))
        skill = SKILLS.get(skill_id) if skill_id else None
        cooldowns = player.get("skill_cooldowns") or {}
        skills.append(
            {
                "slot": slot,
                "id": skill_id,
                "name": skill.get("name") if skill else None,
                "icon": skill.get("icon") if skill else None,
                "cost": skill.get("cost", 0) if skill else 0,
                "activation": skill.get("activation", "active") if skill else None,
                "cooldown": cooldowns.get(skill_id, 0) if skill_id else 0,
            }
        )

    player_avatar = resolve_player_avatar_url(player)
    raw_thumbnail = player.get("thumnail") or player.get("thumbnail") or ""
    player_thumbnail = (
        ""
        if is_local_filesystem_path(raw_thumbnail)
        else resolve_public_url(raw_thumbnail)
    )
    if not player_thumbnail:
        player_thumbnail = str(player_avatar) if player_avatar else ""

    stamina_snapshot = get_runtime_stamina_snapshot(player)
    return {
        "id": str(user_id),
        "user_id": str(user_id),
        "name": _player_name(user_id, player),
        "username": player.get("username"),
        "avatar": str(player_avatar) if player_avatar else "",
        "profile_image_url": resolve_public_url(player.get("profile_image_url")),
        "thumbnail": player_thumbnail,
        "style": player.get("style"),
        "display_number": int(player.get("entry_number", rank or 1) or 1),
        "score": player.get("score", 0),
        "distance": player.get("score", 0),
        "rank": rank,
        "is_mob": bool(player.get("is_mob")),
        "mob_level": player.get("mob_level"),
        "ai_level": player.get("ai_level"),
        "mob_preset_key": player.get("mob_preset_key"),
        "last_roll_turn": player.get("last_roll_turn", -1),
        "has_rolled": player.get("last_roll_turn") == current_turn,
        "stamina_left": stamina_snapshot["current_stamina"],
        "current_stamina": stamina_snapshot["current_stamina"],
        "max_stamina": stamina_snapshot["max_stamina"],
        "stamina_stat": stamina_snapshot["stamina_stat"],
        "stamina_percent": stamina_snapshot["stamina_percent"],
        "current_lane": int(
            player.get("current_lane", player.get("entry_number", 1)) or 1
        ),
        "previous_lane": int(
            player.get("previous_lane", player.get("current_lane", 1)) or 1
        ),
        "pending_lane": (
            int(player.get("pending_lane", 0) or 0)
            if str(viewer_id or "") == str(user_id)
            and player.get("pending_lane") is not None
            else None
        ),
        "lane_changed": bool(player.get("lane_changed")),
        "blocked_count": int(player.get("blocked_count", 0) or 0),
        "blocked_runner_ids": [
            str(value) for value in (player.get("blocked_runner_ids") or [])
        ],
        "blocking_penalty": float(player.get("blocking_penalty", 0.0) or 0.0),
        "drafting_active": bool(player.get("drafting_active")),
        "last_stamina_drain": int(player.get("last_stamina_drain", 0) or 0),
        "wit_mana": player.get("wit_mana", 0),
        "skill_use_count": int(player.get("skill_use_count", 0) or 0),
        "current_max_speed": player.get("current_max_speed", 0),
        "zone_left": player.get("zone_left", 0),
        "reroll_left": player.get("reroll_left", 0),
        "wit_reroll_left": player.get("wit_reroll_left", 0),
        "aptitude_bonus": player.get("aptitude_bonus"),
        "effective_race_stats": player.get("effective_race_stats"),
        "race_stats": {
            stat: int((player.get("race_profile") or {}).get(stat, 0) or 0)
            for stat in ("speed", "stamina", "power", "gut", "wit")
        },
        "no_reroll_this_turn": bool(player.get("no_reroll_this_turn")),
        "used_block": bool(player.get("used_block")),
        "used_rush": bool(player.get("used_rush")),
        "action_locked": bool(player.get("action_locked")),
        "zone": player.get("zone"),
        "skills": skills,
        "last_roll": player.get("last_roll_log"),
        # Keep the client-side Gold indicator on the same rules as the race engine.
        "gold_range_bonus_this_turn": player.get("gold_range_bonus_this_turn", 0),
        "enemy_gold_range_penalty_next_turn": player.get(
            "enemy_gold_range_penalty_next_turn", 0
        ),
        "weather_gold_range_penalty": player.get("weather_gold_range_penalty", 0),
        "gold_lane_bonus_this_turn": player.get("gold_lane_bonus_this_turn", 0),
        "enemy_gold_lane_penalty_next_turn": player.get(
            "enemy_gold_lane_penalty_next_turn", 0
        ),
        "buffs": {
            "flat": player.get("next_roll_flat_bonus", 0),
            "dice": player.get("next_roll_add_d", 0),
            "keep_highest": player.get("next_roll_add_kh", 0),
            "floor": player.get("next_roll_floor_bonus", 0),
            "selected": player.get("next_roll_selected_die_bonus", 0),
            "cap": player.get("next_roll_cap_bonus", 0),
        },
    }


def serialize_room(
    game: dict, room_id: str | None = None, user_id: str | None = None
) -> dict:
    stage_key = game.get("stage_key")
    preset = RACE_PRESET.get(stage_key, {})
    ranked = sorted(
        game.get("players", {}).items(),
        key=lambda item: item[1].get("score", 0),
        reverse=True,
    )
    rank_by_id = {
        player_id: index for index, (player_id, _) in enumerate(ranked, start=1)
    }

    players = []
    for player_id, player in game.get("players", {}).items():
        players.append(
            serialize_player(
                player_id,
                player,
                rank_by_id.get(player_id),
                str(user_id) if user_id else None,
                game.get("turn", 0),
            )
        )

    turn = game.get("turn", 0)
    max_turn = game.get("max_turn", 0)
    current_path_type = get_current_path_type(game) if turn else None
    owner_id = str(game.get("owner_id"))
    phase = game.get("phase")
    if game.get("ended"):
        phase = "ended"
    elif game.get("started"):
        phase = "running"
    else:
        phase = "waiting"
    return {
        "room_id": room_id or str(game.get("room_id") or ""),
        "room_code": (room_id or str(game.get("room_id") or ""))[-6:].upper(),
        "updated_at": int(game.get("updated_at") or time.time()),
        "owner_id": owner_id,
        "my_player_id": str(user_id) if user_id else None,
        "stage_key": stage_key,
        "race_history_id": game.get("race_history_id"),
        "record_type": game.get("record_type", "practice"),
        "game_rules": {
            "AllowSkill": (game.get("game_rules") or {}).get("AllowSkill", True),
            "DreamMode": (game.get("game_rules") or {}).get("DreamMode", False),
            "NoDebuff": (game.get("game_rules") or {}).get("NoDebuff", False),
            WEATHER_RULE: (game.get("game_rules") or {}).get(WEATHER_RULE, "none"),
        },
        "weather": {
            "condition": game.get("weather", "none"),
            "label": weather_label(game),
            "wet_lanes": list(game.get("wet_lanes") or []),
            "next_wet_lanes": list(game.get("next_wet_lanes") or []),
        },
        "race_name": game.get("stage_name"),
        "track": game.get("track"),
        "distance": game.get("distance"),
        "image": preset.get("image"),
        "thumbnail": preset.get("thumnail"),
        "turn": turn,
        "max_turn": max_turn,
        "race_phase": get_phase_from_turn(turn, max_turn) if turn else 0,
        "race_mode": game.get("race_mode", "discord_classic"),
        "lane_system_enabled": True,
        "winner_id": game.get("winner_id"),
        "phase": phase,
        "status": (
            "ended"
            if game.get("ended")
            else ("running" if game.get("started") else "waiting")
        ),
        "awaiting_turn_confirm": bool(game.get("awaiting_turn_confirm")),
        "turn_confirmations": [
            str(user_id) for user_id in game.get("turn_confirmations", set())
        ],
        "path": [
            {
                "turn": index,
                "type": path_type,
                "label": PATH_TYPE_TEXT.get(path_type, "Straight"),
                "icon": PATH_TYPE_ICON.get(path_type, "->"),
                "active": index == turn,
            }
            for index, path_type in enumerate(game.get("path", []), start=1)
        ],
        "current_path": {
            "type": current_path_type,
            "label": (
                PATH_TYPE_TEXT.get(current_path_type, "Waiting")
                if current_path_type
                else "Waiting"
            ),
            "icon": (
                PATH_TYPE_ICON.get(current_path_type, "-") if current_path_type else "-"
            ),
        },
        "dice_presets": DICE_PRESET,
        "players": players,
        # Slim copies: the full player dicts are already in "players", so only
        # the fields the scoreboard UI reads are repeated here.
        "scoreboard": [
            {key: value for key, value in player.items() if key not in SCOREBOARD_HEAVY_KEYS}
            for player in sorted(
                players,
                key=lambda item: item["score"],
                reverse=True,
            )
        ],
        # "logs" was an exact duplicate of "action_logs"; the UI reads action_logs only.
        "action_logs": game.get("web_action_logs", [])[-80:],
        "turn_score_logs": game.get("turn_score_logs", [])[-80:],
        "result": game.get("result"),
    }


def serialize_room_summary(game: dict, room_id: str) -> dict:
    race_mode = game.get("race_mode", "discord_classic")
    stage = RACE_PRESET.get(game.get("stage_key"), {})
    return {
        "room_id": room_id,
        "room_code": room_id[-6:].upper(),
        "updated_at": int(game.get("updated_at") or time.time()),
        "phase": (
            "ended"
            if game.get("ended")
            else ("running" if game.get("started") else "waiting")
        ),
        "race_name": game.get("stage_name"),
        "stage_key": game.get("stage_key"),
        "race_history_id": game.get("race_history_id"),
        "record_type": game.get("record_type", "practice"),
        "game_rules": {
            "AllowSkill": (game.get("game_rules") or {}).get("AllowSkill", True),
            "DreamMode": (game.get("game_rules") or {}).get("DreamMode", False),
            "NoDebuff": (game.get("game_rules") or {}).get("NoDebuff", False),
            WEATHER_RULE: (game.get("game_rules") or {}).get(WEATHER_RULE, "none"),
        },
        "weather": {
            "condition": game.get("weather", "none"),
            "label": weather_label(game),
            "wet_lanes": list(game.get("wet_lanes") or []),
            "next_wet_lanes": list(game.get("next_wet_lanes") or []),
        },
        "thumbnail": stage.get("thumnail"),
        "turn": game.get("turn", 0),
        "max_turn": game.get("max_turn", 0),
        "player_count": len(game.get("players", {})),
        "human_count": len(
            [
                player
                for player in game.get("players", {}).values()
                if not player.get("is_mob")
            ]
        ),
        "mob_count": len(
            [
                player
                for player in game.get("players", {}).values()
                if player.get("is_mob")
            ]
        ),
        "max_players": 18,
        "gameplay_mode": game.get("web_gameplay_mode", "manual"),
        "race_mode": race_mode,
    }


