"""Random race weather by season and time of day.

The bot's own rule, not GameTora data. Each value is a percentage used by the random
weather roll. Spring (including cherry blossom season), summer and autumn roll warm,
rainy or sunny; winter rolls warm, rainy or snowy. Sunny is the hot, stamina-draining
sun, so evening and night races outside winter roll only warm or rainy.
"""

from __future__ import annotations


def weather_weights(season: str, time_of_day: str) -> dict[str, int]:
    if season == "winter":
        return {"warm": 60, "rainy": 30, "snowy": 10}
    if time_of_day != "day":
        return {"warm": 70, "rainy": 30}
    return {"warm": 60, "rainy": 30, "sunny": 10}
