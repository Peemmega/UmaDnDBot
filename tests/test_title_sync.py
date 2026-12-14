import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from utils import title_sync
from utils.storage import database, titles


class FakeMember:
    def __init__(self, user_id, roles):
        self.id = user_id
        self.roles = list(roles)

    async def add_roles(self, *roles, reason=None):
        self.roles += roles

    async def remove_roles(self, *roles, reason=None):
        self.roles = [role for role in self.roles if role not in roles]


class FakeGuild:
    id = 10

    def __init__(self):
        self.roles = []
        self.member = FakeMember(1, [])

    def get_role(self, role_id):
        return next((role for role in self.roles if role.id == role_id), None)

    async def create_role(self, *, name, colour, reason):
        role = SimpleNamespace(id=100 + len(self.roles), name=name)
        self.roles.append(role)
        return role

    async def fetch_member(self, user_id):
        return self.member


class TitleSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(database, "DB_PATH", os.path.join(folder.name, "player.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        database.init_db()

    async def test_creates_roles_once_and_wears_only_the_active_title(self):
        guild = FakeGuild()
        await title_sync.ensure_title_roles(guild)
        await title_sync.ensure_title_roles(guild)
        self.assertEqual(len(guild.roles), 2)

        titles.grant_title(1, "t01")
        titles.grant_title(1, "t02")
        for title_id, expected in (("t01", [guild.roles[0]]), ("t02", [guild.roles[1]]), (None, [])):
            titles.set_active_title(1, title_id)
            self.assertTrue(await title_sync.sync_member_title_role(guild, 1))
            self.assertEqual(guild.member.roles, expected)


if __name__ == "__main__":
    unittest.main()
