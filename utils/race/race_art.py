"""Which artwork a race uses. Mirrors getRaceImage() in the dashboard's raceSchedule.js."""

import re
from pathlib import Path

RACE_ART_DIR = Path(__file__).resolve().parents[2] / "assets" / "race_thumnail"
FALLBACK_ART = "Debut"
_GRADE_ART = (("GII", "G2_race"), ("GIII", "G3_race"), ("OP", "OP_race"), ("Pre-OP", "PreOP_race"))
_ART_NAMES = frozenset(path.stem for path in RACE_ART_DIR.glob("*.webp"))


def _art_key(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", value)


def get_race_art_name(race_id: str, name: str) -> str:
    """Shared grade art wins over per-race art; races with neither use Debut."""
    race_id, name = str(race_id or ""), str(name or "")
    for grade, art in _GRADE_ART:
        if f"({grade})".lower() in name.lower():
            return art

    for key in (race_id, _art_key(race_id), _art_key(re.sub(r"\d+m?$", "", name, flags=re.I))):
        if key in _ART_NAMES:
            return key
    return FALLBACK_ART
