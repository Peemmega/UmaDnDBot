import unittest
from unittest.mock import patch

from utils.game import manager
from utils.race.turn_engine import TurnEngine


class RaceVelocityBonusTests(unittest.TestCase):
    def test_stacked_bonus_decays_once_per_new_turn_to_zero(self):
        player = {"score": 0, "race_velocity_bonus": 3}
        game = {"turn": 1, "max_turn": 8, "players": {"runner": player}}

        def advance():
            TurnEngine.advance(game, lane_system_enabled=False,
                               record_lane_change=lambda *_: None,
                               record_turn_snapshot=lambda *_: None,
                               after_advance=lambda: None)

        advance()
        self.assertEqual(player["race_velocity_bonus"], 2)
        player["race_velocity_bonus"] += 3
        self.assertEqual(player["race_velocity_bonus"], 5)
        for expected in (4, 3, 2, 1, 0, 0):
            advance()
            self.assertEqual(player["race_velocity_bonus"], expected)

    def test_adept_skills_choose_effect_for_phase_and_ai(self):
        for skill_id, path_type, amount, flat in (("vel_023", 2, 3, 20), ("vel_024", 1, 3, 20),
                                                  ("vel_001", 2, 5, 20), ("vel_007", 1, 5, 20)):
            for turn in (1, 4, 7, 10):
                with self.subTest(skill=skill_id, turn=turn):
                    player = {"style": "Pace", "score": 0, "wit_mana": 200,
                              "skills": {1: skill_id}, "skill_cooldowns": {}}
                    game = {"turn": turn, "max_turn": 12, "path": [path_type] * 12,
                            "players": {"runner": player}}
                    with patch.object(manager, "get_game", return_value=game):
                        usable = manager.get_mob_usable_skills(1, game, "runner")
                        self.assertEqual(len(usable), 1)
                        effect_types = {effect["type"] for effect in usable[0][1]["effects"]}
                        self.assertEqual("cap_floor" in effect_types, turn == 10)
                        self.assertEqual("add_race_velocity_bonus" in effect_types, turn != 10)
                        self.assertTrue(manager.execute_skill_core(1, "runner", skill_id)[0])
                    self.assertEqual(player.get("race_velocity_bonus", 0), amount if turn != 10 else 0)
                    self.assertEqual(player.get("next_roll_cap_bonus", 0), amount if turn == 10 else 0)
                    self.assertEqual(player.get("next_roll_floor_bonus", 0), amount if turn == 10 else 0)
                    self.assertEqual(player.get("next_roll_flat_bonus", 0), flat)

    def test_skill_stacks_and_bonus_applies_to_rolls_and_rerolls(self):
        player = {
            "style": "Pace", "score": 0, "wit_mana": 200,
            "skills": {1: "vel_033"}, "skill_cooldowns": {},
            "race_profile": {"stamina": 1, "gut": 0},
            "stamina_stat": 1, "max_stamina": 900, "stamina_left": 900,
            "turn_stamina_before_roll": 900, "current_lane": 2,
        }
        game = {"turn": 4, "max_turn": 12, "path": [1] * 12, "players": {"runner": player}}
        with patch.object(manager, "get_game", return_value=game):
            self.assertTrue(manager.execute_skill_core(1, "runner", "vel_033")[0])
            self.assertEqual(player["race_velocity_bonus"], 4)
            self.assertTrue(manager.execute_skill_core(1, "runner", "vel_033", ignore_cooldown=True)[0])
        self.assertEqual(player["race_velocity_bonus"], 8)

        totals = []
        for consume in (True, False, False):
            result = {"total": 100, "bonus_display": "-", "dice_preview_bonus_display": "-"}
            manager.apply_lane_tactics_to_result(
                game=game, user_id="runner", game_player=player, result=result,
                path_effect={}, score_map={"runner": 0}, consume_stamina=consume,
            )
            totals.append(result["total"])
            self.assertIn("+8RACE", result["bonus_display"])
        self.assertEqual(totals[0], totals[1])
        self.assertEqual(totals[1], totals[2])
        player["race_velocity_bonus"] = 0
        result = {"total": 100, "bonus_display": "-"}
        manager.apply_lane_tactics_to_result(
            game=game, user_id="runner", game_player=player, result=result,
            path_effect={}, score_map={"runner": 0}, consume_stamina=False,
        )
        self.assertEqual(totals[0] - result["total"], 8)


if __name__ == "__main__":
    unittest.main()
