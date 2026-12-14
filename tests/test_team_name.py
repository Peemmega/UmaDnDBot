import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import api_server
from utils.storage import database


class TeamNameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = patch.object(database, "DB_PATH", str(Path(self.temp.name) / "test.db"))
        self.db.start()
        self.addCleanup(self.db.stop)
        database.init_db()
        database.create_player(101, "Trainer")
        database.create_player(102, "Trainee")
        with database.database_connection() as conn:
            conn.executemany("INSERT INTO account_roles (user_id, role) VALUES (?, ?)", [("101", "trainer"), ("102", "trainee")])
            conn.execute("INSERT INTO trainer_teams (trainer_user_id, trainee_user_id) VALUES ('101', '102')")

    def rename(self, user_id, name):
        return api_server.api_set_team_name(user_id, api_server.TeamNamePayload(name=name))

    def test_trainer_can_set_and_clear_the_team_name(self):
        self.assertEqual(api_server.api_get_trainer_team("101")["team_name"], "")
        self.assertEqual(self.rename("101", "  Starlight   Stable ")["team_name"], "Starlight Stable")
        self.assertEqual(api_server.api_get_trainer_team("101")["team_name"], "Starlight Stable")
        self.assertEqual(self.rename("101", "")["team_name"], "")

    def test_only_trainers_and_short_names_are_accepted(self):
        for user_id, name in (("102", "Mine"), ("101", "x" * 41)):
            with self.assertRaises(HTTPException):
                self.rename(user_id, name)

    def test_trainee_finds_a_trainer_without_a_saved_preset(self):
        trainer = api_server.api_get_trainee_trainer("102")["trainer"]
        self.assertEqual((trainer["user_id"], trainer["username"], trainer["image_url"]), ("101", "Trainer", ""))

    def test_invitation_details_are_only_given_to_the_invited_trainee(self):
        database.create_player(103, "Free")
        with database.database_connection() as conn:
            conn.execute("INSERT INTO account_roles (user_id, role) VALUES ('103', 'trainee')")
        self.rename("101", "Clan")
        invitation_id = database.create_team_invitation("101", "103")
        data = api_server.api_get_team_invitation(invitation_id, "103")
        self.assertEqual((data["status"], data["team_name"], data["member_count"], data["trainer"]["name"]), ("pending", "Clan", 1, "Trainer"))
        with self.assertRaises(HTTPException):
            api_server.api_get_team_invitation(invitation_id, "102")

    def test_team_list_has_teams_with_members_or_a_name(self):
        database.create_player(104, "Idle Trainer")
        with database.database_connection() as conn:
            conn.execute("INSERT INTO account_roles (user_id, role) VALUES ('104', 'trainer')")
        teams = api_server.api_list_teams()["teams"]
        self.assertEqual([(t["trainer_user_id"], len(t["members"])) for t in teams], [("101", 1)])
        self.rename("104", "Empty Stable")
        self.assertEqual({t["trainer_user_id"] for t in api_server.api_list_teams()["teams"]}, {"101", "104"})

    def test_player_summaries_include_fans(self):
        with database.database_connection() as conn:
            conn.execute("UPDATE player_skill_zone SET fans = 4200 WHERE user_id = 102")
        players = {p["id"]: p for p in database.list_player_summaries()}
        self.assertEqual(players["102"]["fans"], 4200)


if __name__ == "__main__":
    unittest.main()
