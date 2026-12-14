import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from utils.race import race_history
from utils.race.race_log_embed import build_race_log_text
from utils.storage import database


class RaceWeatherRecordTests(unittest.TestCase):
    def test_completed_race_saves_weather(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(database, "DB_PATH", os.path.join(folder, "test.db")):
                database.init_db()
                game = {"weather": "rainy", "stage_key": "s1", "players": {"u1": {"display_name": "Uma"}}}
                with patch.object(race_history, "get_trainee_trainer", return_value=None):
                    race_id = race_history.save_completed_race(game, list(game["players"].items()))
                self.assertEqual(race_history.get_race_by_id(race_id)["race"]["weather"], "rainy")

    def test_existing_database_gains_weather_column(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.db")
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("""CREATE TABLE race_history (race_id TEXT PRIMARY KEY, stage_key TEXT NOT NULL,
                    stage_name TEXT NOT NULL, track TEXT, distance TEXT, total_turns INTEGER NOT NULL DEFAULT 0,
                    race_mode TEXT NOT NULL DEFAULT 'discord_classic', record_type TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'race_engine', room_id TEXT, started_at TEXT,
                    finished_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, schema_version INTEGER NOT NULL DEFAULT 1)""")
                conn.execute("INSERT INTO race_history (race_id, stage_key, stage_name, record_type) VALUES ('old', 's1', 'S', 'practice')")
            with patch.object(database, "DB_PATH", path):
                database.init_db()
                database.init_db()
                self.assertIsNone(race_history.get_race_by_id("old")["race"]["weather"])
                game = {"weather": "rainy", "players": {"u1": {"display_name": "Uma"}}}
                with patch.object(race_history, "get_trainee_trainer", return_value=None):
                    race_id = race_history.save_completed_race(game, list(game["players"].items()))
                self.assertEqual(race_history.get_race_by_id(race_id)["race"]["weather"], "rainy")

    def test_log_text_shows_weather(self):
        self.assertIn("สภาพอากาศ: แดดจัด\n", build_race_log_text({"weather": "sunny"}, [], markdown=False))


if __name__ == "__main__":
    unittest.main()
