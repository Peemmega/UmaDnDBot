import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator, Optional
from utils.zone.zone_preset import (
    ZONE_FIELDS,
    DEFAULT_ZONE_IMAGE,
    ZONE_POINT_COST,
    normalize_zone_build,
)
import json
from utils.profile_images import resolve_public_url
from utils.icon_presets import USING_MAIN_EMOJIS
from utils.game_config import MAX_CORE_STAT, MAX_APTITUDE_LEVEL
from utils.skill.skill_ids import LEGACY_SKILL_ID_MAP
from utils.skill.skill_evolution import (
    find_incompatible_skill_pair,
    normalize_skill_slots,
    skill_conflict_message,
)

DB_PATH = os.getenv("PLAYER_DB_PATH", "/app/data/player.db")
DEFAULT_PLAYER_SKILL_SLOTS = (
    "rec_010",  # Corner Recovery
    "rec_011",  # Straightaway Recovery
    "vel_023",  # Corner Adept
    "vel_024",  # Straightaway Adept
)


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)  # ⬅️ เพิ่ม timeout
    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA journal_mode=WAL;")  # ⬅️ แก้ lock ได้ดีที่สุด
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")

    return conn


@contextmanager
def database_connection() -> Iterator[sqlite3.Connection]:
    """Provide a connection that always commits successful writes and closes."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _migrate_legacy_skill_ids(cursor: sqlite3.Cursor) -> None:
    """Replace retired ``s###`` IDs in every persisted skill loadout.

    The migration is idempotent: after an ID has been replaced it no longer
    matches a legacy key, so it is skipped on subsequent startups.
    """
    legacy_ids = tuple(LEGACY_SKILL_ID_MAP)
    placeholders = ", ".join("?" for _ in legacy_ids)

    for table in ("player_skill_zone", "skill_loadout_presets"):
        columns = {
            row["name"]
            for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for column in ("skill_slot_1", "skill_slot_2", "skill_slot_3", "skill_slot_4"):
            if column not in columns:
                continue

            rows = cursor.execute(
                f"SELECT rowid AS _rowid, {column} FROM {table} "
                f"WHERE {column} IN ({placeholders})",
                legacy_ids,
            ).fetchall()
            for row in rows:
                cursor.execute(
                    f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                    (LEGACY_SKILL_ID_MAP[row[column]], row["_rowid"]),
                )

    inventory_rows = cursor.execute(
        f"SELECT rowid AS _rowid, user_id, skill_id, granted_at FROM player_skills WHERE skill_id IN ({placeholders})",
        legacy_ids,
    ).fetchall()
    for row in inventory_rows:
        cursor.execute(
            "INSERT OR IGNORE INTO player_skills (user_id, skill_id, granted_at) VALUES (?, ?, ?)",
            (row["user_id"], LEGACY_SKILL_ID_MAP[row["skill_id"]], row["granted_at"]),
        )
        cursor.execute("DELETE FROM player_skills WHERE rowid = ?", (row["_rowid"],))


def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    tables = {row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if ("character_basic_profiles" in tables or "character_role_basic_profiles" in tables) and "character_profiles" not in tables:
        conn.close()
        raise RuntimeError("Profile migration required before starting this version; run scripts/migrate_profiles.py while all writers are stopped")

    existing_player_columns = {
        row[1] for row in cursor.execute("PRAGMA table_info(players)").fetchall()
    }
    legacy_player_data_columns = {
        "speed", "stamina", "power", "gut", "wit", "turf", "dirt",
        "sprint", "mile", "medium", "long", "front", "pace", "late",
        "end_style", "stats_point", "fans", "skill_point", "skill_slot_1",
        "skill_slot_2", "skill_slot_3", "skill_slot_4", "zone_name",
        "zone_image_url", "zone_points", "zone_build",
        "default_skill_loadout_seeded", "uma_coin",
    }
    if existing_player_columns & legacy_player_data_columns:
        conn.close()
        raise RuntimeError(
            "Player data migration required before starting this version; "
            "run scripts/migrate_playerdata.py while all writers are stopped"
        )

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS players (
            user_id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            profile_image_url TEXT,
            profile_image_updated_at INTEGER,
            debut_attempted_week TEXT,
            debut_won INTEGER NOT NULL DEFAULT 0
        )
    """)
    for column, column_type in (
        ("profile_image_url", "TEXT"),
        ("profile_image_updated_at", "INTEGER"),
        ("debut_attempted_week", "TEXT"),
        ("debut_won", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in existing_player_columns and existing_player_columns:
            cursor.execute(f"ALTER TABLE players ADD COLUMN {column} {column_type}")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS player_stats_aptitude (
            user_id INTEGER PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
            speed INTEGER NOT NULL DEFAULT 1,
            stamina INTEGER NOT NULL DEFAULT 1,
            power INTEGER NOT NULL DEFAULT 1,
            gut INTEGER NOT NULL DEFAULT 1,
            wit INTEGER NOT NULL DEFAULT 1,
            turf INTEGER NOT NULL DEFAULT 1,
            dirt INTEGER NOT NULL DEFAULT 1,
            sprint INTEGER NOT NULL DEFAULT 1,
            mile INTEGER NOT NULL DEFAULT 1,
            medium INTEGER NOT NULL DEFAULT 1,
            long INTEGER NOT NULL DEFAULT 1,
            front INTEGER NOT NULL DEFAULT 1,
            pace INTEGER NOT NULL DEFAULT 1,
            late INTEGER NOT NULL DEFAULT 1,
            end_style INTEGER NOT NULL DEFAULT 1,
            stats_point INTEGER NOT NULL DEFAULT 5
        )
    """)
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS player_skill_zone (
            user_id INTEGER PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
            fans INTEGER NOT NULL DEFAULT 1,
            skill_point INTEGER NOT NULL DEFAULT 12,
            skill_slot_1 TEXT,
            skill_slot_2 TEXT,
            skill_slot_3 TEXT,
            skill_slot_4 TEXT,
            default_skill_loadout_seeded INTEGER NOT NULL DEFAULT 0,
            zone_name TEXT DEFAULT 'Default Zone',
            zone_image_url TEXT DEFAULT '{DEFAULT_ZONE_IMAGE}',
            zone_points INTEGER NOT NULL DEFAULT 5,
            zone_build TEXT DEFAULT ('{{}}'),
            legacy_uma_coin INTEGER
        )
    """)
    cursor.execute("""
        INSERT OR IGNORE INTO player_stats_aptitude (user_id)
        SELECT user_id FROM players
    """)
    cursor.execute("""
        INSERT OR IGNORE INTO player_skill_zone (user_id)
        SELECT user_id FROM players
    """)

    # Seed the starter loadout once. Existing custom loadouts remain unchanged.
    cursor.execute(
        """
        UPDATE player_skill_zone
        SET skill_slot_1 = ?, skill_slot_2 = ?, skill_slot_3 = ?, skill_slot_4 = ?,
            default_skill_loadout_seeded = 1
        WHERE default_skill_loadout_seeded = 0
          AND skill_slot_1 IS NULL AND skill_slot_2 IS NULL
          AND skill_slot_3 IS NULL AND skill_slot_4 IS NULL
        """,
        DEFAULT_PLAYER_SKILL_SLOTS,
    )
    cursor.execute("""
        UPDATE player_skill_zone
        SET default_skill_loadout_seeded = 1
        WHERE default_skill_loadout_seeded = 0
          AND (skill_slot_1 IS NOT NULL OR skill_slot_2 IS NOT NULL
               OR skill_slot_3 IS NOT NULL OR skill_slot_4 IS NOT NULL)
    """)

    cursor.execute("""
        CREATE VIEW IF NOT EXISTS playerdata AS
        SELECT p.user_id, p.username, p.profile_image_url, p.profile_image_updated_at,
               s.speed, s.stamina, s.power, s.gut, s.wit,
               s.turf, s.dirt, s.sprint, s.mile, s.medium, s.long,
               s.front, s.pace, s.late, s.end_style, s.stats_point,
               z.fans, z.skill_point, z.skill_slot_1, z.skill_slot_2,
               z.skill_slot_3, z.skill_slot_4, z.zone_name, z.zone_image_url,
               z.zone_points, z.zone_build
        FROM players p
        JOIN player_stats_aptitude s ON s.user_id = p.user_id
        JOIN player_skill_zone z ON z.user_id = p.user_id
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS skill_loadout_presets (
        user_id INTEGER NOT NULL,
        preset_slot INTEGER NOT NULL CHECK (preset_slot BETWEEN 1 AND 3),
        preset_name TEXT NOT NULL,
        skill_slot_1 TEXT,
        skill_slot_2 TEXT,
        skill_slot_3 TEXT,
        skill_slot_4 TEXT,
        PRIMARY KEY (user_id, preset_slot)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS player_skills (
        user_id INTEGER NOT NULL,
        skill_id TEXT NOT NULL,
        granted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, skill_id)
    )
    """)
    # Preserve access to previously equipped non-common skills when upgrading.
    # Common skills are available to every player and do not need inventory rows.
    cursor.execute("""
        INSERT OR IGNORE INTO player_skills (user_id, skill_id)
        SELECT user_id, skill_slot_1 FROM player_skill_zone WHERE skill_slot_1 IS NOT NULL
        UNION SELECT user_id, skill_slot_2 FROM player_skill_zone WHERE skill_slot_2 IS NOT NULL
        UNION SELECT user_id, skill_slot_3 FROM player_skill_zone WHERE skill_slot_3 IS NOT NULL
        UNION SELECT user_id, skill_slot_4 FROM player_skill_zone WHERE skill_slot_4 IS NOT NULL
    """)

    preset_columns = {
        row["name"]
        for row in cursor.execute("PRAGMA table_info(skill_loadout_presets)").fetchall()
    }
    if "zone_name" in preset_columns:
        cursor.execute("""
        CREATE TABLE skill_loadout_presets_new (
            user_id INTEGER NOT NULL,
            preset_slot INTEGER NOT NULL CHECK (preset_slot BETWEEN 1 AND 3),
            preset_name TEXT NOT NULL,
            skill_slot_1 TEXT,
            skill_slot_2 TEXT,
            skill_slot_3 TEXT,
            skill_slot_4 TEXT,
            PRIMARY KEY (user_id, preset_slot)
        )
        """)
        cursor.execute("""
        INSERT INTO skill_loadout_presets_new (
            user_id, preset_slot, preset_name,
            skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
        )
        SELECT user_id, preset_slot, preset_name,
               skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
        FROM skill_loadout_presets
        """)
        cursor.execute("DROP TABLE skill_loadout_presets")
        cursor.execute(
            "ALTER TABLE skill_loadout_presets_new RENAME TO skill_loadout_presets"
        )

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS mailbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        reward_type TEXT,
        reward_amount INTEGER DEFAULT 0,
        is_read INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS trainer_teams (
        trainer_user_id TEXT NOT NULL,
        trainee_user_id TEXT NOT NULL UNIQUE,
        joined_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (trainer_user_id, trainee_user_id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS profile_presets (
        user_id TEXT NOT NULL,
        profile_type TEXT NOT NULL,
        name TEXT NOT NULL,
        image_url TEXT NOT NULL DEFAULT '',
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, profile_type)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS account_roles (
        user_id TEXT PRIMARY KEY,
        role TEXT NOT NULL CHECK(role IN ('trainee', 'trainer', 'npc')),
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS character_profiles (
        user_id TEXT NOT NULL,
        profile_type TEXT NOT NULL CHECK(profile_type IN ('trainee', 'trainer', 'npc')),
        self_intro TEXT, name_th TEXT, name_en TEXT, division TEXT, age INTEGER,
        birthday_day INTEGER, birthday_month INTEGER, height_cm INTEGER, dorm TEXT,
        likes TEXT, dislikes TEXT, personality TEXT, biography TEXT, additional TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, profile_type)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS team_invitations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trainer_user_id TEXT NOT NULL,
        trainee_user_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        responded_at TEXT
    )
    """)

    mailbox_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(mailbox)").fetchall()
    }
    if "profile_type" not in mailbox_columns:
        cursor.execute(
            "ALTER TABLE mailbox ADD COLUMN profile_type TEXT NOT NULL DEFAULT 'trainee'"
        )
    if "invitation_id" not in mailbox_columns:
        cursor.execute("ALTER TABLE mailbox ADD COLUMN invitation_id INTEGER")
    if "action_type" not in mailbox_columns:
        cursor.execute("ALTER TABLE mailbox ADD COLUMN action_type TEXT")
    if "action_id" not in mailbox_columns:
        cursor.execute("ALTER TABLE mailbox ADD COLUMN action_id INTEGER")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_registrations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        race_id TEXT NOT NULL,
        race_name TEXT NOT NULL,
        race_date TEXT NOT NULL,
        race_time TEXT NOT NULL,
        venue TEXT NOT NULL DEFAULT '',
        trainer_user_id TEXT,
        trainee_user_id TEXT NOT NULL,
        initiated_by TEXT NOT NULL CHECK(initiated_by IN ('trainer', 'trainee')),
        status TEXT NOT NULL CHECK(status IN ('trainer_pending', 'trainee_pending', 'confirmed', 'declined', 'cancelled')),
        availability TEXT CHECK(availability IN ('self', 'bot_auto')),
        trial_ticket INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        confirmed_at TEXT,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        reported_at TEXT,
        UNIQUE(race_id, trainee_user_id)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_registration_requests (
        actor_user_id TEXT NOT NULL,
        requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_race_registration_race_status
    ON race_registrations (race_id, status, trial_ticket, availability, confirmed_at)
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_registration_reports (
        race_id TEXT PRIMARY KEY,
        reported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_registration_forum_posts (
        event_key TEXT PRIMARY KEY,
        race_id TEXT NOT NULL,
        race_name TEXT NOT NULL,
        race_date TEXT NOT NULL,
        race_time TEXT NOT NULL,
        thread_id INTEGER NOT NULL,
        summary_message_id INTEGER NOT NULL,
        closed_at TEXT,
        closed_by TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)
    forum_post_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(race_registration_forum_posts)"
        ).fetchall()
    }
    if "closed_at" not in forum_post_columns:
        cursor.execute(
            "ALTER TABLE race_registration_forum_posts ADD COLUMN closed_at TEXT"
        )
    if "closed_by" not in forum_post_columns:
        cursor.execute(
            "ALTER TABLE race_registration_forum_posts ADD COLUMN closed_by TEXT"
        )
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_registration_forum_entries (
        registration_id INTEGER PRIMARY KEY,
        event_key TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_rankings (
        stage_key TEXT NOT NULL,
        user_id TEXT NOT NULL,
        best_score INTEGER NOT NULL,
        style TEXT NOT NULL,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (stage_key, user_id)
    )
    """)

    # race_rankings retains only a player's best score. These tables preserve
    # the order at the end of every turn for race history and statistics.
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_events (
        event_id TEXT PRIMARY KEY,
        stage_key TEXT NOT NULL,
        stage_name TEXT NOT NULL,
        race_mode TEXT NOT NULL DEFAULT 'discord_classic',
        room_id TEXT,
        started_at TEXT DEFAULT CURRENT_TIMESTAMP,
        last_logged_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_turn_positions (
        event_id TEXT NOT NULL,
        turn_number INTEGER NOT NULL,
        player_id TEXT NOT NULL,
        player_name TEXT NOT NULL,
        is_mob INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL,
        score INTEGER NOT NULL,
        score_gain INTEGER NOT NULL DEFAULT 0,
        style TEXT,
        lane INTEGER,
        recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (event_id, turn_number, player_id),
        FOREIGN KEY (event_id) REFERENCES race_events(event_id)
    )
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_race_turn_positions_event_turn
    ON race_turn_positions (event_id, turn_number)
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_actions (
        action_id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL,
        turn_number INTEGER NOT NULL,
        player_id TEXT NOT NULL,
        player_name TEXT NOT NULL,
        action_type TEXT NOT NULL,
        target_id TEXT,
        target_name TEXT,
        details_json TEXT NOT NULL DEFAULT '{}',
        recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (event_id) REFERENCES race_events(event_id)
    )
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_race_actions_event_turn
    ON race_actions (event_id, turn_number, action_id)
    """)

    # Centralized, completed-race history. This is the only authoritative
    # source for completed races and leaderboards.
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_history (
        race_id TEXT PRIMARY KEY,
        stage_key TEXT NOT NULL,
        stage_name TEXT NOT NULL,
        track TEXT,
        distance TEXT,
        total_turns INTEGER NOT NULL DEFAULT 0,
        race_mode TEXT NOT NULL DEFAULT 'discord_classic',
        record_type TEXT NOT NULL CHECK(record_type IN ('official', 'practice')),
        is_legend INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'race_engine',
        room_id TEXT,
        started_at TEXT,
        finished_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        schema_version INTEGER NOT NULL DEFAULT 1
    )
    """)
    race_history_columns = {
        row["name"]
        for row in cursor.execute("PRAGMA table_info(race_history)").fetchall()
    }
    if "is_legend" not in race_history_columns:
        cursor.execute(
            "ALTER TABLE race_history ADD COLUMN is_legend INTEGER NOT NULL DEFAULT 0"
        )
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_participants (
        race_id TEXT NOT NULL,
        participant_id TEXT NOT NULL,
        uma_id TEXT,
        uma_name TEXT NOT NULL,
        trainer_id TEXT,
        trainer_name TEXT,
        participant_type TEXT NOT NULL,
        mob_id TEXT,
        running_style TEXT,
        entry_number INTEGER,
        final_rank INTEGER,
        final_score INTEGER NOT NULL DEFAULT 0,
        snapshot_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (race_id, participant_id),
        FOREIGN KEY (race_id) REFERENCES race_history(race_id)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_participant_turns (
        race_id TEXT NOT NULL,
        participant_id TEXT NOT NULL,
        turn_number INTEGER NOT NULL,
        run_score INTEGER,
        score_before INTEGER NOT NULL DEFAULT 0,
        score_after INTEGER NOT NULL DEFAULT 0,
        stamina_before INTEGER,
        stamina_after INTEGER,
        lane INTEGER,
        position INTEGER,
        turn_data_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (race_id, participant_id, turn_number),
        FOREIGN KEY (race_id, participant_id)
          REFERENCES race_participants(race_id, participant_id)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS race_participant_actions (
        action_id INTEGER PRIMARY KEY AUTOINCREMENT,
        race_id TEXT NOT NULL,
        participant_id TEXT NOT NULL,
        turn_number INTEGER NOT NULL,
        action_type TEXT NOT NULL,
        target_participant_id TEXT,
        action_data_json TEXT NOT NULL DEFAULT '{}',
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (race_id, participant_id)
          REFERENCES race_participants(race_id, participant_id)
    )
    """)
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_race_history_stage_type ON race_history (stage_key, record_type, finished_at)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_race_participants_uma ON race_participants (uma_id, race_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_race_participants_trainer ON race_participants (trainer_id, race_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_race_turns_race_participant ON race_participant_turns (race_id, participant_id, turn_number)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_race_actions_race_participant ON race_participant_actions (race_id, participant_id, turn_number)"
    )

    # Legacy rankings contain only a name, personal-best score and style, so
    # they cannot represent a complete race. Remove both the source rows and
    # any synthetic migrated records so incomplete results are never shown.
    legacy_race_ids = [
        row[0]
        for row in cursor.execute(
            "SELECT race_id FROM race_history "
            "WHERE source = 'legacy_race_rankings' OR race_id LIKE 'legacy-ranking:%'"
        ).fetchall()
    ]
    if legacy_race_ids:
        placeholders = ", ".join("?" for _ in legacy_race_ids)
        cursor.execute(
            f"DELETE FROM race_participant_actions WHERE race_id IN ({placeholders})",
            legacy_race_ids,
        )
        cursor.execute(
            f"DELETE FROM race_participant_turns WHERE race_id IN ({placeholders})",
            legacy_race_ids,
        )
        cursor.execute(
            f"DELETE FROM race_participants WHERE race_id IN ({placeholders})",
            legacy_race_ids,
        )
        cursor.execute(
            f"DELETE FROM race_history WHERE race_id IN ({placeholders})",
            legacy_race_ids,
        )
    cursor.execute("DELETE FROM race_rankings")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS community_events (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        event_date TEXT NOT NULL,
        event_time TEXT NOT NULL DEFAULT '19:00',
        image_url TEXT,
        details TEXT NOT NULL DEFAULT '',
        capacity TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)

    _migrate_legacy_skill_ids(cursor)

    conn.commit()
    conn.close()


def _registration_now():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Bangkok"))


def race_registration_window(race_date: str, race_time: str, now=None) -> dict:
    """Return the 7-day-to-2-day registration window in Bangkok time."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    event_at = datetime.fromisoformat(f"{race_date}T{race_time}").replace(
        tzinfo=ZoneInfo("Asia/Bangkok")
    )
    now = now or _registration_now()
    opens_at = event_at - timedelta(days=7)
    closes_at = event_at - timedelta(days=2)
    return {
        "event_at": event_at,
        "opens_at": opens_at,
        "closes_at": closes_at,
        "is_open": opens_at <= now < closes_at,
    }


def _registration_mail(
    conn,
    user_id: str,
    profile_type: str,
    registration_id: int,
    title: str,
    message: str,
    action_type: str,
):
    conn.execute(
        """INSERT INTO mailbox (user_id, profile_type, title, message, action_type, action_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (str(user_id), profile_type, title, message, action_type, registration_id),
    )


def _archive_registration_action_mail(conn, registration_id: int, user_id: str) -> None:
    """Move every completed action mail for this recipient out of the unread list."""
    conn.execute(
        """UPDATE mailbox SET is_read = 1
           WHERE action_id = ? AND CAST(user_id AS TEXT) = ?
             AND action_type LIKE 'race_registration_%'""",
        (registration_id, str(user_id)),
    )


def _ensure_registration_cooldown(conn, actor_user_id: str) -> None:
    from datetime import datetime, timedelta

    last = conn.execute(
        "SELECT requested_at FROM race_registration_requests WHERE actor_user_id = ? ORDER BY rowid DESC LIMIT 1",
        (str(actor_user_id),),
    ).fetchone()
    now = _registration_now()
    if last:
        last_at = datetime.fromisoformat(last["requested_at"].replace("Z", "+00:00"))
        if last_at.tzinfo is None:
            last_at = last_at.replace(tzinfo=now.tzinfo)
        remaining = (last_at + timedelta(minutes=1) - now).total_seconds()
        if remaining > 0:
            raise ValueError(
                f"กรุณารออีก {max(1, int(remaining))} วินาทีก่อนส่งคำขอใหม่"
            )
    conn.execute(
        "INSERT INTO race_registration_requests (actor_user_id, requested_at) VALUES (?, ?)",
        (str(actor_user_id), now.isoformat(timespec="seconds")),
    )


def create_race_registration_request(
    event: dict, actor_user_id: str, actor_role: str, trainee_user_id: str
) -> dict:
    """Create the appropriate approval mail for a trainer or trainee initiated request."""
    event_window = race_registration_window(event["date"], event["time"])
    if not event_window["is_open"]:
        raise ValueError(
            "ยังไม่อยู่ในช่วงลงทะเบียน (เปิดก่อนแข่ง 7 วัน และปิดก่อนแข่ง 2 วัน)"
        )
    if actor_role not in {"trainer", "trainee"}:
        raise ValueError("เฉพาะ Trainer หรือ Umamusume เท่านั้นที่ลงทะเบียนได้")

    with database_connection() as conn:
        manually_closed = conn.execute(
            """SELECT 1 FROM race_registration_forum_posts
               WHERE race_name = ? AND race_date = ? AND race_time = ? AND closed_at IS NOT NULL LIMIT 1""",
            (event["name"], event["date"], event["time"]),
        ).fetchone()
        if manually_closed:
            raise ValueError("การลงทะเบียนสำหรับสนามนี้ปิดแล้ว")
        _ensure_registration_cooldown(conn, actor_user_id)
        trainee = conn.execute(
            "SELECT username, COALESCE(fans, 0) AS fans FROM playerdata WHERE CAST(user_id AS TEXT) = ?",
            (str(trainee_user_id),),
        ).fetchone()
        if not trainee:
            raise ValueError("ไม่พบข้อมูลสาวม้า")
        required_fans = int(
            (event.get("requirements") or {}).get("fans_required")
            or event.get("fans_required")
            or 0
        )
        if trainee["fans"] < required_fans:
            raise ValueError(
                f"ต้องมีอย่างน้อย {required_fans:,} fans จึงจะลงรายการนี้ได้"
            )

        trainer_user_id = None
        if actor_role == "trainer":
            trainer_user_id = str(actor_user_id)
            relation = conn.execute(
                "SELECT 1 FROM trainer_teams WHERE trainer_user_id = ? AND trainee_user_id = ?",
                (trainer_user_id, str(trainee_user_id)),
            ).fetchone()
            if not relation:
                raise ValueError("เลือกได้เฉพาะสาวม้าในทีมของคุณ")
            status = "trainee_pending"
        else:
            if str(actor_user_id) != str(trainee_user_id):
                raise ValueError("สาวม้าสามารถลงทะเบียนให้ตนเองเท่านั้น")
            relation = conn.execute(
                "SELECT trainer_user_id FROM trainer_teams WHERE trainee_user_id = ?",
                (str(trainee_user_id),),
            ).fetchone()
            if not relation:
                raise ValueError("สาวม้ายังไม่มี Trainer ในทีม")
            trainer_user_id = str(relation["trainer_user_id"])
            status = "trainer_pending"

        existing = conn.execute(
            "SELECT id, status FROM race_registrations WHERE race_id = ? AND trainee_user_id = ?",
            (event["id"], str(trainee_user_id)),
        ).fetchone()
        if existing and existing["status"] not in {"declined", "cancelled"}:
            raise ValueError("มีคำขอลงทะเบียนของสาวม้าคนนี้สำหรับรายการนี้อยู่แล้ว")

        values = (
            event["id"],
            event["name"],
            event["date"],
            event["time"],
            event.get("venue") or "",
            trainer_user_id,
            str(trainee_user_id),
            actor_role,
            status,
        )
        if existing:
            conn.execute(
                """UPDATE race_registrations SET race_name=?, race_date=?, race_time=?, venue=?, trainer_user_id=?,
                   initiated_by=?, status=?, availability=NULL, confirmed_at=NULL, updated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (
                    event["name"],
                    event["date"],
                    event["time"],
                    event.get("venue") or "",
                    trainer_user_id,
                    actor_role,
                    status,
                    existing["id"],
                ),
            )
            registration_id = existing["id"]
        else:
            cur = conn.execute(
                """INSERT INTO race_registrations
                   (race_id, race_name, race_date, race_time, venue, trainer_user_id, trainee_user_id, initiated_by, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                values,
            )
            registration_id = cur.lastrowid

        event_label = f"{event['name']} ({event['date']} {event['time']})"
        if status == "trainee_pending":
            _registration_mail(
                conn,
                trainee_user_id,
                "trainee",
                registration_id,
                "คำขอลงทะเบียนการแข่งขัน",
                f"Trainer ส่งคำขอลงทะเบียน {event_label} ให้คุณ โปรดยืนยันหรือปฏิเสธ.",
                "race_registration_trainee",
            )
        else:
            _registration_mail(
                conn,
                trainer_user_id,
                "trainer",
                registration_id,
                "คำขอลงทะเบียนจากสาวม้า",
                f"{trainee['username']} ขอเข้าร่วม {event_label} โปรดอนุมัติหรือปฏิเสธ.",
                "race_registration_trainer",
            )
        return get_race_registration(registration_id, conn=conn)


def get_race_registration(registration_id: int, conn=None) -> dict | None:
    owns_connection = conn is None
    conn = conn or get_connection()
    row = conn.execute(
        """SELECT registration.*, trainee.username AS trainee_name, trainer.username AS trainer_name,
                  COALESCE(trainee.fans, 0) AS fans
           FROM race_registrations registration
           JOIN playerdata trainee ON CAST(trainee.user_id AS TEXT) = registration.trainee_user_id
           LEFT JOIN players trainer ON CAST(trainer.user_id AS TEXT) = registration.trainer_user_id
           WHERE registration.id = ?""",
        (registration_id,),
    ).fetchone()
    if owns_connection:
        conn.close()
    if not row:
        return None
    data = dict(row)
    data["window"] = _serialise_registration_window(
        race_registration_window(data["race_date"], data["race_time"])
    )
    return data


def _serialise_registration_window(window: dict) -> dict:
    return {
        "opens_at": window["opens_at"].isoformat(),
        "closes_at": window["closes_at"].isoformat(),
        "is_open": window["is_open"],
    }


def delete_expired_pending_race_registrations(now=None) -> int:
    """Delete unanswered race registration requests after their response window closes."""
    now = now or _registration_now()
    with database_connection() as conn:
        rows = conn.execute("""SELECT id, race_date, race_time
               FROM race_registrations
               WHERE status IN ('trainer_pending', 'trainee_pending')""").fetchall()
        expired_ids = [
            row["id"]
            for row in rows
            if now
            >= race_registration_window(row["race_date"], row["race_time"], now)[
                "closes_at"
            ]
        ]
        if not expired_ids:
            return 0

        placeholders = ", ".join("?" for _ in expired_ids)
        conn.execute(
            f"DELETE FROM mailbox WHERE action_type LIKE 'race_registration_%' "
            f"AND action_id IN ({placeholders})",
            expired_ids,
        )
        cursor = conn.execute(
            f"DELETE FROM race_registrations WHERE id IN ({placeholders}) "
            "AND status IN ('trainer_pending', 'trainee_pending')",
            expired_ids,
        )
        return cursor.rowcount


def respond_to_race_registration(
    registration_id: int,
    actor_user_id: str,
    actor_role: str,
    accepted: bool,
    availability: str | None = None,
) -> dict:
    with database_connection() as conn:
        registration = get_race_registration(registration_id, conn=conn)
        if (
            registration
            and conn.execute(
                """SELECT 1 FROM race_registration_forum_posts
               WHERE race_name = ? AND race_date = ? AND race_time = ? AND closed_at IS NOT NULL LIMIT 1""",
                (
                    registration["race_name"],
                    registration["race_date"],
                    registration["race_time"],
                ),
            ).fetchone()
        ):
            raise ValueError("การลงทะเบียนสำหรับสนามนี้ปิดแล้ว")
        if not registration:
            raise ValueError("ไม่พบคำขอลงทะเบียน")
        if not registration["window"]["is_open"]:
            raise ValueError("หมดช่วงเวลาลงทะเบียนแล้ว")

        if registration["status"] == "trainer_pending":
            if actor_role != "trainer" or str(actor_user_id) != str(
                registration["trainer_user_id"]
            ):
                raise ValueError("เฉพาะ Trainer ของสาวม้าคนนี้เท่านั้นที่ตอบคำขอได้")
            if not accepted:
                conn.execute(
                    "UPDATE race_registrations SET status='declined', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (registration_id,),
                )
            else:
                conn.execute(
                    "UPDATE race_registrations SET status='trainee_pending', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (registration_id,),
                )
                _archive_registration_action_mail(
                    conn, registration_id, registration["trainer_user_id"]
                )
                _registration_mail(
                    conn,
                    registration["trainee_user_id"],
                    "trainee",
                    registration_id,
                    "Trainer อนุมัติคำขอลงแข่ง",
                    f"Trainer อนุมัติ {registration['race_name']} แล้ว โปรดยืนยันความพร้อมในการแข่ง.",
                    "race_registration_trainee",
                )
            if not accepted:
                _archive_registration_action_mail(
                    conn, registration_id, registration["trainer_user_id"]
                )
        elif registration["status"] == "trainee_pending":
            if actor_role != "trainee" or str(actor_user_id) != str(
                registration["trainee_user_id"]
            ):
                raise ValueError("เฉพาะสาวม้าที่ได้รับคำขอเท่านั้นที่ตอบได้")
            if not accepted:
                conn.execute(
                    "UPDATE race_registrations SET status='declined', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (registration_id,),
                )
            else:
                if availability not in {"self", "bot_auto"}:
                    raise ValueError("กรุณาเลือกความพร้อมในการแข่ง")
                conn.execute(
                    """UPDATE race_registrations SET status='confirmed', availability=?, confirmed_at=CURRENT_TIMESTAMP,
                       updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (availability, registration_id),
                )
            _archive_registration_action_mail(
                conn, registration_id, registration["trainee_user_id"]
            )
        else:
            raise ValueError("คำขอนี้ถูกตอบแล้ว")
        return get_race_registration(registration_id, conn=conn)


def list_race_registration_roster(race_id: str) -> list[dict]:
    with database_connection() as conn:
        rows = conn.execute(
            """SELECT registration.*, player.username AS trainee_name, COALESCE(player.fans, 0) AS fans
               FROM race_registrations registration
               JOIN playerdata player ON CAST(player.user_id AS TEXT) = registration.trainee_user_id
               WHERE registration.race_id = ? AND registration.status = 'confirmed'
               ORDER BY registration.trial_ticket DESC,
                        CASE registration.availability WHEN 'self' THEN 0 ELSE 1 END,
                        COALESCE(player.fans, 0) DESC, registration.confirmed_at ASC, registration.id ASC""",
            (race_id,),
        ).fetchall()
    return [
        {**dict(row), "placement": index + 1, "is_confirmed": index < 18}
        for index, row in enumerate(rows)
    ]


def list_race_registration_forum_roster(
    race_name: str, race_date: str, race_time: str
) -> list[dict]:
    """Return confirmed entries sharing the same race name, date, and time, in registration priority order."""
    with database_connection() as conn:
        rows = conn.execute(
            """SELECT registration.*, player.username AS trainee_name, COALESCE(player.fans, 0) AS fans
               FROM race_registrations registration
               JOIN playerdata player ON CAST(player.user_id AS TEXT) = registration.trainee_user_id
               WHERE registration.race_name = ? AND registration.race_date = ?
                 AND registration.race_time = ? AND registration.status = 'confirmed'
               ORDER BY registration.trial_ticket DESC,
                        CASE registration.availability WHEN 'self' THEN 0 ELSE 1 END,
                        COALESCE(player.fans, 0) DESC, registration.confirmed_at ASC, registration.id ASC""",
            (race_name, race_date, race_time),
        ).fetchall()
    return [
        {**dict(row), "placement": index + 1, "is_confirmed": index < 18}
        for index, row in enumerate(rows)
    ]


def get_race_registration_forum_post(event_key: str) -> dict | None:
    with database_connection() as conn:
        row = conn.execute(
            "SELECT * FROM race_registration_forum_posts WHERE event_key = ?",
            (event_key,),
        ).fetchone()
    return dict(row) if row else None


def get_race_registration_forum_post_by_thread(thread_id: int) -> dict | None:
    with database_connection() as conn:
        row = conn.execute(
            "SELECT * FROM race_registration_forum_posts WHERE thread_id = ?",
            (int(thread_id),),
        ).fetchone()
    return dict(row) if row else None


def close_race_registration_forum_post(thread_id: int, closed_by: str) -> dict | None:
    """Close a forum registration thread and cancel requests awaiting approval."""
    with database_connection() as conn:
        row = conn.execute(
            "SELECT * FROM race_registration_forum_posts WHERE thread_id = ?",
            (int(thread_id),),
        ).fetchone()
        if not row:
            return None
        post = dict(row)
        if post["closed_at"]:
            post["already_closed"] = True
            return post

        conn.execute(
            """UPDATE race_registration_forum_posts
               SET closed_at = CURRENT_TIMESTAMP, closed_by = ?, updated_at = CURRENT_TIMESTAMP
               WHERE event_key = ? AND closed_at IS NULL""",
            (str(closed_by), post["event_key"]),
        )
        pending = conn.execute(
            """SELECT id, trainer_user_id, trainee_user_id FROM race_registrations
               WHERE race_name = ? AND race_date = ? AND race_time = ?
                 AND status IN ('trainer_pending', 'trainee_pending')""",
            (post["race_name"], post["race_date"], post["race_time"]),
        ).fetchall()
        for registration in pending:
            conn.execute(
                "UPDATE race_registrations SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (registration["id"],),
            )
            _archive_registration_action_mail(
                conn, registration["id"], registration["trainer_user_id"]
            )
            _archive_registration_action_mail(
                conn, registration["id"], registration["trainee_user_id"]
            )
        conn.execute(
            "UPDATE race_registrations SET reported_at = COALESCE(reported_at, CURRENT_TIMESTAMP) WHERE race_id = ?",
            (post["race_id"],),
        )
        post["closed_at"] = "closed"
        post["closed_by"] = str(closed_by)
        post["cancelled_count"] = len(pending)
        return post


def save_race_registration_forum_post(
    event_key: str,
    registration: dict,
    thread_id: int,
    summary_message_id: int,
) -> None:
    with database_connection() as conn:
        conn.execute(
            """INSERT INTO race_registration_forum_posts
               (event_key, race_id, race_name, race_date, race_time, thread_id, summary_message_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(event_key) DO UPDATE SET
                   race_id=excluded.race_id, race_name=excluded.race_name,
                   race_date=excluded.race_date, race_time=excluded.race_time,
                   thread_id=excluded.thread_id, summary_message_id=excluded.summary_message_id,
                   updated_at=CURRENT_TIMESTAMP""",
            (
                event_key,
                registration["race_id"],
                registration["race_name"],
                registration["race_date"],
                registration["race_time"],
                int(thread_id),
                int(summary_message_id),
            ),
        )


def get_race_registration_forum_entry(registration_id: int) -> int | None:
    with database_connection() as conn:
        row = conn.execute(
            "SELECT message_id FROM race_registration_forum_entries WHERE registration_id = ?",
            (registration_id,),
        ).fetchone()
    return int(row["message_id"]) if row else None


def save_race_registration_forum_entry(
    registration_id: int, event_key: str, message_id: int
) -> bool:
    with database_connection() as conn:
        cursor = conn.execute(
            """INSERT OR IGNORE INTO race_registration_forum_entries
               (registration_id, event_key, message_id) VALUES (?, ?, ?)""",
            (registration_id, event_key, int(message_id)),
        )
    return cursor.rowcount > 0


def clear_race_registration_forum_entries(event_key: str) -> None:
    with database_connection() as conn:
        conn.execute(
            "DELETE FROM race_registration_forum_entries WHERE event_key = ?",
            (event_key,),
        )


def list_unposted_race_registration_forum_groups() -> list[dict]:
    with database_connection() as conn:
        rows = conn.execute(
            """SELECT DISTINCT registration.race_id, registration.race_name,
                      registration.race_date, registration.race_time
               FROM race_registrations registration
               LEFT JOIN race_registration_forum_entries entry
                 ON entry.registration_id = registration.id
               WHERE registration.status = 'confirmed' AND entry.registration_id IS NULL
               ORDER BY registration.race_date, registration.race_time, registration.race_name"""
        ).fetchall()
    return [dict(row) for row in rows]


def list_registration_reports_due() -> list[dict]:
    with database_connection() as conn:
        rows = conn.execute("""SELECT race_id, race_name, race_date, race_time, venue
               FROM race_registrations
               WHERE reported_at IS NULL
               GROUP BY race_id, race_name, race_date, race_time, venue""").fetchall()
    now = _registration_now()
    return [
        dict(row)
        for row in rows
        if now
        >= race_registration_window(row["race_date"], row["race_time"], now)[
            "closes_at"
        ]
    ]


def mark_registration_reported(race_id: str) -> None:
    with database_connection() as conn:
        conn.execute(
            "UPDATE race_registrations SET reported_at=CURRENT_TIMESTAMP WHERE race_id=?",
            (race_id,),
        )
        conn.execute(
            "INSERT OR IGNORE INTO race_registration_reports (race_id) VALUES (?)",
            (race_id,),
        )


def list_registration_report_ids() -> set[str]:
    with database_connection() as conn:
        rows = conn.execute("SELECT race_id FROM race_registration_reports").fetchall()
    return {str(row["race_id"]) for row in rows}


def list_community_events() -> list[dict]:
    with database_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM community_events ORDER BY event_date, event_time, created_at"
        ).fetchall()
    return [dict(row) for row in rows]


def create_community_event(event: dict) -> dict:
    with database_connection() as conn:
        conn.execute(
            """
            INSERT INTO community_events (
                id, name, description, event_date, event_time, image_url, details, capacity
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                event["id"],
                event["name"],
                event.get("description", ""),
                event["date"],
                event["time"],
                event.get("image_url") or None,
                event.get("details", ""),
                event.get("capacity", ""),
            ),
        )
    return event


def upsert_race_ranking(stage_key: str, user_id, score: int, style: str) -> bool:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    SELECT best_score
    FROM race_rankings
    WHERE stage_key = ? AND user_id = ?
    """,
        (stage_key, str(user_id)),
    )
    row = cursor.fetchone()

    if row is not None and int(row["best_score"]) >= int(score):
        conn.close()
        return False

    cursor.execute(
        """
    INSERT INTO race_rankings (stage_key, user_id, best_score, style, updated_at)
    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(stage_key, user_id) DO UPDATE SET
        best_score = excluded.best_score,
        style = excluded.style,
        updated_at = CURRENT_TIMESTAMP
    """,
        (stage_key, str(user_id), int(score), str(style)),
    )

    conn.commit()
    conn.close()
    return True


def record_race_rankings(stage_key: str, ranked_players) -> int:
    updated_count = 0

    for user_id, info in ranked_players:
        if str(user_id).startswith("mob_") or info.get("is_mob"):
            continue

        updated = upsert_race_ranking(
            stage_key=stage_key,
            user_id=user_id,
            score=info.get("score", 0),
            style=info.get("style", "-"),
        )
        if updated:
            updated_count += 1

    return updated_count


def record_race_turn_positions(game: dict, turn_number: int) -> str | None:
    """Store one end-of-turn leaderboard for a race that otherwise lives in memory."""
    players = game.get("players") or {}
    stage_key = str(game.get("stage_key") or "unknown")
    if not players or turn_number < 1:
        return None

    event_id = game.get("race_event_id")
    if not event_id:
        import uuid

        event_id = uuid.uuid4().hex
        game["race_event_id"] = event_id

    ranked_players = sorted(
        players.items(),
        key=lambda item: int(item[1].get("score", 0) or 0),
        reverse=True,
    )
    previous_scores = game.get("turn_snapshot_scores") or {}
    room_id = game.get("room_id") or game.get("channel_id")

    with database_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO race_events (event_id, stage_key, stage_name, race_mode, room_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                last_logged_at = CURRENT_TIMESTAMP,
                race_mode = excluded.race_mode
            """,
            (
                event_id,
                stage_key,
                str(game.get("stage_name") or stage_key),
                str(game.get("race_mode") or "discord_classic"),
                str(room_id) if room_id is not None else None,
            ),
        )

        for position, (player_id, player) in enumerate(ranked_players, start=1):
            player_key = str(player_id)
            score = int(player.get("score", 0) or 0)
            cursor.execute(
                """
                INSERT INTO race_turn_positions (
                    event_id, turn_number, player_id, player_name, is_mob,
                    position, score, score_gain, style, lane
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id, turn_number, player_id) DO UPDATE SET
                    player_name = excluded.player_name,
                    is_mob = excluded.is_mob,
                    position = excluded.position,
                    score = excluded.score,
                    score_gain = excluded.score_gain,
                    style = excluded.style,
                    lane = excluded.lane,
                    recorded_at = CURRENT_TIMESTAMP
                """,
                (
                    event_id,
                    int(turn_number),
                    player_key,
                    str(
                        player.get("display_name")
                        or player.get("username")
                        or player_key
                    ),
                    int(bool(player.get("is_mob"))),
                    position,
                    score,
                    score - int(previous_scores.get(player_id, 0) or 0),
                    str(player.get("style") or ""),
                    int(player.get("current_lane", 0) or 0) or None,
                ),
            )

    return event_id


def record_race_action(
    game: dict,
    player_id,
    action_type: str,
    details: dict | None = None,
    target_id=None,
) -> str | None:
    """Persist a Zone, Block, or Rush use at the moment it occurs."""
    player = (game.get("players") or {}).get(player_id)
    if player is None:
        return None

    event_id = game.get("race_event_id")
    if not event_id:
        import uuid

        event_id = uuid.uuid4().hex
        game["race_event_id"] = event_id

    target = (
        (game.get("players") or {}).get(target_id) if target_id is not None else None
    )
    player_name = str(player.get("display_name") or player.get("username") or player_id)
    target_name = (
        str(target.get("display_name") or target.get("username") or target_id)
        if target is not None
        else None
    )
    action_details = dict(details or {})
    action_details.setdefault("summary", action_type)
    action_log = {
        "turn": int(game.get("turn", 0) or 0),
        "player_id": str(player_id),
        "player_name": player_name,
        "action_type": str(action_type),
        "target_id": str(target_id) if target_id is not None else None,
        "target_name": target_name,
        "details": action_details,
    }

    with database_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO race_events (event_id, stage_key, stage_name, race_mode, room_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET last_logged_at = CURRENT_TIMESTAMP
            """,
            (
                event_id,
                str(game.get("stage_key") or "unknown"),
                str(game.get("stage_name") or game.get("stage_key") or "unknown"),
                str(game.get("race_mode") or "discord_classic"),
                str(game.get("room_id") or game.get("channel_id") or "") or None,
            ),
        )
        cursor.execute(
            """
            INSERT INTO race_actions (
                event_id, turn_number, player_id, player_name, action_type,
                target_id, target_name, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                action_log["turn"],
                action_log["player_id"],
                player_name,
                action_log["action_type"],
                action_log["target_id"],
                target_name,
                json.dumps(action_details, ensure_ascii=False, default=str),
            ),
        )

    game.setdefault("race_action_logs", []).append(action_log)
    return event_id


def get_race_event(event_id: str) -> dict | None:
    with database_connection() as conn:
        cursor = conn.cursor()
        event = cursor.execute(
            """SELECT event_id, stage_key, stage_name, race_mode, room_id,
                      started_at, last_logged_at
               FROM race_events WHERE event_id = ?""",
            (event_id,),
        ).fetchone()
        if event is None:
            return None
        rows = cursor.execute(
            """SELECT turn_number, player_id, player_name, is_mob, position,
                      score, score_gain, style, lane, recorded_at
               FROM race_turn_positions
               WHERE event_id = ?
               ORDER BY turn_number ASC, position ASC""",
            (event_id,),
        ).fetchall()

        actions = cursor.execute(
            """SELECT action_id, turn_number, player_id, player_name, action_type,
                      target_id, target_name, details_json, recorded_at
               FROM race_actions WHERE event_id = ?
               ORDER BY turn_number ASC, action_id ASC""",
            (event_id,),
        ).fetchall()

    return {
        "event": dict(event),
        "turns": [dict(row) for row in rows],
        "actions": [
            {**dict(row), "details": json.loads(row["details_json"] or "{}")}
            for row in actions
        ],
    }


def list_race_events(stage_key: str | None = None, limit: int = 20) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    with database_connection() as conn:
        cursor = conn.cursor()
        if stage_key:
            rows = cursor.execute(
                """SELECT event_id, stage_key, stage_name, race_mode, room_id,
                          started_at, last_logged_at
                   FROM race_events WHERE stage_key = ?
                   ORDER BY last_logged_at DESC LIMIT ?""",
                (stage_key, limit),
            ).fetchall()
        else:
            rows = cursor.execute(
                """SELECT event_id, stage_key, stage_name, race_mode, room_id,
                          started_at, last_logged_at
                   FROM race_events ORDER BY last_logged_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
    return [dict(row) for row in rows]


def clear_race_rankings(stage_key: str | None = None) -> int:
    conn = get_connection()
    cursor = conn.cursor()

    if stage_key:
        cursor.execute("DELETE FROM race_rankings WHERE stage_key = ?", (stage_key,))
    else:
        cursor.execute("DELETE FROM race_rankings")

    deleted_count = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted_count


def clear_race_records(record_type: str = "all") -> dict[str, int]:
    """Delete completed race records and all details attached to them.

    ``race_events`` is deliberately retained because it is an operational log
    of running/legacy games, not a completed race record.
    """
    normalized_type = record_type.strip().lower()
    if normalized_type not in {"all", "official", "practice"}:
        raise ValueError("Record type must be all, official, or practice")

    with database_connection() as conn:
        if normalized_type == "all":
            race_rows = conn.execute("SELECT race_id FROM race_history").fetchall()
        else:
            race_rows = conn.execute(
                "SELECT race_id FROM race_history WHERE record_type = ?",
                (normalized_type,),
            ).fetchall()

        race_ids = [row["race_id"] for row in race_rows]
        deleted_counts = {
            "race_history": 0,
            "race_participants": 0,
            "race_participant_turns": 0,
            "race_participant_actions": 0,
        }
        if not race_ids:
            return deleted_counts

        placeholders = ", ".join("?" for _ in race_ids)
        for table_name in (
            "race_participant_actions",
            "race_participant_turns",
            "race_participants",
            "race_history",
        ):
            cursor = conn.execute(
                f"DELETE FROM {table_name} WHERE race_id IN ({placeholders})",
                race_ids,
            )
            deleted_counts[table_name] = cursor.rowcount

    return deleted_counts


def delete_race_record(race_id: str) -> dict[str, int] | None:
    """Delete one completed race and its participants, turns, and actions."""
    target_id = str(race_id).strip()
    if not target_id or len(target_id) > 128:
        raise ValueError("Race ID must contain 1 to 128 characters")

    with database_connection() as conn:
        if not conn.execute(
            "SELECT 1 FROM race_history WHERE race_id = ?", (target_id,)
        ).fetchone():
            return None

        counts: dict[str, int] = {}
        for table_name in (
            "race_participant_actions",
            "race_participant_turns",
            "race_participants",
            "race_history",
        ):
            cursor = conn.execute(
                f"DELETE FROM {table_name} WHERE race_id = ?", (target_id,)
            )
            counts[table_name] = cursor.rowcount
    return counts


def clear_legacy_profile_data(user_id: str) -> dict[str, int]:
    """Remove deprecated role/profile records so the account can choose a new role.

    Player, team, mailbox, and race data are deliberately retained.
    """
    target_user_id = str(user_id)
    deleted_counts: dict[str, int] = {}

    with database_connection() as conn:
        cursor = conn.cursor()
        for table_name in ("profile_presets", "account_roles"):
            cursor.execute(
                f"DELETE FROM {table_name} WHERE user_id = ?", (target_user_id,)
            )
            deleted_counts[table_name] = cursor.rowcount

    return deleted_counts


def reset_all_data() -> dict[str, int]:
    """Remove every persisted player and gameplay record without dropping the schema."""
    tables = (
        "mailbox",
        "trainer_teams",
        "profile_presets",
        "team_invitations",
        "race_participant_actions",
        "race_participant_turns",
        "race_participants",
        "race_history",
        "race_actions",
        "race_turn_positions",
        "race_events",
        "race_rankings",
        "account_roles",
        "players",
    )
    deleted_counts: dict[str, int] = {}

    with database_connection() as conn:
        cursor = conn.cursor()
        for table_name in tables:
            cursor.execute(f"DELETE FROM {table_name}")
            deleted_counts[table_name] = cursor.rowcount

    return deleted_counts


def get_race_rankings(stage_key: str, limit: int = 10) -> list[dict]:
    # Kept for compatibility with the lobby preview. Results must come from
    # completed Centralized Race History records only.
    from utils.race.race_history import get_course_leaderboard

    return get_course_leaderboard(stage_key, limit=limit)


def add_mail(conn, user_id, title, message, reward_type, reward_amount):
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO mailbox (user_id, title, message, reward_type, reward_amount)
        VALUES (?, ?, ?, ?, ?)
    """,
        (str(user_id), title, message, reward_type, reward_amount),
    )


def get_available_trainees(trainer_user_id: str) -> list[dict]:
    conn = get_connection()
    same_account_filter = (
        "AND CAST(p.user_id AS TEXT) <> ?" if USING_MAIN_EMOJIS else ""
    )
    params = (str(trainer_user_id),) if USING_MAIN_EMOJIS else ()
    rows = conn.execute(
        f"""
        SELECT CAST(p.user_id AS TEXT) AS user_id, p.username, p.profile_image_url, p.fans
        FROM playerdata p
        JOIN account_roles ar ON CAST(ar.user_id AS TEXT) = CAST(p.user_id AS TEXT)
        LEFT JOIN trainer_teams t ON t.trainee_user_id = CAST(p.user_id AS TEXT)
        WHERE p.profile_image_url IS NOT NULL AND TRIM(p.profile_image_url) <> ''
          AND ar.role = 'trainee'
          AND t.trainee_user_id IS NULL
          {same_account_filter}
        ORDER BY p.username COLLATE NOCASE
    """,
        params,
    ).fetchall()
    conn.close()
    return [
        {
            "user_id": row["user_id"],
            "username": row["username"],
            "image_url": resolve_public_url(row["profile_image_url"]),
            "fans": row["fans"],
        }
        for row in rows
    ]


def get_trainer_team(trainer_user_id: str) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT CAST(p.user_id AS TEXT) AS user_id, p.username, p.profile_image_url, p.fans
        FROM trainer_teams t JOIN playerdata p ON CAST(p.user_id AS TEXT) = t.trainee_user_id
        JOIN account_roles ar
          ON CAST(ar.user_id AS TEXT) = CAST(p.user_id AS TEXT) AND ar.role = 'trainee'
        WHERE t.trainer_user_id = ?
        ORDER BY t.joined_at ASC
    """,
        (str(trainer_user_id),),
    ).fetchall()
    conn.close()
    return [
        {
            "user_id": row["user_id"],
            "username": row["username"],
            "image_url": resolve_public_url(row["profile_image_url"]),
            "fans": row["fans"],
        }
        for row in rows
    ]


def get_trainee_trainer(trainee_user_id: str) -> Optional[dict]:
    conn = get_connection()
    row = conn.execute(
        """
        SELECT t.trainer_user_id AS user_id, preset.name, preset.image_url
        FROM trainer_teams t
        JOIN profile_presets preset
          ON preset.user_id = t.trainer_user_id AND preset.profile_type = 'trainer'
        JOIN account_roles ar
          ON CAST(ar.user_id AS TEXT) = t.trainee_user_id AND ar.role = 'trainee'
        WHERE t.trainee_user_id = ?
    """,
        (str(trainee_user_id),),
    ).fetchone()
    conn.close()
    if not row:
        return None
    return {
        "user_id": row["user_id"],
        "username": row["name"],
        "image_url": resolve_public_url(row["image_url"]),
    }


def save_profile_preset(
    user_id: str, profile_type: str, name: str, image_url: str
) -> None:
    if profile_type not in {"trainer", "npc"}:
        raise ValueError("Only trainer and npc presets are supported")
    with database_connection() as conn:
        conn.execute(
            """
            INSERT INTO profile_presets (user_id, profile_type, name, image_url, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, profile_type) DO UPDATE SET
              name = excluded.name, image_url = excluded.image_url, updated_at = CURRENT_TIMESTAMP
        """,
            (
                str(user_id),
                profile_type,
                name.strip() or profile_type.title(),
                image_url or "",
            ),
        )


def get_profile_preset(user_id: str, profile_type: str) -> Optional[dict]:
    if profile_type not in {"trainer", "npc"}:
        raise ValueError("Only trainer and npc presets are supported")
    with database_connection() as conn:
        row = conn.execute(
            """
            SELECT name, image_url
            FROM profile_presets
            WHERE user_id = ? AND profile_type = ?
            """,
            (str(user_id), profile_type),
        ).fetchone()
    if row is None:
        return None
    return {
        "user_id": str(user_id),
        "profile_type": profile_type,
        "name": row["name"],
        "image_url": resolve_public_url(row["image_url"]),
    }


def get_character_basic_profile(
    user_id: str, profile_type: str = "trainee"
) -> Optional[dict]:
    if profile_type not in {"trainee", "trainer", "npc"}:
        raise ValueError("Profile type must be trainee, trainer, or npc")
    with database_connection() as conn:
        row = conn.execute(
            "SELECT * FROM character_profiles WHERE user_id = ? AND profile_type = ?",
            (str(user_id), profile_type),
        ).fetchone()
    if row is None:
        return None
    return {
        key: row[key]
        for key in row.keys()
        if key not in {"user_id", "profile_type", "updated_at"}
    }


def save_character_basic_profile(
    user_id: str, profile_type: str, profile: dict
) -> None:
    if profile_type not in {"trainee", "trainer", "npc"}:
        raise ValueError("Profile type must be trainee, trainer, or npc")
    fields = (
        "self_intro",
        "name_th",
        "name_en",
        "division",
        "age",
        "birthday_day",
        "birthday_month",
        "height_cm",
        "dorm",
        "likes",
        "dislikes",
        "personality",
        "biography",
        "additional",
    )
    values = [profile.get(field) for field in fields]
    columns_sql = ", ".join(fields)
    placeholders_sql = ", ".join("?" for _ in fields)
    updates_sql = ", ".join(f"{field} = excluded.{field}" for field in fields)
    with database_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO character_profiles (user_id, profile_type, {columns_sql}, updated_at)
            VALUES (?, ?, {placeholders_sql}, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, profile_type) DO UPDATE SET
              {updates_sql},
              updated_at = CURRENT_TIMESTAMP
            """,
            [str(user_id), profile_type, *values],
        )


def set_profile_preset_image(user_id: str, profile_type: str, image_url: str) -> None:
    """Update a preset avatar without replacing the player-selected name."""
    with database_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE profile_presets
            SET image_url = ?, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND profile_type = ?
            """,
            (image_url or "", str(user_id), profile_type),
        )
        if cursor.rowcount:
            return
        conn.execute(
            """
            INSERT INTO profile_presets (user_id, profile_type, name, image_url, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (str(user_id), profile_type, profile_type.title(), image_url or ""),
        )


VALID_ACCOUNT_ROLES = {"trainee", "trainer", "npc"}


def get_account_role(user_id: str) -> Optional[str]:
    conn = get_connection()
    row = conn.execute(
        "SELECT role FROM account_roles WHERE user_id = ?",
        (str(user_id),),
    ).fetchone()
    conn.close()
    return row["role"] if row else None


def select_account_role(user_id: str, username: str, role: str) -> str:
    """Synchronize an account role and ensure that role's profile data exists."""
    normalized_role = role.strip().lower()
    if normalized_role not in VALID_ACCOUNT_ROLES:
        raise ValueError("Role must be trainee, trainer, or npc")

    existing_role = get_account_role(user_id)
    if existing_role == normalized_role:
        return existing_role

    display_name = username.strip() or normalized_role.title()
    if normalized_role == "trainee":
        ensure_player(user_id, display_name)
    else:
        save_profile_preset(user_id, normalized_role, display_name, "")

    with database_connection() as conn:
        conn.execute(
            """
            INSERT INTO account_roles (user_id, role) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET role = excluded.role
            """,
            (str(user_id), normalized_role),
        )

    return normalized_role


def list_uploaded_profile_summaries() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("""
        SELECT preset.user_id, preset.profile_type, preset.name, preset.image_url
        FROM profile_presets AS preset
        JOIN account_roles AS account_role
          ON account_role.user_id = preset.user_id
         AND account_role.role = preset.profile_type
        WHERE TRIM(preset.image_url) <> ''
          AND LTRIM(preset.image_url) NOT LIKE 'data:%'
        ORDER BY preset.name COLLATE NOCASE
    """).fetchall()
    conn.close()
    return [
        {
            "id": f"{row['user_id']}:{row['profile_type']}",
            "name": row["name"],
            "image_url": row["image_url"],
            "type": row["profile_type"].title(),
        }
        for row in rows
    ]


def create_team_invitation(trainer_user_id: str, trainee_user_id: str) -> int:
    with database_connection() as conn:
        trainee = conn.execute(
            "SELECT username FROM players WHERE CAST(user_id AS TEXT) = ?",
            (str(trainee_user_id),),
        ).fetchone()
        trainer = conn.execute(
            """
            SELECT COALESCE(
                (
                    SELECT NULLIF(name, '')
                    FROM profile_presets
                    WHERE user_id = ? AND profile_type = 'trainer'
                ),
                (
                    SELECT username
                    FROM players
                    WHERE CAST(user_id AS TEXT) = ?
                )
            ) AS username
        """,
            (str(trainer_user_id), str(trainer_user_id)),
        ).fetchone()
        if not trainee or not trainer or not trainer["username"]:
            raise ValueError("Profile not found")
        if conn.execute(
            "SELECT 1 FROM trainer_teams WHERE trainee_user_id = ?",
            (str(trainee_user_id),),
        ).fetchone():
            raise ValueError("Trainee already has a trainer")
        existing = conn.execute(
            "SELECT id FROM team_invitations WHERE trainer_user_id = ? AND trainee_user_id = ? AND status = 'pending'",
            (str(trainer_user_id), str(trainee_user_id)),
        ).fetchone()
        if existing:
            raise ValueError("Invitation is already pending")
        cur = conn.execute(
            "INSERT INTO team_invitations (trainer_user_id, trainee_user_id) VALUES (?, ?)",
            (str(trainer_user_id), str(trainee_user_id)),
        )
        invitation_id = cur.lastrowid
        conn.execute(
            "INSERT INTO mailbox (user_id, profile_type, invitation_id, title, message) VALUES (?, 'trainee', ?, ?, ?)",
            (
                str(trainee_user_id),
                invitation_id,
                "Team invitation",
                f"{trainer['username']} เชิญคุณเข้าร่วมทีม.",
            ),
        )
        return invitation_id


def respond_to_team_invitation(
    invitation_id: int, trainee_user_id: str, accepted: bool
) -> None:
    with database_connection() as conn:
        invite = conn.execute(
            "SELECT trainer_user_id, trainee_user_id, status FROM team_invitations WHERE id = ?",
            (invitation_id,),
        ).fetchone()
        if (
            not invite
            or invite["trainee_user_id"] != str(trainee_user_id)
            or invite["status"] != "pending"
        ):
            raise ValueError("Invitation is no longer available")
        status = "accepted" if accepted else "declined"
        conn.execute(
            "UPDATE team_invitations SET status = ?, responded_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, invitation_id),
        )
        if accepted:
            conn.execute(
                "INSERT INTO trainer_teams (trainer_user_id, trainee_user_id) VALUES (?, ?)",
                (invite["trainer_user_id"], str(trainee_user_id)),
            )
        trainee_name = conn.execute(
            "SELECT username FROM players WHERE CAST(user_id AS TEXT) = ?",
            (str(trainee_user_id),),
        ).fetchone()["username"]
        conn.execute(
            "INSERT INTO mailbox (user_id, profile_type, title, message) VALUES (?, 'trainer', ?, ?)",
            (
                invite["trainer_user_id"],
                "Team invitation response",
                f"{trainee_name} {'ตอบรับคำเชิญของคุณ' if accepted else 'ปฏิเสธคำเชิญของคุณ'}.",
            ),
        )


def reset_all_zone_data():
    conn = get_connection()
    cursor = conn.cursor()

    default_build = {
        "flat": 0,
        "add_dkh": 0,
        "cap_floor": 0,
        "self_heal_stamina": 0,
        "modify_current_speed": 0,
    }

    cursor.execute(
        """
    UPDATE player_skill_zone
    SET zone_build = ?,
        zone_points = 5
    """,
        (json.dumps(default_build),),
    )

    conn.commit()
    conn.close()


def add_player_aptitude(user_id, aptitude_field, amount):
    valid_fields = {
        "turf",
        "dirt",
        "sprint",
        "mile",
        "medium",
        "long",
        "front",
        "pace",
        "late",
        "end_style",
    }

    if aptitude_field not in valid_fields:
        return False, "ไม่พบ aptitude นี้"

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        f"""
    UPDATE player_stats_aptitude
    SET {aptitude_field} = COALESCE({aptitude_field}, 0) + ?
    WHERE user_id = ? AND COALESCE({aptitude_field}, 0) + ? BETWEEN 1 AND ?
    """,
        (amount, user_id, amount, MAX_APTITUDE_LEVEL),
    )

    if cursor.rowcount == 0:
        conn.close()
        return False, f"ไม่พบผู้เล่นหรือค่า Aptitude อยู่นอกช่วง 1–{MAX_APTITUDE_LEVEL}"

    if amount > 0:
        add_mail(
            conn,
            user_id,
            "เลื่อนความถนัด",
            f"คุณได้รับการเลื่อนระดับ {aptitude_field}",
            "aptitude",
            1,
        )

    conn.commit()
    conn.close()
    sign = "+" if amount >= 0 else ""
    return True, f"ปรับ {aptitude_field} {sign}{amount} สำเร็จ"


def add_player_stats_point(user_id: int, amount: int):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE player_stats_aptitude
    SET stats_point = COALESCE(stats_point, 0) + ?
    WHERE user_id = ?
    """,
        (amount, user_id),
    )

    if amount > 0:
        add_mail(
            conn,
            user_id,
            "ได้รับ Stats Point",
            "คุณได้รับ stat points",
            "stats_point",
            amount,
        )
    else:
        add_mail(
            conn,
            user_id,
            "ได้รับ Stats Point",
            "คุณถูดลด stat points",
            "stats_point",
            amount,
        )

    conn.commit()
    conn.close()
    return True, f"เพิ่ม stats_point +{amount} สำเร็จ"


def add_player_skill_point(user_id: int, amount: int):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE player_skill_zone
    SET skill_point = COALESCE(skill_point, 0) + ?
    WHERE user_id = ?
    """,
        (amount, user_id),
    )

    conn.commit()
    conn.close()
    return True, f"เพิ่ม skill_point +{amount} สำเร็จ"


def add_player_fans(user_id: int | str, amount: int) -> int:
    """Adjust a player's Fans and return the resulting total."""
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise ValueError("Fans amount must be an integer")

    user_key = str(user_id)
    with database_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE player_skill_zone
            SET fans = COALESCE(fans, 0) + ?
            WHERE CAST(user_id AS TEXT) = ?
              AND COALESCE(fans, 0) + ? >= 0
            """,
            (amount, user_key, amount),
        )
        if cursor.rowcount == 0:
            exists = conn.execute(
                "SELECT 1 FROM player_skill_zone WHERE CAST(user_id AS TEXT) = ?",
                (user_key,),
            ).fetchone()
            if exists is None:
                raise LookupError("Player not found")
            raise ValueError("Fans cannot be negative")

        row = conn.execute(
            "SELECT fans FROM player_skill_zone WHERE CAST(user_id AS TEXT) = ?",
            (user_key,),
        ).fetchone()
        return int(row["fans"])


def set_player_zone_build(user_id: int, build: dict) -> None:
    conn = get_connection()
    cursor = conn.cursor()

    safe_build = normalize_zone_build(build)

    cursor.execute(
        """
    UPDATE player_skill_zone
    SET zone_build = ?
    WHERE user_id = ?
    """,
        (json.dumps(safe_build), user_id),
    )

    conn.commit()
    conn.close()


def set_player_zone_name(user_id: int, zone_name: str) -> None:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE player_skill_zone
    SET zone_name = ?
    WHERE user_id = ?
    """,
        (zone_name, user_id),
    )

    conn.commit()
    conn.close()


def set_player_zone_image_url(user_id: int, image_url: str) -> None:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE player_skill_zone
    SET zone_image_url = ?
    WHERE user_id = ?
    """,
        (image_url, user_id),
    )

    conn.commit()
    conn.close()


def set_player_profile_image(
    user_id: int | str, profile_image_url: str, updated_at: int
) -> None:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE players
    SET profile_image_url = ?,
        profile_image_updated_at = ?
    WHERE CAST(user_id AS TEXT) = ?
    """,
        (profile_image_url, updated_at, str(user_id)),
    )

    conn.commit()
    conn.close()


def set_player_skill_slot(user_id: int, slot: int, skill_id: str):
    if slot not in (1, 2, 3, 4):
        return False, "slot ต้องเป็น 1-4"

    conn = get_connection()
    cursor = conn.cursor()

    row = cursor.execute(
        "SELECT skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4 FROM player_skill_zone WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        conn.close()
        return False, "ไม่พบข้อมูลผู้เล่น"

    candidate_ids = [row[index] for index in range(4)]
    candidate_ids[slot - 1] = skill_id
    conflict = find_incompatible_skill_pair(candidate_ids)
    if conflict:
        conn.close()
        return False, skill_conflict_message(conflict)

    column = f"skill_slot_{slot}"
    cursor.execute(
        f"UPDATE player_skill_zone SET {column} = ? WHERE user_id = ?", (skill_id, user_id)
    )

    conn.commit()
    conn.close()
    return True, f"ติดตั้งสกิล {skill_id} ลงช่อง {slot} เรียบร้อย"


def clear_player_skill_slot(user_id: int, slot: int):
    if slot not in (1, 2, 3, 4):
        return False, "slot ต้องเป็น 1-4"

    conn = get_connection()
    cursor = conn.cursor()

    column = f"skill_slot_{slot}"
    cursor.execute(f"UPDATE player_skill_zone SET {column} = NULL WHERE user_id = ?", (user_id,))

    conn.commit()
    conn.close()
    return True, f"ลบสกิลในช่อง {slot} เรียบร้อย"


def get_player_skill_slots(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    SELECT skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
    FROM player_skill_zone
    WHERE user_id = ?
    """,
        (user_id,),
    )
    row = cursor.fetchone()

    conn.close()

    if row is None:
        return None

    return normalize_skill_slots(
        {
            "slot_1": row[0],
            "slot_2": row[1],
            "slot_3": row[2],
            "slot_4": row[3],
        }
    )


def get_player_acquired_skills(user_id: int | str) -> list[str]:
    """Return skill IDs explicitly owned by a player, excluding universal Common skills."""
    from utils.skill.skill_presets import SKILLS, get_skill_rarity

    with database_connection() as conn:
        rows = conn.execute(
            "SELECT skill_id FROM player_skills WHERE CAST(user_id AS TEXT) = ? ORDER BY granted_at, skill_id",
            (str(user_id),),
        ).fetchall()
    return [
        row["skill_id"]
        for row in rows
        if row["skill_id"] not in SKILLS
        or get_skill_rarity(SKILLS[row["skill_id"]]) != "common"
    ]


def grant_player_skill(user_id: int | str, skill_id: str) -> bool:
    """Grant a skill; return False when the player already owns it."""
    with database_connection() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO player_skills (user_id, skill_id) VALUES (?, ?)",
            (int(user_id), skill_id),
        )
    return cursor.rowcount > 0


def remove_player_skill(user_id: int | str, skill_id: str) -> bool:
    """Revoke a skill and remove it from equipped and saved loadouts."""
    with database_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM player_skills WHERE CAST(user_id AS TEXT) = ? AND skill_id = ?",
            (str(user_id), skill_id),
        )
        for slot in range(1, 5):
            conn.execute(
                f"UPDATE player_skill_zone SET skill_slot_{slot} = NULL WHERE CAST(user_id AS TEXT) = ? AND skill_slot_{slot} = ?",
                (str(user_id), skill_id),
            )
            conn.execute(
                f"UPDATE skill_loadout_presets SET skill_slot_{slot} = NULL WHERE CAST(user_id AS TEXT) = ? AND skill_slot_{slot} = ?",
                (str(user_id), skill_id),
            )
    return cursor.rowcount > 0


def _build_skill_loadout_preset(row: sqlite3.Row) -> dict:
    return {
        "slot": int(row[0]),
        "name": row[1],
        "skill_ids": [row[2], row[3], row[4], row[5]],
    }


def list_player_skill_loadout_presets(user_id: int) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT preset_slot, preset_name, skill_slot_1, skill_slot_2,
               skill_slot_3, skill_slot_4
        FROM skill_loadout_presets
        WHERE user_id = ?
        ORDER BY preset_slot
        """,
        (user_id,),
    ).fetchall()
    conn.close()
    return [_build_skill_loadout_preset(row) for row in rows]


def save_player_skill_loadout_preset(
    user_id: int,
    preset_slot: int,
    preset_name: str,
    skill_ids: list[str | None] | None = None,
) -> dict | None:
    if preset_slot not in (1, 2, 3):
        return None

    conn = get_connection()
    row = conn.execute(
        """
        SELECT skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
        FROM player_skill_zone
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if row is None:
        conn.close()
        return None

    current_skill_ids = [row[0], row[1], row[2], row[3]]
    safe_skill_ids = list(skill_ids) if skill_ids is not None else current_skill_ids
    if find_incompatible_skill_pair(safe_skill_ids):
        conn.close()
        return None
    conn.execute(
        """
        INSERT INTO skill_loadout_presets (
            user_id, preset_slot, preset_name,
            skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, preset_slot) DO UPDATE SET
            preset_name = excluded.preset_name,
            skill_slot_1 = excluded.skill_slot_1,
            skill_slot_2 = excluded.skill_slot_2,
            skill_slot_3 = excluded.skill_slot_3,
            skill_slot_4 = excluded.skill_slot_4
        """,
        (
            user_id,
            preset_slot,
            preset_name,
            *safe_skill_ids,
        ),
    )
    conn.commit()
    conn.close()
    return {
        "slot": preset_slot,
        "name": preset_name,
        "skill_ids": safe_skill_ids,
    }


APTITUDE_FIELDS = (
    "turf",
    "dirt",
    "sprint",
    "mile",
    "medium",
    "long",
    "front",
    "pace",
    "late",
    "end_style",
)


def update_trainer_aptitudes(user_id: str, aptitudes: dict) -> dict:
    """Update all aptitude ranks atomically in the player record used by Discord."""
    if set(aptitudes) != set(APTITUDE_FIELDS) or any(
        type(aptitudes[field]) is not int or not 1 <= aptitudes[field] <= 8
        for field in APTITUDE_FIELDS
    ):
        raise ValueError("All aptitude ranks must be integers between 1 and 8")
    with database_connection() as conn:
        role = conn.execute(
            "SELECT role FROM account_roles WHERE user_id = ?", (str(user_id),)
        ).fetchone()
        if not role or role["role"] != "trainer":
            raise PermissionError("Trainer role required")
        row = conn.execute(
            f"SELECT {', '.join(APTITUDE_FIELDS)} FROM player_stats_aptitude WHERE CAST(user_id AS TEXT) = ?",
            (str(user_id),),
        ).fetchone()
        if row is None:
            raise LookupError("Player not found")
        if any(
            aptitudes[field] > MAX_APTITUDE_LEVEL and aptitudes[field] != row[field]
            for field in APTITUDE_FIELDS
        ):
            raise ValueError(f"Aptitude level cannot exceed {MAX_APTITUDE_LEVEL}")
        assignments = ", ".join(f"{field} = ?" for field in APTITUDE_FIELDS)
        cursor = conn.execute(
            f"UPDATE player_stats_aptitude SET {assignments} WHERE CAST(user_id AS TEXT) = ?",
            (*[aptitudes[field] for field in APTITUDE_FIELDS], str(user_id)),
        )
        if not cursor.rowcount:
            raise LookupError("Player not found")
    return get_player(user_id)


ADMIN_EDITABLE_FIELDS = {
    "speed",
    "stamina",
    "power",
    "gut",
    "wit",
    "turf",
    "dirt",
    "sprint",
    "mile",
    "medium",
    "long",
    "front",
    "pace",
    "late",
    "end_style",
    "stats_point",
    "skill_point",
    "fans",
    "zone_points",
}


def set_admin_player_value(user_id: int | str, field: str, value: int) -> int:
    """Set one explicitly allow-listed player value for an administrator."""
    normalized_field = field.strip().lower()
    if normalized_field not in ADMIN_EDITABLE_FIELDS:
        raise ValueError("Unsupported player field")
    if not isinstance(value, int):
        raise ValueError("Value must be an integer")
    if normalized_field in {"speed", "stamina", "power", "gut", "wit"}:
        if not 1 <= value <= MAX_CORE_STAT:
            raise ValueError(f"Core stats must be between 1 and {MAX_CORE_STAT}")
    elif normalized_field in {
        "turf",
        "dirt",
        "sprint",
        "mile",
        "medium",
        "long",
        "front",
        "pace",
        "late",
        "end_style",
    }:
        if not 1 <= value <= MAX_APTITUDE_LEVEL:
            raise ValueError(f"Aptitude must be between 1 and {MAX_APTITUDE_LEVEL}")
    elif value < 0:
        raise ValueError("Points and fans cannot be negative")

    with database_connection() as conn:
        stats_fields = set(CORE_STAT_FIELDS) | set(APTITUDE_FIELDS) | {"stats_point"}
        cursor = conn.execute(
            f"UPDATE {'player_stats_aptitude' if normalized_field in stats_fields else 'player_skill_zone'} "
            f"SET {normalized_field} = ? WHERE CAST(user_id AS TEXT) = ?",
            (value, str(user_id)),
        )
        if cursor.rowcount == 0:
            raise LookupError("Player not found")
    return value


def reset_player_data_section(user_id: int | str, section: str) -> dict[str, int]:
    """Reset a safe, individual player-data section without touching race history."""
    normalized_section = section.strip().lower()
    if normalized_section not in {"stats", "skills", "zone"}:
        raise ValueError("Section must be stats, skills, or zone")

    user_key = str(user_id)
    result: dict[str, int] = {}
    default_zone_build = json.dumps(normalize_zone_build({}))

    with database_connection() as conn:
        if normalized_section == "stats":
            cursor = conn.execute(
                """
                UPDATE player_stats_aptitude
                SET speed = 1, stamina = 1, power = 1, gut = 1, wit = 1,
                    turf = 1, dirt = 1, sprint = 1, mile = 1, medium = 1, long = 1,
                    front = 1, pace = 1, late = 1, end_style = 1,
                    stats_point = 12
                WHERE CAST(user_id AS TEXT) = ?
                """,
                (user_key,),
            )
            result["players"] = cursor.rowcount
            conn.execute(
                "UPDATE player_skill_zone SET skill_point = 0, fans = 1 WHERE CAST(user_id AS TEXT) = ?",
                (user_key,),
            )
        elif normalized_section == "skills":
            cursor = conn.execute(
                """
                UPDATE player_skill_zone
                SET skill_slot_1 = NULL, skill_slot_2 = NULL,
                    skill_slot_3 = NULL, skill_slot_4 = NULL
                WHERE CAST(user_id AS TEXT) = ?
                """,
                (user_key,),
            )
            result["players"] = cursor.rowcount
            cursor = conn.execute(
                "DELETE FROM skill_loadout_presets WHERE CAST(user_id AS TEXT) = ?",
                (user_key,),
            )
            result["skill_loadout_presets"] = cursor.rowcount
        else:
            cursor = conn.execute(
                "UPDATE player_skill_zone SET zone_build = ?, zone_points = 5 WHERE CAST(user_id AS TEXT) = ?",
                (default_zone_build, user_key),
            )
            result["players"] = cursor.rowcount

        if not result.get("players"):
            raise LookupError("Player not found")
    return result


def clear_player_skills(user_id: int | str, slot: int | None = None) -> int:
    """Clear one equipped skill or every equipped skill for a player."""
    if slot is not None and slot not in {1, 2, 3, 4}:
        raise ValueError("Skill slot must be 1-4")

    with database_connection() as conn:
        if slot is None:
            cursor = conn.execute(
                """
                UPDATE player_skill_zone
                SET skill_slot_1 = NULL, skill_slot_2 = NULL,
                    skill_slot_3 = NULL, skill_slot_4 = NULL
                WHERE CAST(user_id AS TEXT) = ?
                """,
                (str(user_id),),
            )
        else:
            cursor = conn.execute(
                f"UPDATE player_skill_zone SET skill_slot_{slot} = NULL WHERE CAST(user_id AS TEXT) = ?",
                (str(user_id),),
            )
        if cursor.rowcount == 0:
            raise LookupError("Player not found")
    return cursor.rowcount


def remove_player_from_team(trainee_user_id: int | str) -> dict[str, int]:
    """Remove a trainee's current team assignment and pending invitations."""
    with database_connection() as conn:
        team_cursor = conn.execute(
            "DELETE FROM trainer_teams WHERE trainee_user_id = ?",
            (str(trainee_user_id),),
        )
        invite_cursor = conn.execute(
            "DELETE FROM team_invitations WHERE trainee_user_id = ? AND status = 'pending'",
            (str(trainee_user_id),),
        )
    return {
        "trainer_teams": team_cursor.rowcount,
        "pending_invitations": invite_cursor.rowcount,
    }


def clear_player_mailbox(user_id: int | str) -> int:
    with database_connection() as conn:
        cursor = conn.execute("DELETE FROM mailbox WHERE user_id = ?", (str(user_id),))
    return cursor.rowcount


def get_admin_player_overview(user_id: int | str) -> Optional[dict]:
    """Return player data plus operational metadata for the admin profile command."""
    player = get_player(user_id)
    if player is None:
        return None

    with database_connection() as conn:
        role_row = conn.execute(
            "SELECT role FROM account_roles WHERE user_id = ?", (str(user_id),)
        ).fetchone()
        trainer_row = conn.execute(
            "SELECT trainer_user_id FROM trainer_teams WHERE trainee_user_id = ?",
            (str(user_id),),
        ).fetchone()
        team_count = conn.execute(
            "SELECT COUNT(*) AS count FROM trainer_teams WHERE trainer_user_id = ?",
            (str(user_id),),
        ).fetchone()["count"]
        mailbox_count = conn.execute(
            "SELECT COUNT(*) AS count FROM mailbox WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()["count"]
        preset_count = conn.execute(
            "SELECT COUNT(*) AS count FROM skill_loadout_presets WHERE CAST(user_id AS TEXT) = ?",
            (str(user_id),),
        ).fetchone()["count"]

    player["admin"] = {
        "role": role_row["role"] if role_row else None,
        "trainer_user_id": trainer_row["trainer_user_id"] if trainer_row else None,
        "trainee_count": team_count,
        "mailbox_count": mailbox_count,
        "skill_preset_count": preset_count,
    }
    return player

    return {
        "slot": preset_slot,
        "name": preset_name,
        "skill_ids": safe_skill_ids,
    }


def apply_player_skill_loadout_preset(user_id: int, preset_slot: int) -> dict | None:
    if preset_slot not in (1, 2, 3):
        return None

    conn = get_connection()
    row = conn.execute(
        """
        SELECT preset_slot, preset_name, skill_slot_1, skill_slot_2,
               skill_slot_3, skill_slot_4
        FROM skill_loadout_presets
        WHERE user_id = ? AND preset_slot = ?
        """,
        (user_id, preset_slot),
    ).fetchone()
    if row is None:
        conn.close()
        return None

    preset = _build_skill_loadout_preset(row)
    if find_incompatible_skill_pair(preset["skill_ids"]):
        conn.close()
        return None
    conn.execute(
        """
        UPDATE player_skill_zone
        SET skill_slot_1 = ?, skill_slot_2 = ?, skill_slot_3 = ?, skill_slot_4 = ?
        WHERE user_id = ?
        """,
        (
            *preset["skill_ids"],
            user_id,
        ),
    )
    conn.commit()
    conn.close()
    return preset


def delete_player_skill_loadout_preset(user_id: int, preset_slot: int) -> bool:
    if preset_slot not in (1, 2, 3):
        return False

    conn = get_connection()
    cursor = conn.execute(
        "DELETE FROM skill_loadout_presets WHERE user_id = ? AND preset_slot = ?",
        (user_id, preset_slot),
    )
    conn.commit()
    conn.close()
    return cursor.rowcount > 0


def create_player(user_id: int, username: str):
    with database_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO players (user_id, username) VALUES (?, ?)",
            (user_id, username),
        )
        conn.execute(
            "INSERT OR IGNORE INTO player_stats_aptitude (user_id, stats_point) VALUES (?, 12)",
            (user_id,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO player_skill_zone (
                user_id, fans, skill_point, skill_slot_1, skill_slot_2,
                skill_slot_3, skill_slot_4, default_skill_loadout_seeded
            ) VALUES (?, 1, 0, ?, ?, ?, ?, 1)
            """,
            (user_id, *DEFAULT_PLAYER_SKILL_SLOTS),
        )


def remove_player_stat(user_id: int, stat_name: str, amount: int = 1) -> dict:
    valid_stats = {"speed", "stamina", "power", "gut", "wit"}

    if stat_name not in valid_stats:
        raise ValueError("Invalid stat name")

    player = get_player(user_id)
    if player is None:
        raise ValueError("Player not found")

    if player[stat_name] - amount < 1:
        raise ValueError("Stat cannot go below 1")

    conn = get_connection()
    cursor = conn.cursor()

    new_stat_value = player[stat_name] - amount
    new_stats_point = player["stats_point"] + amount

    cursor.execute(
        f"""
        UPDATE player_stats_aptitude
        SET {stat_name} = ?, stats_point = ?
        WHERE user_id = ?
        """,
        (new_stat_value, new_stats_point, user_id),
    )

    conn.commit()
    conn.close()

    return get_player(user_id)


def add_player_stat(user_id: int, stat_name: str, amount: int = 1) -> dict:
    valid_stats = {"speed", "stamina", "power", "gut", "wit"}

    if stat_name not in valid_stats:
        raise ValueError("Invalid stat name")

    player = get_player(user_id)
    if player is None:
        raise ValueError("Player not found")

    if player["stats_point"] < amount:
        raise ValueError("Not enough stats points")

    if player[stat_name] + amount > MAX_CORE_STAT:
        raise ValueError(f"{stat_name} cannot exceed {MAX_CORE_STAT}")

    conn = get_connection()
    cursor = conn.cursor()

    new_stat_value = player[stat_name] + amount
    new_stats_point = player["stats_point"] - amount

    cursor.execute(
        f"""
        UPDATE player_stats_aptitude
        SET {stat_name} = ?, stats_point = ?
        WHERE user_id = ?
        """,
        (new_stat_value, new_stats_point, user_id),
    )

    conn.commit()
    conn.close()

    return get_player(user_id)


def get_player_skill_in_slot(user_id: int, slot: int):
    if slot not in (1, 2, 3, 4):
        return None

    conn = get_connection()
    cursor = conn.cursor()

    column = f"skill_slot_{slot}"
    cursor.execute(f"SELECT {column} FROM player_skill_zone WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()

    if row is None:
        return None

    return row[0]


def get_player(user_id: int) -> Optional[dict]:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    SELECT
        user_id, username,
        speed, stamina, power, gut, wit,
        turf, dirt,
        sprint, mile, medium, long,
        front, pace, late, end_style,
        stats_point, fans, skill_point,
        profile_image_url, profile_image_updated_at,
        zone_name, zone_image_url, zone_points, zone_build,
        skill_slot_1, skill_slot_2, skill_slot_3, skill_slot_4
    FROM playerdata
    WHERE CAST(user_id AS TEXT) = ?
    """,
        (str(user_id),),
    )

    row = cursor.fetchone()

    if row is None:
        conn.close()
        return None

    raw_zone_build = json.loads(row[25] or "{}")
    zone_build = normalize_zone_build(raw_zone_build)

    if raw_zone_build != zone_build:
        cursor.execute(
            """
            UPDATE player_skill_zone
            SET zone_build = ?
            WHERE CAST(user_id AS TEXT) = ?
            """,
            (json.dumps(zone_build), str(user_id)),
        )
        conn.commit()

    conn.close()

    player_data = {
        "user_id": row[0],
        "username": row[1],
        "speed": row[2],
        "stamina": row[3],
        "power": row[4],
        "gut": row[5],
        "wit": row[6],
        "turf": row[7],
        "dirt": row[8],
        "sprint": row[9],
        "mile": row[10],
        "medium": row[11],
        "long": row[12],
        "front": row[13],
        "pace": row[14],
        "late": row[15],
        "end_style": row[16],
        "stats_point": row[17],
        "fans": row[18],
        "skill_point": row[19],
        "skill_slot_1": row[26],
        "skill_slot_2": row[27],
        "skill_slot_3": row[28],
        "skill_slot_4": row[29],
        "profile_image_url": resolve_public_url(row[20]),
        "profile_image_updated_at": row[21],
        "zone": {
            "name": row[22],
            "image_url": resolve_public_url(row[23]),
            "points": row[24],
            "build": zone_build,
        },
    }

    # Keep the existing flat fields for Discord, web, and race consumers while
    # exposing the same data in cohesive sections for player-data views/APIs.
    player_data["StatsAptitude"] = {
        key: player_data[key]
        for key in (
            "speed", "stamina", "power", "gut", "wit", "stats_point",
            "turf", "dirt", "sprint", "mile", "medium", "long",
            "front", "pace", "late", "end_style",
        )
    }
    player_data["SkillZone"] = {
        "fans": player_data["fans"],
        "skill_point": player_data["skill_point"],
        "skills": [player_data[f"skill_slot_{slot}"] for slot in range(1, 5)],
        "skill_slots": {
            f"skill_slot_{slot}": player_data[f"skill_slot_{slot}"]
            for slot in range(1, 5)
        },
        "zone": player_data["zone"],
    }
    return player_data


def get_player_summary(user_id: int | str) -> Optional[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(players)").fetchall()
    }
    has_profile_image = "profile_image_url" in columns

    if has_profile_image:
        cursor.execute(
            """
            SELECT user_id, username, profile_image_url
            FROM players
            WHERE CAST(user_id AS TEXT) = ?
            """,
            (str(user_id),),
        )
    else:
        cursor.execute(
            """
            SELECT user_id, username
            FROM players
            WHERE CAST(user_id AS TEXT) = ?
            """,
            (str(user_id),),
        )
    row = cursor.fetchone()
    conn.close()

    if row is None:
        return None

    return {
        "id": str(row["user_id"]),
        "name": row["username"],
        "image_url": (
            resolve_public_url(row["profile_image_url"]) if has_profile_image else ""
        ),
        "type": "Player",
    }


def list_player_summaries() -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(players)").fetchall()
    }
    has_profile_image = "profile_image_url" in columns

    if has_profile_image:
        cursor.execute("""
            SELECT player.user_id, player.username, player.profile_image_url
            FROM players AS player
            LEFT JOIN account_roles AS account_role
              ON CAST(account_role.user_id AS TEXT) = CAST(player.user_id AS TEXT)
            WHERE player.username IS NOT NULL AND TRIM(player.username) <> ''
              AND COALESCE(account_role.role, 'trainee') = 'trainee'
            ORDER BY player.username COLLATE NOCASE ASC, player.user_id ASC
            """)
    else:
        cursor.execute("""
            SELECT player.user_id, player.username
            FROM players AS player
            LEFT JOIN account_roles AS account_role
              ON CAST(account_role.user_id AS TEXT) = CAST(player.user_id AS TEXT)
            WHERE player.username IS NOT NULL AND TRIM(player.username) <> ''
              AND COALESCE(account_role.role, 'trainee') = 'trainee'
            ORDER BY player.username COLLATE NOCASE ASC, player.user_id ASC
            """)
    rows = cursor.fetchall()
    conn.close()

    return [
        {
            "id": str(row["user_id"]),
            "name": row["username"],
            "image_url": (
                resolve_public_url(row["profile_image_url"])
                if has_profile_image
                else ""
            ),
            "type": "Player",
        }
        for row in rows
    ]


def list_trainer_summaries() -> list[dict]:
    """Return accounts whose current role is trainer, using their trainer preset."""
    with database_connection() as conn:
        rows = conn.execute("""
            SELECT account_role.user_id, preset.name, preset.image_url
            FROM account_roles AS account_role
            JOIN profile_presets AS preset
              ON preset.user_id = account_role.user_id AND preset.profile_type = 'trainer'
            WHERE account_role.role = 'trainer'
              AND preset.name IS NOT NULL AND TRIM(preset.name) <> ''
            ORDER BY preset.name COLLATE NOCASE ASC, account_role.user_id ASC
            """).fetchall()
    return [
        {
            "id": str(row["user_id"]),
            "name": row["name"],
            "image_url": resolve_public_url(row["image_url"]),
            "type": "Trainer",
        }
        for row in rows
    ]


def set_all_aptitude(user_id: int, value: int):
    if type(value) is not int or not 1 <= value <= MAX_APTITUDE_LEVEL:
        raise ValueError(f"Aptitude must be between 1 and {MAX_APTITUDE_LEVEL}")
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE player_stats_aptitude
    SET
        turf = ?,
        dirt = ?,
        sprint = ?,
        mile = ?,
        medium = ?,
        long = ?,
        front = ?,
        pace = ?,
        late = ?,
        end_style = ?
    WHERE user_id = ?
    """,
        (value, value, value, value, value, value, value, value, value, value, user_id),
    )

    conn.commit()
    conn.close()


def reset_zone_build(zone: dict) -> None:
    if "build" not in zone or not isinstance(zone["build"], dict):
        zone["build"] = {}

    for key in ZONE_POINT_COST.keys():
        zone["build"][key] = 0

    for legacy_key in ("floor", "cap"):
        zone["build"].pop(legacy_key, None)


def ensure_player(user_id: int, username: str) -> dict:
    player = get_player(user_id)
    if player is None:
        create_player(user_id, username)
        player = get_player(user_id)

    return player


def update_player_username(user_id: str, username: str):
    player = get_player(user_id)
    if player is None:
        raise ValueError("Player not found")

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
    UPDATE players
    SET username = ?
    WHERE CAST(user_id AS TEXT) = ?
    """,
        (username, str(user_id)),
    )

    if cursor.rowcount == 0:
        conn.close()
        raise ValueError("Player not found")

    conn.commit()
    conn.close()


CORE_STAT_FIELDS = ("speed", "stamina", "power", "gut", "wit")


def update_trainer_stats(user_id: str, stats: dict) -> dict:
    """Update a Trainer's core stats without changing their stat points."""
    if set(stats) != set(CORE_STAT_FIELDS) or any(
        type(stats[field]) is not int or not 1 <= stats[field] <= 12
        for field in CORE_STAT_FIELDS
    ):
        raise ValueError("All core stats must be integers between 1 and 12")
    with database_connection() as conn:
        role = conn.execute(
            "SELECT role FROM account_roles WHERE user_id = ?", (str(user_id),)
        ).fetchone()
        if not role or role["role"] != "trainer":
            raise PermissionError("Trainer role required")
        row = conn.execute(
            f"SELECT {', '.join(CORE_STAT_FIELDS)} FROM player_stats_aptitude WHERE CAST(user_id AS TEXT) = ?",
            (str(user_id),),
        ).fetchone()
        if row is None:
            raise LookupError("Player not found")
        if any(stats[field] > MAX_CORE_STAT and stats[field] != row[field] for field in CORE_STAT_FIELDS):
            raise ValueError(f"Core stat cannot exceed {MAX_CORE_STAT}")
        assignments = ", ".join(f"{field} = ?" for field in CORE_STAT_FIELDS)
        conn.execute(
            f"UPDATE player_stats_aptitude SET {assignments} WHERE CAST(user_id AS TEXT) = ?",
            (*[stats[field] for field in CORE_STAT_FIELDS], str(user_id)),
        )
    return get_player(user_id)


# The main community uses the established S cap, while Test is where the
# extended grade ladder (Sp through UG) is available for balancing.
def update_player_stat_pool(
    user_id: int | str, *, stats: dict[str, int], stats_point: int
) -> dict:
    """Replace core stats while preserving the player's total stat-point pool.

    Keeping this rule next to the persistence code ensures every future caller
    gets the same validation and avoids partially-updated player records.
    """
    if set(stats) != set(CORE_STAT_FIELDS):
        raise ValueError("Stats must contain speed, stamina, power, gut, and wit")
    if any(
        not isinstance(value, int) or not 1 <= value <= MAX_CORE_STAT
        for value in stats.values()
    ):
        raise ValueError(f"Each stat must be an integer from 1 to {MAX_CORE_STAT}")
    if not isinstance(stats_point, int) or stats_point < 0:
        raise ValueError("Stats point must be a non-negative integer")

    with database_connection() as conn:
        row = conn.execute(
            """
            SELECT speed, stamina, power, gut, wit, stats_point
            FROM player_stats_aptitude
            WHERE CAST(user_id AS TEXT) = ?
            """,
            (str(user_id),),
        ).fetchone()
        if row is None:
            raise LookupError("Player not found")

        old_total = sum(row[field] for field in (*CORE_STAT_FIELDS, "stats_point"))
        new_total = sum(stats.values()) + stats_point
        if old_total != new_total:
            raise ValueError("Invalid total stat pool")

        conn.execute(
            """
            UPDATE player_stats_aptitude
            SET speed = ?, stamina = ?, power = ?, gut = ?, wit = ?, stats_point = ?
            WHERE CAST(user_id AS TEXT) = ?
            """,
            (*[stats[field] for field in CORE_STAT_FIELDS], stats_point, str(user_id)),
        )

    return {**stats, "stats_point": stats_point}


def update_player_stats(
    user_id: int,
    *,
    speed: Optional[int] = None,
    stamina: Optional[int] = None,
    power: Optional[int] = None,
    gut: Optional[int] = None,
    wit: Optional[int] = None,
    turf: Optional[int] = None,
    dirt: Optional[int] = None,
    sprint: Optional[int] = None,
    mile: Optional[int] = None,
    medium: Optional[int] = None,
    long: Optional[int] = None,
    front: Optional[int] = None,
    pace: Optional[int] = None,
    late: Optional[int] = None,
    end_style: Optional[int] = None,
    stats_point: Optional[int] = None,
    fans: Optional[int] = None,
    skill_point: Optional[int] = None,
):
    conn = get_connection()
    cursor = conn.cursor()

    current = get_player(user_id)
    if current is None:
        conn.close()
        raise ValueError("Player not found")

    new_speed = current["speed"] if speed is None else speed
    new_stamina = current["stamina"] if stamina is None else stamina
    new_power = current["power"] if power is None else power
    new_gut = current["gut"] if gut is None else gut
    new_wit = current["wit"] if wit is None else wit

    if any(
        not isinstance(value, int) or not 1 <= value <= MAX_CORE_STAT
        for value in (new_speed, new_stamina, new_power, new_gut, new_wit)
    ):
        conn.close()
        raise ValueError(f"Core stats must be integers from 1 to {MAX_CORE_STAT}")

    new_turf = current["turf"] if turf is None else turf
    new_dirt = current["dirt"] if dirt is None else dirt

    new_sprint = current["sprint"] if sprint is None else sprint
    new_mile = current["mile"] if mile is None else mile
    new_medium = current["medium"] if medium is None else medium
    new_long = current["long"] if long is None else long

    new_front = current["front"] if front is None else front
    new_pace = current["pace"] if pace is None else pace
    new_late = current["late"] if late is None else late
    new_end_style = current["end_style"] if end_style is None else end_style

    new_stats_point = current["stats_point"] if stats_point is None else stats_point
    new_fans = current["fans"] if fans is None else fans
    new_skill_point = current["skill_point"] if skill_point is None else skill_point

    cursor.execute(
        """
    UPDATE player_stats_aptitude
    SET
        speed = ?,
        stamina = ?,
        power = ?,
        gut = ?,
        wit = ?,
        turf = ?,
        dirt = ?,
        sprint = ?,
        mile = ?,
        medium = ?,
        long = ?,
        front = ?,
        pace = ?,
        late = ?,
        end_style = ?,
        stats_point = ?
    WHERE user_id = ?
    """,
        (
            new_speed,
            new_stamina,
            new_power,
            new_gut,
            new_wit,
            new_turf,
            new_dirt,
            new_sprint,
            new_mile,
            new_medium,
            new_long,
            new_front,
            new_pace,
            new_late,
            new_end_style,
            new_stats_point,
            user_id,
        ),
    )

    cursor.execute(
        """
        UPDATE player_skill_zone
        SET fans = ?, skill_point = ?
        WHERE user_id = ?
        """,
        (new_fans, new_skill_point, user_id),
    )

    conn.commit()
    conn.close()
