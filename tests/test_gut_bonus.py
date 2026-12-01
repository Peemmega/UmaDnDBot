import unittest
from unittest.mock import patch

from utils.race.race_dice import roll_by_rule, roll_race_dice
from utils.race.turn_engine import TurnEngine


class GutBonusTests(unittest.TestCase):
    def setUp(self):
        self.player = {"style": "Pace", "score": 0, "current_lane": 1, "current_max_speed": 40}
        self.stats = {"speed": 1, "stamina": 1, "power": 1, "gut": 5}
        self.game = {"turn": 5, "max_turn": 8, "players": {"runner": self.player}}

    def roll(self, nearby, color="Gold", phase=3):
        with patch("utils.race.race_dice.random.randint", return_value=10):
            return roll_by_rule({"d": 1}, self.stats, self.player, {
                "phase": phase, "nearby_count": nearby, "distance_color": color,
            })

    def advance(self):
        TurnEngine.advance(
            self.game, lane_system_enabled=False,
            record_lane_change=lambda *_: None,
            record_turn_snapshot=lambda *_: None,
            after_advance=lambda: None,
        )

    def test_base_bonus_is_one_per_gut_and_pack_no_longer_adds(self):
        first = self.roll(2)
        self.assertEqual(first["gut_bonus"], 5)
        self.assertEqual(first["total"], 19)
        self.assertEqual(self.roll(0, "White")["gut_bonus"], 5)

    def test_repeated_rolls_do_not_halve_or_mutate_carry(self):
        self.player["gut_bonus_carried"] = 15
        self.player["gut_bonus_current"] = 15
        for _ in range(3):
            self.assertEqual(self.roll(0, "White")["gut_bonus"], 15)
            self.assertEqual(self.player["gut_bonus_carried"], 15)
            self.assertEqual(self.player["gut_bonus_current"], 15)

    def test_phase_one_and_two_do_not_award_gut(self):
        self.player["gut_bonus_carried"] = 30
        self.assertEqual(self.roll(2, phase=2)["gut_bonus"], 0)

    def test_roll_race_dice_exposes_bonus_components(self):
        other = {"score": 5, "current_lane": 1}
        result = roll_race_dice(
            game_player=self.player, player_stats=self.stats, player_id="runner",
            score_map={"runner": 0, "other": 5}, turn=5, max_turn=8,
            player_map={"runner": self.player, "other": other},
        )
        self.assertEqual(result["gut_base_bonus"], 5)
        self.assertEqual(result["gut_pack_bonus"], 0)
        self.assertEqual(result["gut_bonus"], 5)

    def test_wit_reroll_attempts_do_not_consume_carry(self):
        self.player["gut_bonus_carried"] = 15
        self.player["gut_bonus_current"] = 15
        result = roll_race_dice(
            game_player=self.player, player_stats=self.stats, player_id="runner",
            score_map={"runner": 0}, turn=6, max_turn=8,
            minimum_total=100000, player_map={"runner": self.player},
        )
        self.assertEqual(result["gut_bonus"], 15)
        self.assertEqual(self.player["gut_bonus_carried"], 15)
        self.assertEqual(self.player["gut_bonus_current"], 15)

    def test_speed_raises_starting_speed_not_dice_minimum(self):
        from utils.dice.dice_presets import MAX_SPEED_PHASE, get_start_speed

        self.assertEqual(get_start_speed("Pace", 0), MAX_SPEED_PHASE["Pace"]["start"])
        self.assertEqual(get_start_speed("Pace", 5), MAX_SPEED_PHASE["Pace"]["start"] + 2.5)
        seen = []

        def fake_randint(low, high):
            seen.append(low)
            return high

        player = {"style": "Pace", "score": 0, "current_max_speed": 20}
        with patch("utils.race.race_dice.random.randint", side_effect=fake_randint):
            roll_by_rule({"d": 1}, {"speed": 3, "gut": 1}, player, {"phase": 1})
            roll_by_rule({"d": 1}, {"speed": 1, "gut": 1}, player, {"phase": 1})
        self.assertEqual(seen[0], seen[1])

    def test_pack_reduces_lane_stamina_by_two_percent_per_gut(self):
        from utils.race.stamina_rules import calculate_roll_stamina_cost

        player = {"current_lane": 2}
        base = calculate_roll_stamina_cost(
            player, {}, uses_lane_system=True, is_sunny=False, has_drafting_bonus=False, turn=5
        ).lane_cost
        reduced = calculate_roll_stamina_cost(
            player, {}, uses_lane_system=True, is_sunny=False, has_drafting_bonus=False,
            turn=5, gut_lane_reduction_percent=10,
        ).lane_cost
        self.assertEqual(reduced, round(base * 0.9))

    def _blocked_bonus(self, blockers, turn, carried=0):
        from utils.game import manager

        players = {"runner": {"score": 0, "current_lane": 2, "style": "Pace",
                              "race_profile": {"gut": 5, "power": 0, "stamina": 1},
                              "max_stamina": 900, "stamina_left": 900,
                              "turn_stamina_before_roll": 900}}
        for index in range(blockers):
            players[f"b{index}"] = {"score": 10 + index, "current_lane": 2}
        game = {"turn": turn, "max_turn": 8, "path": [1] * 8, "players": players}
        dice_gut = max(5, carried) if turn >= 5 else 0
        result = {"total": 100 + dice_gut, "bonus_display": "-", "gut_base_bonus": 5 if turn >= 5 else 0,
                  "gut_carried_bonus": carried, "gut_bonus": dice_gut}
        manager.apply_lane_tactics_to_result(
            game=game, user_id="runner", game_player=players["runner"], result=result,
            path_effect={}, score_map={k: v["score"] for k, v in players.items()},
            consume_stamina=False,
        )
        return result["gut_bonus"], result["blocked_count"], result["total"]

    def test_blocked_runners_award_three_per_gut_up_to_two(self):
        # Gut bonus = base 5 + 15 per blocked runner (max 2); total starts at 100 + dice gut 5.
        self.assertEqual(self._blocked_bonus(1, 5)[:2], (20, 1))
        self.assertEqual(self._blocked_bonus(2, 5)[:2], (35, 2))
        self.assertEqual(self._blocked_bonus(3, 5)[:2], (35, 3))
        self.assertEqual(self._blocked_bonus(2, 1)[:2], (0, 2))

    def test_blocked_bonus_adds_only_the_difference_to_dice_gut(self):
        _, _, none = self._blocked_bonus(0, 5)
        _, _, two = self._blocked_bonus(2, 5)
        self.assertGreater(two, none)

    def test_carried_bonus_wins_when_larger_than_new_blocked_bonus(self):
        self.assertEqual(self._blocked_bonus(1, 5, carried=40)[0], 40)
        self.assertEqual(self._blocked_bonus(2, 5, carried=10)[0], 35)

    def test_blocked_bonus_merges_into_single_gut_label(self):
        from utils.game import manager
        from utils.race.race_dice import get_stat_icon

        icon = get_stat_icon("GUT")
        players = {"runner": {"score": 0, "current_lane": 2, "style": "Pace",
                              "race_profile": {"gut": 5, "power": 0, "stamina": 1},
                              "max_stamina": 900, "stamina_left": 900,
                              "turn_stamina_before_roll": 900},
                   "b0": {"score": 10, "current_lane": 2}}
        game = {"turn": 5, "max_turn": 8, "path": [1] * 8, "players": players}
        label = f"+5{icon}"
        result = {"total": 105, "bonus_display": label, "dice_preview_bonus_display": label,
                  "gut_base_bonus": 5, "gut_carried_bonus": 0, "gut_bonus": 5}
        manager.apply_lane_tactics_to_result(
            game=game, user_id="runner", game_player=players["runner"], result=result,
            path_effect={}, score_map={k: v["score"] for k, v in players.items()},
            consume_stamina=False,
        )
        self.assertEqual(result["bonus_display"].count(icon), 1)
        self.assertIn(f"+20{icon}", result["bonus_display"])
        self.assertIn(f"+20{icon}", result["dice_preview_bonus_display"])

    def test_blocked_bonus_carries_half_and_never_below_base(self):
        self.player["gut_bonus_current"] = 35
        self.advance()
        self.assertEqual(self.player["gut_bonus_carried"], 17)
        self.assertEqual(self.roll(0, "White")["gut_bonus"], 17)
        self.player["gut_bonus_current"] = 6
        self.advance()
        self.assertEqual(self.roll(0, "White")["gut_bonus"], 5)


if __name__ == "__main__":
    unittest.main()
