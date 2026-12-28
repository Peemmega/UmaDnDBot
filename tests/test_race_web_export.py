import json
import unittest
from pathlib import Path

from utils.race.race_catalogue import build_race_catalogue

TARGET = Path(__file__).resolve().parents[2] / "UmaBotApp/uma-dashboard-ui/src/data/races.json"


class RaceWebExportTests(unittest.TestCase):
    @unittest.skipUnless(TARGET.exists(), "web app is not checked out")
    def test_web_race_list_is_up_to_date(self):
        expected = json.loads(json.dumps(build_race_catalogue()))
        self.assertEqual(
            json.loads(TARGET.read_text(encoding="utf-8")), expected,
            "Run UmaBotApp/scripts/export_races.py",
        )


if __name__ == "__main__":
    unittest.main()
