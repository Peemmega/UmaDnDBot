import unittest

from utils.race.race_weather import initialize_race_weather
from utils.race.rank_display import get_gold_range_value, is_in_gold_range_against


def start(weather):
    players = {
        "a": {"score": 100, "current_lane": 1},
        "b": {"score": 116, "current_lane": 1},
    }
    initialize_race_weather({"game_rules": {"Weather": weather}, "players": players})
    return players


class SnowPackRangeTests(unittest.TestCase):
    def test_snow_shortens_pack_range_to_15(self):
        players = start("snowy")
        self.assertEqual(get_gold_range_value(players["a"]), 15)
        self.assertFalse(is_in_gold_range_against(players["a"], players["b"]))
        players["b"]["score"] = 115
        self.assertTrue(is_in_gold_range_against(players["a"], players["b"]))

    def test_other_weather_keeps_range_20(self):
        for weather in ("none", "warm", "sunny", "rainy"):
            players = start(weather)
            self.assertEqual(get_gold_range_value(players["a"]), 20)
            self.assertTrue(is_in_gold_range_against(players["a"], players["b"]))

    def test_skill_bonus_stacks_with_snow(self):
        players = start("snowy")
        players["a"]["gold_range_bonus_this_turn"] = 50
        self.assertEqual(get_gold_range_value(players["a"]), 65)


if __name__ == "__main__":
    unittest.main()
