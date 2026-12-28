"""The race list shown to clients.

Served by GET /races and exported to the web app by UmaBotApp/scripts/export_races.py,
so both sides are built from the same code.
"""

from utils.race.race_preset_data import (
    RACE_PRESET,
    get_race_distance_m,
    get_race_distance_type,
    get_race_turns,
    get_race_venue,
)
from utils.race.race_tracks import get_web_race_finish_distance


def build_race_catalogue(distance: str = "all") -> list[dict]:
    result = []

    for race_id, race in RACE_PRESET.items():
        race_distance = get_race_distance_type(race)

        if distance != "all" and race_distance.lower() != distance.lower():
            continue

        result.append({
            "id": race_id,
            "name": race.get("name"),
            "grade": race.get("grade"),
            "image": race.get("image"),
            "thumbnail": race.get("thumnail"),
            "track": race.get("track"),
            "venue": get_race_venue(race_id),
            "distance": race_distance,
            "turn": get_race_turns(race),
            "path": race.get("path", []),
            "finish_distance": get_web_race_finish_distance(race),
            "description": race.get("story"),
            "requirements": (
                {"fans_required": (race.get("fans") or {}).get("required")}
                if (race.get("fans") or {}).get("required") is not None
                else {}
            ),
            "fans_required": (race.get("fans") or {}).get("required"),
            "fans_reward_first": (race.get("fans") or {}).get("reward_first"),
            "fans_rewards": (race.get("fans") or {}).get("rewards", {}),
            "distance_m": get_race_distance_m(race),
            "max_gates": race.get("max_gates"),
            "month": race.get("month"),
            "season": race.get("season"),
            "time_of_day": race.get("time_of_day"),
            "possible_weather": race.get("possible_weather", []),
            "weather_weights": race.get("weather_weights", {}),
            "course": race.get("course", {}),
        })

    return result
