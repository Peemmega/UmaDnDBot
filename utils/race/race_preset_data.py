"""Central race preset catalogue and path-derived race metadata."""

import json
import re
from pathlib import Path

from utils.profile_images import get_public_base_url
from utils.race.race_climate import weather_weights
from utils.race.race_preset_constants import G2_RACE_THUMBNAIL, G3_RACE_THUMBNAIL
from utils.race.presets.chukyo import RACES as CHUKYO_RACES, TRACK_PATHS as CHUKYO_PATHS
from utils.race.presets.fukushima import RACES as FUKUSHIMA_RACES, TRACK_PATHS as FUKUSHIMA_PATHS
from utils.race.presets.funabashi import RACES as FUNABASHI_RACES, TRACK_PATHS as FUNABASHI_PATHS
from utils.race.presets.hakodate import RACES as HAKODATE_RACES, TRACK_PATHS as HAKODATE_PATHS
from utils.race.presets.hanshin import RACES as HANSHIN_RACES, TRACK_PATHS as HANSHIN_PATHS
from utils.race.presets.kawasaki import RACES as KAWASAKI_RACES, TRACK_PATHS as KAWASAKI_PATHS
from utils.race.presets.kokura import RACES as KOKURA_RACES, TRACK_PATHS as KOKURA_PATHS
from utils.race.presets.kyoto import RACES as KYOTO_RACES, TRACK_PATHS as KYOTO_PATHS
from utils.race.presets.morioka import RACES as MORIOKA_RACES, TRACK_PATHS as MORIOKA_PATHS
from utils.race.presets.nakayama import RACES as NAKAYAMA_RACES, TRACK_PATHS as NAKAYAMA_PATHS
from utils.race.presets.niigata import RACES as NIIGATA_RACES, TRACK_PATHS as NIIGATA_PATHS
from utils.race.presets.ooi import RACES as OOI_RACES, TRACK_PATHS as OOI_PATHS
from utils.race.presets.other import RACES as OTHER_RACES, TRACK_PATHS as OTHER_PATHS
from utils.race.presets.sapporo import RACES as SAPPORO_RACES, TRACK_PATHS as SAPPORO_PATHS
from utils.race.presets.special import RACES as SPECIAL_RACES, TRACK_PATHS as SPECIAL_PATHS
from utils.race.presets.tokyo import RACES as TOKYO_RACES, TRACK_PATHS as TOKYO_PATHS
from utils.race.presets.tokyo_steeplechase import RACES as TOKYO_STEEPLECHASE_RACES, TRACK_PATHS as TOKYO_STEEPLECHASE_PATHS

_VENUE_PRESETS = {
    "Hanshin": HANSHIN_RACES,
    "Tokyo": TOKYO_RACES,
    "Nakayama": NAKAYAMA_RACES,
    "Chukyo": CHUKYO_RACES,
    "Kyoto": KYOTO_RACES,
    "Ooi": OOI_RACES,
    "Kawasaki": KAWASAKI_RACES,
    "Funabashi": FUNABASHI_RACES,
    "Morioka": MORIOKA_RACES,
    "Hakodate": HAKODATE_RACES,
    "Niigata": NIIGATA_RACES,
    "Sapporo": SAPPORO_RACES,
    "Kokura": KOKURA_RACES,
    "Fukushima": FUKUSHIMA_RACES,
    "Tokyo (Steeplechase)": TOKYO_STEEPLECHASE_RACES,
    "Special": SPECIAL_RACES,
    "Other": OTHER_RACES,
}
_VENUE_PATHS = (
    CHUKYO_PATHS,
    FUKUSHIMA_PATHS,
    FUNABASHI_PATHS,
    HAKODATE_PATHS,
    HANSHIN_PATHS,
    KAWASAKI_PATHS,
    KOKURA_PATHS,
    KYOTO_PATHS,
    MORIOKA_PATHS,
    NAKAYAMA_PATHS,
    NIIGATA_PATHS,
    OOI_PATHS,
    OTHER_PATHS,
    SAPPORO_PATHS,
    SPECIAL_PATHS,
    TOKYO_PATHS,
    TOKYO_STEEPLECHASE_PATHS,
)
# Data imported by scripts/import_gametora_race_data.py. GameTora is the primary
# source for grade, venue, distance and fans, and it supplies the races that the
# handwritten venue files do not have.
_GAMETORA = json.loads(Path(__file__).with_name("gametora_race_data.json").read_text(encoding="utf-8"))
_PATHS_BY_KEY = {key: path for paths in (*_VENUE_PATHS, _GAMETORA["paths"]) for key, path in paths.items()}
# Grade icons stand in for grades that have no shared thumbnail of their own.
_GRADE_ICON = "https://media.gametora.com/umamusume/races/grades/en/{}.png"
_GRADE_THUMBNAILS = {
    "GI": _GRADE_ICON.format("g1"),
    "GII": G2_RACE_THUMBNAIL,
    "GIII": G3_RACE_THUMBNAIL,
    "OP": _GRADE_ICON.format("op"),
    "Pre-OP": _GRADE_ICON.format("preop"),
}
_VENUE_PRESETS = {venue: dict(races) for venue, races in _VENUE_PRESETS.items()}


def _apply_gametora_data() -> None:
    for race_id, data in _GAMETORA["races"].items():
        venue = next((name for name, races in _VENUE_PRESETS.items() if race_id in races), None)
        race = dict(_VENUE_PRESETS[venue].pop(race_id)) if venue else {}
        if not race:
            thumbnail = _GRADE_THUMBNAILS[data["grade"]]
            race = {
                "thumnail": thumbnail,
                "image": thumbnail,
                "story": f"รายการ {data['name']} ที่สนาม {data['venue']}",
            }
        elif not data["new"]:
            # Replace shared grade art and the generated story; keep custom ones.
            for field in ("thumnail", "image"):
                if race.get(field) in (G2_RACE_THUMBNAIL, G3_RACE_THUMBNAIL):
                    race[field] = _GRADE_THUMBNAILS[data["grade"]]
            if str(race.get("story", "")).startswith("รายการ "):
                race["story"] = f"รายการ {data['name']} ที่สนาม {data['venue']}"
            # A medium course on an 8-turn path keeps a web finish line runners can reach.
            if len(race.get("path") or []) == 8 and data["distance_m"] > 1800:
                race["finish_distance"] = 1800
        race["name"] = data["name"]
        race["grade"] = data["grade"]
        race["track"] = data["surface"]
        race["course"] = {
            **(race.get("course") or {}),
            "venue": data["venue"],
            "surface": data["surface"],
            "distance_m": data["distance_m"],
            "direction": data["direction"],
        }
        if "path_key" in data:
            race["path"] = _PATHS_BY_KEY[data["path_key"]]
        # The fan table always lists 18 places; keep only those the course can field.
        if "max_gates" in data:
            race["max_gates"] = data["max_gates"]
        rewards = {
            int(order): value
            for order, value in data["fans_rewards"].items()
            if int(order) <= data.get("max_gates", 18)
        }
        race["fans"] = {"required": data["fans_required"], "reward_first": rewards[1], "rewards": rewards}
        _VENUE_PRESETS.setdefault(data["venue"], {})[race_id] = race


_apply_gametora_data()
RACETRACKS = {
    path_key: path
    for venue_paths in (*_VENUE_PATHS, _GAMETORA["paths"])
    for path_key, path in venue_paths.items()
}

RACE_VENUE_BY_ID = {
    venue: set(races)
    for venue, races in _VENUE_PRESETS.items()
}
RACE_PRESET = {
    race_id: race
    for races in _VENUE_PRESETS.values()
    for race_id, race in races.items()
}

# Consistent grade artwork for races without individual artwork.
for _race in RACE_PRESET.values():
    _match = re.search(r"\((GI{1,3}|OP|Pre-OP)\)", str(_race.get("name", "")))
    _race.setdefault("grade", _match.group(1) if _match else None)
    _name = str(_race.get("name", ""))
    if "(GII)" in _name:
        _race["thumnail"] = G2_RACE_THUMBNAIL
    elif "(GIII)" in _name:
        _race["thumnail"] = G3_RACE_THUMBNAIL


# Race season and time of day decide which weather a course can roll. Races GameTora
# does not have take their month from the calendar (Kokura: the real January meeting)
# and are assumed to run in daytime. Debut and practice stages have no season.
_OTHER_RACE_MONTHS = {
    "FuchuHimbaStakes": (6, "summer"),
    "ShirasagiStakes": (6, "summer"),
    "KokuraHimbaStakes": (1, "winter"),
}
for _race_id, _race in RACE_PRESET.items():
    _data = _GAMETORA["races"].get(_race_id)
    if _data and "month" in _data:
        _month, _season, _time = _data["month"], _data["season"], _data["time_of_day"]
    elif _race_id in _OTHER_RACE_MONTHS:
        (_month, _season), _time = _OTHER_RACE_MONTHS[_race_id], "day"
    else:
        continue
    _race["month"] = _month
    _race["season"] = _season
    _race["time_of_day"] = _time
    _race["weather_weights"] = weather_weights(_season, _time)
    _race["possible_weather"] = list(_race["weather_weights"])


# Races with their own artwork in assets/race_thumnail (128x64 webp). Discord embeds
# need a public URL; the room preview image finds the local file by race id.
_LOCAL_ART_RACES = ("JBCClassic", "JBCLadiesClassic", "JBCSprint")
for _race_id in _LOCAL_ART_RACES:
    _art = f"{get_public_base_url()}/app/assets/race_thumnail/{_race_id}.webp"
    RACE_PRESET[_race_id].update(thumnail=_art, image=_art)


def get_race_venue(race_id: str) -> str:
    """Return the course grouping for a race preset."""
    for venue, race_ids in RACE_VENUE_BY_ID.items():
        if race_id in race_ids:
            return venue
    return "Other"


def get_race_turns(race: dict | None) -> int:
    """The number of turns is the number of segments in its path."""
    return len((race or {}).get("path") or [])


def get_race_distance_m(race: dict | None) -> int:
    """Get the course distance, falling back to the selected path layout/course key."""
    race = race or {}
    course = race.get("course") or {}
    if course.get("distance_m") is not None:
        return max(1, int(course["distance_m"]))
    race_path = race.get("path")
    if race_path is not None:
        for path_key, path in RACETRACKS.items():
            if path is race_path:
                suffix = path_key.rsplit("_", 1)[-1]
                if suffix.isdigit():
                    return int(suffix)
    # Fallback for custom entries that only provide a category.
    distance_type = str(race.get("distance_type") or "medium").lower()
    return {"sprint": 1400, "mile": 1600, "medium": 2000, "long": 3000}.get(distance_type, 2000)


def get_race_distance_type(race: dict | None) -> str:
    """Categorize distance from the course attached to the race path."""
    meters = get_race_distance_m(race)
    if meters <= 1400:
        return "sprint"
    if meters <= 1800:
        return "mile"
    if meters <= 2400:
        return "medium"
    return "long"
