import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from utils.race import race_history


class RaceHistoryTrainerTests(unittest.TestCase):
    def test_new_snapshot_uses_trainer_username(self):
        with patch.object(race_history, "get_trainee_trainer", return_value={"user_id": "t1", "username": "Trainer One"}):
            identity = race_history._participant_identity("u1", {"display_name": "Uma"})
        self.assertEqual(identity["trainer_id"], "t1")
        self.assertEqual(identity["trainer_name"], "Trainer One")

    def test_history_resolves_missing_name_from_recorded_trainer_id(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        conn.executescript("""
            CREATE TABLE race_history (race_id TEXT, source TEXT, finished_at TEXT, record_type TEXT, total_turns INTEGER);
            CREATE TABLE race_participants (race_id TEXT, participant_id TEXT, uma_id TEXT, uma_name TEXT,
                trainer_id TEXT, trainer_name TEXT, participant_type TEXT, running_style TEXT,
                final_rank INTEGER, final_score INTEGER, snapshot_json TEXT);
            CREATE TABLE profile_presets (user_id TEXT, profile_type TEXT, name TEXT);
            CREATE TABLE players (user_id INTEGER PRIMARY KEY, username TEXT);
            CREATE TABLE race_participant_turns (race_id TEXT, turn_number INTEGER, position INTEGER, participant_id TEXT);
            CREATE TABLE race_participant_actions (race_id TEXT, turn_number INTEGER, action_id INTEGER);
            INSERT INTO race_history VALUES ('r1', 'race', '2026-01-01', 'practice', 0);
            INSERT INTO profile_presets VALUES ('t1', 'trainer', 'Current Trainer Name');
            INSERT INTO race_participants VALUES ('r1', 'u1', 'u1', 'Uma', 't1', NULL, 'uma', 'Pace', 1, 100, '{}');
            INSERT INTO race_participants VALUES ('r1', 'u2', 'u2', 'Uma 2', 't1', 'Snapshot Name', 'uma', 'Front', 2, 90, '{}');
            INSERT INTO race_participants VALUES ('r1', 'u3', 'u3', 'Uma 3', NULL, NULL, 'uma', 'End', 3, 80, '{}');
        """)

        @contextmanager
        def connection():
            yield conn

        with patch.object(race_history, "database_connection", connection):
            detail = race_history.get_race_by_id("r1")
            history = race_history.get_participant_history(column="uma_id", value="u1", is_admin=True)
            races = race_history.list_race_history(is_admin=True)
        self.assertEqual([p["trainer_name"] for p in detail["participants"]], ["Current Trainer Name", "Current Trainer Name", None])
        self.assertEqual(history[0]["trainer_name"], "Current Trainer Name")
        self.assertEqual(races[0]["winner_trainer_name"], "Current Trainer Name")

        conn.executescript("INSERT INTO players VALUES (1, 'account_uma'); INSERT INTO players VALUES (9, 'account_trainer');")
        conn.execute("UPDATE race_participants SET uma_id = '1', trainer_id = '9' WHERE participant_id = 'u1'")
        with patch.object(race_history, "database_connection", connection):
            winner = race_history.get_race_by_id("r1")["participants"][0]
            listed = race_history.list_race_history(is_admin=True)[0]
        self.assertEqual((winner["uma_name"], winner["trainer_name"]), ("account_uma", "account_trainer"))
        self.assertEqual((listed["winner_name"], listed["winner_trainer_name"]), ("account_uma", "account_trainer"))


class RaceHistoryVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE race_history (race_id TEXT, stage_key TEXT, source TEXT, finished_at TEXT,
                record_type TEXT, total_turns INTEGER);
            CREATE TABLE race_participants (race_id TEXT, participant_id TEXT, uma_id TEXT, uma_name TEXT,
                trainer_id TEXT, trainer_name TEXT, participant_type TEXT, running_style TEXT,
                final_rank INTEGER, final_score INTEGER, snapshot_json TEXT);
            CREATE TABLE profile_presets (user_id TEXT, profile_type TEXT, name TEXT);
            CREATE TABLE players (user_id INTEGER PRIMARY KEY, username TEXT);
            INSERT INTO race_history VALUES ('off', 's1', 'race', '2026-01-02', 'official', 0);
            INSERT INTO race_history VALUES ('prac', 's1', 'race', '2026-01-01', 'practice', 0);
            INSERT INTO race_participants VALUES ('off', '10', '10', 'Uma A', '90', NULL, 'uma', 'Pace', 1, 100, '{}');
            INSERT INTO race_participants VALUES ('prac', '10', '10', 'Uma A', '90', NULL, 'uma', 'Pace', 1, 100, '{}');
            INSERT INTO race_participants VALUES ('prac', 'mob_1', NULL, 'Mob', NULL, NULL, 'mob', 'End', 2, 50, '{}');
        """)

        @contextmanager
        def connection():
            yield self.conn

        patcher = patch.object(race_history, "database_connection", connection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ids(self, **kwargs):
        return [row["race_id"] for row in race_history.list_race_history(**kwargs)]

    def test_anonymous_sees_only_official(self):
        self.assertEqual(self.ids(), ["off"])
        self.assertEqual(race_history.count_race_history(), 1)
        self.assertEqual(self.ids(viewer_id="55"), ["off"])
        history = race_history.get_participant_history(column="uma_id", value="10", viewer_id="55")
        self.assertEqual([row["race_id"] for row in history], ["off"])

    def test_entrant_trainer_and_admin_see_practice(self):
        self.assertEqual(self.ids(viewer_id="10"), ["off", "prac"])
        self.assertEqual(self.ids(viewer_id="90"), ["off", "prac"])
        self.assertEqual(self.ids(is_admin=True), ["off", "prac"])
        self.assertEqual(race_history.count_race_history(viewer_id="90"), 2)

    def test_can_view_race_detail(self):
        participants = [{"participant_id": "10", "uma_id": "10", "trainer_id": "90"}]
        practice = {"record_type": "practice"}
        self.assertTrue(race_history.can_view_race({"record_type": "official"}, participants, None, False))
        self.assertFalse(race_history.can_view_race(practice, participants, None, False))
        self.assertFalse(race_history.can_view_race(practice, participants, "55", False))
        self.assertTrue(race_history.can_view_race(practice, participants, "10", False))
        self.assertTrue(race_history.can_view_race(practice, participants, "90", False))
        self.assertTrue(race_history.can_view_race(practice, participants, "55", True))


if __name__ == "__main__":
    unittest.main()
