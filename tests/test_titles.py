import os
import tempfile
import unittest
from unittest.mock import patch

from utils.storage import database, titles


class TitleStorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(database, "DB_PATH", os.path.join(folder.name, "player.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        database.init_db()

    def test_grant_equip_and_revoke(self):
        with self.assertRaises(PermissionError):
            titles.set_active_title(1, "t01")
        self.assertTrue(titles.grant_title(1, "t01"))
        self.assertFalse(titles.grant_title(1, "t01"))
        titles.set_active_title(1, "t01")
        self.assertEqual(titles.get_active_title_id(1), "t01")
        self.assertTrue(titles.revoke_title(1, "t01"))
        self.assertIsNone(titles.get_active_title_id(1))
        self.assertEqual(titles.owned_title_ids(1), [])

    def test_held_roles_are_imported_only_once(self):
        titles.import_held_titles(2, ["t01", "t02"])
        self.assertEqual(titles.owned_title_ids(2), ["t01", "t02"])
        self.assertEqual(titles.get_active_title_id(2), "t01")
        titles.revoke_title(2, "t01")
        titles.import_held_titles(2, ["t01"])
        self.assertEqual(titles.owned_title_ids(2), ["t02"])


if __name__ == "__main__":
    unittest.main()
