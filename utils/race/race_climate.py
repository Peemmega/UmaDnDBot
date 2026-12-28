"""Likely race weather in Japan by month, time of day and region.

This is the bot's own approximation of the climate, not GameTora data. Each value is
a relative weight used by the random weather roll. Sunny is the hot, stamina-draining
sun, so it only appears on daytime races from June to September.
"""

from __future__ import annotations

HOKKAIDO_VENUES = {"Sapporo", "Hakodate"}


def weather_weights(month: int, time_of_day: str, venue: str) -> dict[str, int]:
    hokkaido = venue in HOKKAIDO_VENUES
    daytime = time_of_day == "day"

    if month == 6 and not hokkaido:  # Japan's rainy season; Hokkaido has none.
        weights = {"rainy": 6, "warm": 4}
        if daytime:
            weights["sunny"] = 1
        return weights
    if month in (7, 8) and daytime:
        if hokkaido:
            return {"warm": 6, "sunny": 2, "rainy": 2}
        return {"sunny": 6, "warm": 2, "rainy": 2}
    if month == 9:
        weights = {"warm": 5, "rainy": 3}
        if daytime:
            weights["sunny"] = 2
        return weights
    if month in (12, 1, 2):
        return {"warm": 6, "rainy": 2, "snowy": 2}
    return {"warm": 7, "rainy": 3}
