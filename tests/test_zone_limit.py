import unittest
from unittest.mock import patch

from utils.zone import zone_manager
from utils.zone.zone_preset import ZONE_MAX_PER_FIELD


class ZoneLimitTests(unittest.TestCase):
    def upgrade(self, current):
        zone = {"build": {"flat": current}, "points": 9, "name": "z", "image_url": ""}
        with patch.object(zone_manager, "get_player_zone", return_value=zone), patch.object(
            zone_manager, "set_player_zone_build"
        ) as saved:
            ok, _ = zone_manager.upgrade_zone_stat(1, "flat", 1)
        return ok, saved.called

    def test_item_can_be_picked_up_to_three_times(self):
        self.assertEqual(ZONE_MAX_PER_FIELD, 3)
        self.assertEqual(self.upgrade(2), (True, True))

    def test_fourth_pick_of_same_item_is_rejected(self):
        self.assertEqual(self.upgrade(3), (False, False))


if __name__ == "__main__":
    unittest.main()
