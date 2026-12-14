"""Title ownership. The database is the source of truth; Discord roles mirror it."""

from utils.storage.database import database_connection
from utils.title_presets import TITLES


def owned_title_ids(user_id) -> list[str]:
    with database_connection() as conn:
        rows = conn.execute(
            "SELECT title_id FROM player_titles WHERE user_id = ?", (str(user_id),)
        ).fetchall()
    owned = {row["title_id"] for row in rows}
    return [title_id for title_id in TITLES if title_id in owned]


def get_active_title_id(user_id) -> str | None:
    with database_connection() as conn:
        row = conn.execute(
            "SELECT title_id FROM player_active_title WHERE user_id = ?", (str(user_id),)
        ).fetchone()
    return row["title_id"] if row and row["title_id"] in TITLES else None


def grant_title(user_id, title_id: str) -> bool:
    """Give a title. Returns False when the player already owns it."""
    if title_id not in TITLES:
        raise ValueError("Unknown title")
    with database_connection() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO player_titles (user_id, title_id) VALUES (?, ?)",
            (str(user_id), title_id),
        )
        return cursor.rowcount > 0


def revoke_title(user_id, title_id: str) -> bool:
    """Take a title away, unequipping it. Returns False when it was not owned."""
    with database_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM player_titles WHERE user_id = ? AND title_id = ?",
            (str(user_id), title_id),
        )
        conn.execute(
            "DELETE FROM player_active_title WHERE user_id = ? AND title_id = ?",
            (str(user_id), title_id),
        )
        return cursor.rowcount > 0


def set_active_title(user_id, title_id: str | None) -> None:
    """Equip an owned title, or pass None to wear no title."""
    with database_connection() as conn:
        if title_id is None:
            conn.execute("DELETE FROM player_active_title WHERE user_id = ?", (str(user_id),))
            return
        owned = conn.execute(
            "SELECT 1 FROM player_titles WHERE user_id = ? AND title_id = ?",
            (str(user_id), title_id),
        ).fetchone()
        if not owned or title_id not in TITLES:
            raise PermissionError("Title not owned")
        conn.execute(
            "INSERT OR REPLACE INTO player_active_title (user_id, title_id) VALUES (?, ?)",
            (str(user_id), title_id),
        )


def is_title_imported(user_id) -> bool:
    with database_connection() as conn:
        return conn.execute(
            "SELECT 1 FROM player_title_imports WHERE user_id = ?", (str(user_id),)
        ).fetchone() is not None


def import_held_titles(user_id, title_ids: list[str]) -> None:
    """One-time adoption of title roles a member already wears."""
    with database_connection() as conn:
        first = conn.execute(
            "INSERT OR IGNORE INTO player_title_imports (user_id) VALUES (?)", (str(user_id),)
        ).rowcount > 0
        if not first:
            return
        for title_id in title_ids:
            conn.execute(
                "INSERT OR IGNORE INTO player_titles (user_id, title_id) VALUES (?, ?)",
                (str(user_id), title_id),
            )
        if title_ids:
            conn.execute(
                "INSERT OR IGNORE INTO player_active_title (user_id, title_id) VALUES (?, ?)",
                (str(user_id), title_ids[0]),
            )


def get_title_role_id(title_id: str, guild_id: int) -> int | None:
    with database_connection() as conn:
        row = conn.execute(
            "SELECT role_id FROM title_guild_roles WHERE title_id = ? AND guild_id = ?",
            (title_id, str(guild_id)),
        ).fetchone()
    return int(row["role_id"]) if row else None


def save_title_role_id(title_id: str, guild_id: int, role_id: int) -> None:
    with database_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO title_guild_roles (title_id, guild_id, role_id) VALUES (?, ?, ?)",
            (title_id, str(guild_id), str(role_id)),
        )
