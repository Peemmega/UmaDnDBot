from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import FileResponse
import anyio.to_thread
import json
import hmac
import hashlib
import asyncio
import base64
import io
import time
import copy
import discord
from pathlib import Path
import os

from utils.database import (
    get_player, 
    get_character_basic_profile,
    save_character_basic_profile,
    get_player_summary,
    list_player_summaries,
    list_trainer_summaries,
    get_connection, 
    database_connection,
    ensure_player, 
    update_player_username,
    set_player_skill_slot,
    get_player_skill_slots,
    get_player_acquired_skills,
    list_player_skill_loadout_presets,
    save_player_skill_loadout_preset,
    apply_player_skill_loadout_preset,
    delete_player_skill_loadout_preset,
    init_db,
    set_player_profile_image,
    update_player_stat_pool,
    update_trainer_aptitudes,
    update_trainer_stats,
    get_available_trainees,
    get_trainer_team,
    get_trainee_trainer,
    get_team_name,
    set_team_name,
    get_team_invitation,
    list_teams,
    create_team_invitation,
    respond_to_team_invitation,
    save_profile_preset,
    get_profile_preset,
    set_profile_preset_image,
    list_uploaded_profile_summaries,
    get_account_role,
    select_account_role,
    list_community_events,
    create_race_registration_request,
    get_race_registration,
    respond_to_race_registration,
    list_race_registration_roster,
    race_registration_window,
    delete_expired_pending_race_registrations,
    list_registration_reports_due,
    mark_registration_reported,
    list_race_registration_forum_roster,
    get_race_registration_forum_post,
    get_race_registration_forum_post_by_thread,
    save_race_registration_forum_post,
    get_race_registration_forum_entry,
    save_race_registration_forum_entry,
    clear_race_registration_forum_entries,
    list_unposted_race_registration_forum_groups,
)
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, ImageOps, UnidentifiedImageError
from utils.zone.zone_preset import ZONE_MAX_PER_FIELD, ZONE_POINT_COST, normalize_zone_build
from utils.game_config import (
    AUTO_TURN_SKIP_COOLDOWN_SECONDS,
    MAX_APTITUDE_LEVEL,
    MAX_CORE_STAT,
    STAMINA_PENALTY_BASE_PERCENT,
    STAMINA_PENALTY_GUTS_REDUCTION,
)
from utils.race.race_presets import (
    RACE_SCHEDULE,
    RACE_PRESET,
    get_race_distance_m,
    get_race_distance_type,
    get_race_turns,
    get_race_venue,
    get_web_race_finish_distance,
)
from utils.event_schedule import EVENT_SCHEDULE
from utils.skill.skill_presets import (
    SKILLS,
    get_skill_rarity,
    SKILL_APTITUDE_OPTIONS,
    SKILL_DETAIL_OPTIONS,
    SKILL_TAG_OPTIONS,
    get_skill_category_groups,
)
from utils.skill.skill_manager import describe_trigger, describe_target, describe_effect, get_skill_display
from utils.skill.skill_evolution import (
    find_incompatible_skill_pair,
    skill_conflict_message,
)
from utils.game_manager import (
    get_game, create_game, delete_game, run_bot_race_test,
    add_mob_from_preset, add_player, set_game_rule, apply_mob_level,
)
from utils.mob.mob_presets import MOB_PRESETS
from utils.race.legend_race_presets import LEGEND_RACE_PRESETS
from utils.room_bookings import (
    ROOM_TYPES, claim_due_bookings, create_booking, get_booking,
    claim_open_booking_for_restore,
    has_completed_race_for_room,
    init_room_booking_tables, list_bookings, list_booking_members, list_booking_entrant_ids,
    update_booking, cancel_booking, withdraw_from_booking,
    list_open_bookings,
    mark_booking_failed, mark_booking_open, register_for_booking, release_booking_claim,
    save_booking_thread, save_booking_announce_message,
    retry_failed_bookings, THAI_TZ,
)
from datetime import datetime
from utils.admin_config import ADMIN_ROLE_IDS, cached_admin_role, is_bot_admin, remember_admin_role
from utils.race.race_log_embed import build_race_log_embed, build_race_log_file
from utils.channel_config import (
    RACE_REGISTRATION_FORUM_CHANNEL_ID,
    RACE_ROOM_CHANNEL_IDS,
    ROOM_BOOKING_ANNOUNCE_CHANNEL_ID,
)
from utils.race.race_web import race_web_manager
from utils.storage.titles import get_active_title_id, owned_title_ids, set_active_title
from utils.title_presets import TITLES
from utils.title_sync import PERMISSION_HINT, import_member_titles, sync_member_title_role
from utils.race.race_history import (
    OFFICIAL,
    PRACTICE,
    can_view_race,
    count_race_history,
    get_course_leaderboard,
    get_participant_history,
    get_race_by_id,
    list_race_history,
    save_completed_race,
)
from utils.race.race_completion import finalize_race
from utils.memory import trim_memory
from utils.upload_images import open_upload_image
from utils.profile_images import (
    ALLOWED_IMAGE_CONTENT_TYPES,
    MAX_PROFILE_IMAGE_BYTES,
    PROFILE_IMAGE_SIZE,
    build_profile_image_relative_url,
    build_profile_preset_image_relative_url,
    ensure_upload_dirs,
    get_profile_uploads_dir,
    get_upload_root_dir,
    resolve_public_url,
    sanitize_numeric_user_id,
    normalize_profile_preset_type,
)
from views.create_game_view import LobbyView, build_lobby_message_payload
import bot_instance

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

app = FastAPI()


ALL_SKILLS_ROLE_IDS = {1560585849685409822, 1561300248461181040}


async def _has_all_skill_access(user_id: int | str) -> bool:
    """Check the user's current Discord roles without persisting skill ownership."""
    # Trainer accounts have full access to the skill library. Keep this tied to
    # the account's selected role so the dashboard and API enforce the same rule.
    if get_account_role(str(user_id)) == "trainer":
        return True

    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        return False

    member_id = int(user_id)

    async def check_member_roles() -> bool:
        for guild in bot.guilds:
            member = guild.get_member(member_id)
            if member is None:
                try:
                    member = await guild.fetch_member(member_id)
                except (discord.NotFound, discord.Forbidden):
                    continue
            if any(role.id in ALL_SKILLS_ROLE_IDS for role in member.roles):
                return True
        return False

    # FastAPI runs in its own thread; Discord's HTTP session must be used on
    # the bot's event loop, so schedule the lookup there and await its result.
    lookup = asyncio.run_coroutine_threadsafe(check_member_roles(), bot.loop)
    return await asyncio.wrap_future(lookup)


def _cors_origins() -> list[str]:
    """Allow production, local development, and the Railway web URL for this environment."""
    origins = {
        "https://umaroleplaycommunity.up.railway.app",
        "https://umaroleplaytest.up.railway.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    }
    configured_origins = os.getenv("CORS_ORIGINS") or os.getenv("FRONTEND_URL") or ""
    origins.update(origin.strip().rstrip("/") for origin in configured_origins.split(",") if origin.strip())
    return sorted(origins)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_ALREADY_COMPRESSED_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg", ".gif", ".mp3", ".ogg", ".woff2")


class SelectiveGZipMiddleware:
    """Gzip JSON/text responses but skip image payloads that are already compressed."""

    def __init__(self, app, minimum_size: int = 1024):
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "").lower()
            if path.endswith(_ALREADY_COMPRESSED_SUFFIXES):
                await self.app(scope, receive, send)
                return
        await self.gzip_app(scope, receive, send)


class CachedStaticFiles(StaticFiles):
    """StaticFiles that adds Cache-Control so browsers/CDNs stop re-fetching unchanged files.

    StaticFiles already sends ETag/Last-Modified, so revalidation is cheap (304),
    but without max-age browsers still make a request for every use.  Files that
    are addressed with a ?v= cache-buster can be cached for a day; others get a
    short max-age so an overwritten upload shows up quickly.
    """

    def __init__(
        self, *args, versioned_max_age: int = 86400, default_max_age: int = 300,
        webp_fallback: bool = False, **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.webp_fallback = webp_fallback
        self.versioned_max_age = versioned_max_age
        self.default_max_age = default_max_age

    async def get_response(self, path, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # Stored race history still links to the old .png/.jpg names.  When
            # only the smaller .webp sibling exists, serve that instead of 404.
            if exc.status_code != 404 or not self.webp_fallback:
                raise
            stem, dot, suffix = path.rpartition(".")
            if not dot or suffix.lower() not in ("png", "jpg", "jpeg"):
                raise
            full_path, stat_result = await anyio.to_thread.run_sync(self.lookup_path, f"{stem}.webp")
            if stat_result is None:
                raise
            response = FileResponse(full_path, stat_result=stat_result, media_type="image/webp")
        if response.status_code in (200, 304):
            has_version = b"v=" in scope.get("query_string", b"")
            max_age = self.versioned_max_age if has_version else self.default_max_age
            response.headers["Cache-Control"] = f"public, max-age={max_age}"
        return response


class PublicCacheHeadersMiddleware:
    """Add short Cache-Control to read-only preset endpoints that are identical for everyone.

    /skills, /races and friends are built from static presets, yet browsers
    re-downloaded them (tens to hundreds of KB) on every page view.  A short
    max-age lets the browser reuse the response without any frontend change.
    """

    MAX_AGE_BY_PATH = {
        "/skills": 300,
        "/skills/tags": 300,
        "/skills/categories": 300,
        "/races": 300,
        "/news": 60,
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        max_age = None
        if scope["type"] == "http" and scope.get("method") == "GET":
            max_age = self.MAX_AGE_BY_PATH.get(scope.get("path", ""))
        if max_age is None:
            await self.app(scope, receive, send)
            return

        async def send_with_cache(message):
            if message["type"] == "http.response.start" and message.get("status") == 200:
                headers = list(message.get("headers", []))
                if not any(name.lower() == b"cache-control" for name, _ in headers):
                    headers.append((b"cache-control", f"public, max-age={max_age}".encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_cache)


app.add_middleware(PublicCacheHeadersMiddleware)
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024)
ensure_upload_dirs()
app.mount("/uploads", CachedStaticFiles(directory=str(get_upload_root_dir())), name="uploads")
# Bundled assets only change on deploy, so cache them for a day regardless of query string.
app.mount(
    "/app/assets",
    CachedStaticFiles(directory=str(ASSETS_DIR), default_max_age=86400, webp_fallback=True),
    name="app-assets",
)


async def flush_due_registration_reports():
    # Final registration results are written into the corresponding Forum post.
    if RACE_REGISTRATION_FORUM_CHANNEL_ID is None:
        return
    for report in list_registration_reports_due():
        roster = list_race_registration_forum_roster(
            report["race_name"], report["race_date"], report["race_time"],
        )
        if not roster:
            mark_registration_reported(report["race_id"])
            continue
        try:
            synced = await _run_registration_forum_sync(roster[0], finalized=True)
            if synced:
                mark_registration_reported(report["race_id"])
        except Exception as exc:
            print(f"[registration] Final Forum summary failed for {report['race_id']}: {exc}")


_registration_forum_locks: dict[str, asyncio.Lock] = {}


def _registration_forum_event_key(registration: dict) -> str:
    return json.dumps(
        [registration["race_name"], registration["race_date"], registration["race_time"]],
        ensure_ascii=False,
        separators=(",", ":"),
    )



def _registration_priority_embed(
    registration: dict,
    roster: list[dict],
    *,
    finalized: bool = False,
) -> discord.Embed:
    lines = []
    for entry in roster:
        method = "ลงแข่งเอง" if entry["availability"] == "self" else "Bot Auto"
        trial = " · Trial Ticket" if entry["trial_ticket"] else ""
        category = "ผู้เข้าแข่งขัน" if entry["is_confirmed"] else "รายชื่อสำรอง"
        lines.append(
            f"**{entry['placement']}. {str(entry['trainee_name'])[:80]}** — "
            f"{int(entry['fans']):,} fans · {method}{trial} · {category}"
        )

    heading = (
        f"**วันที่:** {registration['race_date']} เวลา {registration['race_time']} (GMT+7)\n"
        f"**สนาม:** {registration.get('venue') or '-'}\n"
        f"**สถานะ:** {'ปิดรับสมัครแล้ว' if finalized else 'กำลังเปิดรับสมัคร'}\n"
        "**ลำดับสิทธิ์:** Trial Ticket → ลงแข่งเอง → Fans มาก → ยืนยันก่อน\n\n"
    )
    included_lines = []
    for line in lines:
        if len(heading) + len("\n".join([*included_lines, line])) > 3800:
            break
        included_lines.append(line)
    description = heading + "\n".join(included_lines)
    if len(included_lines) < len(lines):
        description += f"\n\nแสดง {len(included_lines)} จาก {len(roster)} คน · รายชื่อที่เหลือยังเรียงอยู่ในระบบ"

    embed = discord.Embed(
        title="สรุปผลลงทะเบียน · ปิดรับสมัครแล้ว" if finalized else "ลำดับการลงทะเบียน",
        description=description,
        color=discord.Color.from_rgb(111, 77, 163),
    )
    embed.set_author(name=registration["race_name"][:256])
    footer = f"ผู้ลงทะเบียนทั้งหมด {len(roster)} คน"
    embed.set_footer(text=f"{footer} · สรุปสุดท้าย" if finalized else f"{footer} · อัปเดตอัตโนมัติ")
    return embed


def _registration_entry_embed(registration: dict) -> discord.Embed:
    method = "ลงแข่งเอง" if registration["availability"] == "self" else "Bot Auto"
    embed = discord.Embed(
        title="มีผู้ลงทะเบียนแข่งขันเพิ่ม",
        description=(
            f"{registration['race_name']} · {registration['race_date']} "
            f"{registration['race_time']} (GMT+7)"
        ),
        color=discord.Color.from_rgb(61, 153, 117),
    )
    embed.add_field(name="ชื่อในระบบ", value=str(registration["trainee_name"])[:1024], inline=True)
    embed.add_field(name="Fans", value=f"{int(registration['fans']):,}", inline=True)
    embed.add_field(name="รูปแบบลงแข่ง", value=method, inline=True)
    if registration["trial_ticket"]:
        embed.add_field(name="สิทธิ์เพิ่มเติม", value="Trial Ticket", inline=False)
    embed.set_footer(text=f"Registration #{registration['id']}")
    return embed


async def _sync_registration_forum_post(registration: dict, *, finalized: bool = False) -> bool:
    if RACE_REGISTRATION_FORUM_CHANNEL_ID is None or registration.get("status") != "confirmed":
        return False
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        return False

    event_key = _registration_forum_event_key(registration)
    lock = _registration_forum_locks.setdefault(event_key, asyncio.Lock())
    async with lock:
        forum = bot.get_channel(RACE_REGISTRATION_FORUM_CHANNEL_ID)
        if forum is None:
            forum = await bot.fetch_channel(RACE_REGISTRATION_FORUM_CHANNEL_ID)
        if not isinstance(forum, discord.ForumChannel):
            raise TypeError(f"Configured registration channel {RACE_REGISTRATION_FORUM_CHANNEL_ID} is not a ForumChannel")
        applied_tags = forum.available_tags[:1] if forum.flags.require_tag else []
        if forum.flags.require_tag and not applied_tags:
            raise RuntimeError("The registration forum requires a tag but has no available tags")

        roster = list_race_registration_forum_roster(
            registration["race_name"], registration["race_date"], registration["race_time"],
        )
        if not roster:
            return False
        post_record = get_race_registration_forum_post(event_key)
        finalized = finalized or bool(post_record and post_record.get("closed_at"))
        summary_embed = _registration_priority_embed(registration, roster, finalized=finalized)
        thread = None
        summary_message = None
        replacing_thread = False

        if post_record:
            thread = bot.get_channel(int(post_record["thread_id"]))
            if not isinstance(thread, discord.Thread):
                try:
                    thread = await bot.fetch_channel(int(post_record["thread_id"]))
                except discord.NotFound:
                    thread = None
            if not isinstance(thread, discord.Thread):
                thread = None
                replacing_thread = True
            else:
                if thread.archived:
                    await thread.edit(archived=False)
                try:
                    summary_message = await thread.fetch_message(int(post_record["summary_message_id"]))
                except discord.NotFound:
                    summary_message = None

        if thread is None:
            if replacing_thread:
                clear_race_registration_forum_entries(event_key)
            thread_name = (
                f"{registration['race_name']} — {registration['race_date']} {registration['race_time']}"
            )[:100]
            created = await forum.create_thread(
                name=thread_name,
                embed=summary_embed,
                applied_tags=applied_tags,
                allowed_mentions=discord.AllowedMentions.none(),
                reason=f"Race registration board for {registration['race_name']} ({registration['race_date']} {registration['race_time']})",
            )
            thread = created.thread
            summary_message = created.message
            save_race_registration_forum_post(
                event_key, registration, thread.id, summary_message.id,
            )
        elif summary_message is None:
            summary_message = await thread.send(
                embed=summary_embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            save_race_registration_forum_post(
                event_key, registration, thread.id, summary_message.id,
            )
        else:
            await summary_message.edit(
                embed=summary_embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        for entry in roster:
            message_id = get_race_registration_forum_entry(int(entry["id"]))
            if message_id is not None:
                continue
            entry_message = await thread.send(
                embed=_registration_entry_embed(entry),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            save_race_registration_forum_entry(int(entry["id"]), event_key, entry_message.id)
        return True


async def _run_registration_forum_sync(registration: dict, *, finalized: bool = False) -> bool:
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        return False
    future = asyncio.run_coroutine_threadsafe(
        _sync_registration_forum_post(registration, finalized=finalized), bot.loop,
    )
    return await asyncio.wrap_future(future)


async def finalize_registration_forum_thread(thread_id: int) -> bool:
    """Refresh the saved summary embed as closed for a forum registration thread."""
    post = get_race_registration_forum_post_by_thread(thread_id)
    if not post:
        return False
    roster = list_race_registration_forum_roster(
        post["race_name"], post["race_date"], post["race_time"],
    )
    if not roster:
        return False
    return await _run_registration_forum_sync(roster[0], finalized=True)


async def flush_pending_race_registration_forum_posts():
    if RACE_REGISTRATION_FORUM_CHANNEL_ID is None:
        return
    for registration in list_unposted_race_registration_forum_groups():
        if not race_registration_window(registration["race_date"], registration["race_time"])["is_open"]:
            continue
        try:
            await _run_registration_forum_sync({**registration, "status": "confirmed"})
        except Exception as exc:
            print(
                "[registration] Forum sync retry failed "
                f"for {registration['race_id']} ({registration['race_date']} {registration['race_time']}): {exc}"
            )


class RoomBookingCreatePayload(BaseModel):
    user_id: str
    booking_type: str
    stage_key: str
    date: str
    time: str
    visibility: str = "public"
    invited_ids: list[str] = Field(default_factory=list)
    settings: dict = Field(default_factory=dict)


class RoomBookingUpdatePayload(BaseModel):
    user_id: str
    stage_key: str
    date: str
    time: str
    visibility: str = "public"
    invited_ids: list[str] = Field(default_factory=list)
    settings: dict = Field(default_factory=dict)


class RoomBookingJoinPayload(BaseModel):
    user_id: str
    username: str = ""


def _verify_room_booking_proxy(request: Request, body: bytes) -> None:
    secret = os.getenv("ADMIN_DATA_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="Room booking proxy is not configured")
    timestamp = request.headers.get("X-Room-Booking-Timestamp", "")
    signature = request.headers.get("X-Room-Booking-Signature", "")
    try:
        timestamp_value = int(timestamp)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid room booking authorization") from exc
    if abs(time.time() - timestamp_value) > 300:
        raise HTTPException(status_code=403, detail="Expired room booking authorization")
    message = b".".join((
        timestamp.encode(), request.method.encode(), request.url.path.encode(),
        request.url.query.encode(), body,
    ))
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid room booking authorization")


async def _race_history_viewer(request: Request, viewer_id: str = "") -> tuple[str | None, bool]:
    """Resolve who is reading race history.

    Only requests signed by the web app proxy (which injects the logged-in
    Discord id) are trusted; anonymous/direct calls only see official races.
    """
    if not request.headers.get("X-Room-Booking-Signature"):
        return None, False
    _verify_room_booking_proxy(request, await request.body())
    viewer = str(viewer_id or "")
    if not viewer.isdigit():
        return None, False
    return viewer, await _is_admin(viewer)


def _room_booking_options():
    from utils.race.race_presets import RACE_PRESET
    from utils.race.race_aptitude import get_aptitude_values

    stages = [
        {"key": key, "name": value.get("name", key)}
        for key, value in RACE_PRESET.items()
    ]
    legend_presets = []
    for key, preset in LEGEND_RACE_PRESETS.items():
        legend = MOB_PRESETS.get(preset.get("legend_key"), {})
        stage = RACE_PRESET.get(preset.get("stage_key"), {})
        legend_level = int(preset.get("legend_level", 1))
        mob_level = int((preset.get("mobs") or {}).get("level", 2))
        debut_mob_keys = RACE_PRESET.get("Debut", {}).get("auto_mobs", [])
        leveled_profile = apply_mob_level(copy.deepcopy(legend.get("race_profile", {})), legend_level)
        try:
            avatar_path = Path(legend.get("avatar", "")).resolve().relative_to(ASSETS_DIR.resolve()).as_posix()
            image_url = f"/app/assets/{avatar_path}"
        except (ValueError, OSError):
            image_url = legend.get("thumnail", "")
        aptitude_values = get_aptitude_values(
            leveled_profile,
            stage.get("track"),
            get_race_distance_type(stage),
            legend.get("style"),
        )
        aptitude_labels = {
            "track": "turf" if stage.get("track") != "dirt" else "dirt",
            "distance": aptitude_values["distance_field"],
            "style": aptitude_values["style_field"],
        }
        skills = [
            {
                "id": skill_id,
                "name": SKILLS.get(skill_id, {}).get("name", skill_id),
                "icon": SKILLS.get(skill_id, {}).get("icon", ""),
                "cooldown": SKILLS.get(skill_id, {}).get("cooldown", 0),
                "cost": SKILLS.get(skill_id, {}).get("cost", 0),
                "target": describe_target(SKILLS.get(skill_id, {}).get("target", {})),
                "trigger": describe_trigger(SKILLS.get(skill_id, {}).get("trigger", {})),
                "effects": [
                    describe_effect(effect)
                    for effect in SKILLS.get(skill_id, {}).get("effects", [])
                ],
            }
            for _, skill_id in sorted(legend.get("skills", {}).items(), key=lambda item: int(item[0]))
        ]
        legend_presets.append({
            "key": key,
            "name": legend.get("name", preset.get("legend_key", key)),
            "legend_key": preset.get("legend_key"),
            "legend_level": legend_level,
            "mob_level": mob_level,
            "mob_count": len(debut_mob_keys),
            "image_url": image_url,
            "style": legend.get("style", ""),
            "stats": {key: leveled_profile.get(key, 0) for key in ("speed", "stamina", "power", "gut", "wit")},
            "skills": skills,
            "aptitudes": [
                {"key": key, "label": aptitude_labels[key], "rank": aptitude_values[f"{key}_rank"]}
                for key in ("track", "distance", "style")
            ],
            "stage_key": preset.get("stage_key"),
            "stage_name": stage.get("name", preset.get("stage_key", "")),
            "mobs": [
                {"key": mob_key, "level": mob_level, "name": MOB_PRESETS.get(mob_key, {}).get("name", mob_key)}
                for mob_key in debut_mob_keys
            ],
            "weather": preset.get("weather", "none"),
            "record_type": preset.get("record_type", "official"),
        })
    mobs = [
        {"key": key, "name": value.get("name", key)}
        for key, value in MOB_PRESETS.items()
    ]
    return {
        "stages": stages,
        "legend_presets": legend_presets,
        "mobs": mobs,
        "players": list_player_summaries(),
        "trainers": list_trainer_summaries(),
    }


async def _is_admin(user_id) -> bool:
    """Admin by ID in ADMIN_IDS, or by holding an admin role in the Discord guild.

    Web requests carry no member object, so the role is fetched from Discord
    (cached for a few minutes in utils.admin_config).
    """
    if not str(user_id).isdigit():
        return False
    if is_bot_admin(user_id):
        return True
    cached = cached_admin_role(user_id)
    if cached is not None:
        return cached
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        return False

    async def check_roles() -> bool:
        guild_env = os.getenv("DISCORD_GUILD_ID", "")
        guilds = [bot.get_guild(int(guild_env))] if guild_env.isdigit() else list(bot.guilds)
        for guild in guilds:
            if guild is None:
                continue
            member = guild.get_member(int(user_id))
            if member is None:
                try:
                    member = await guild.fetch_member(int(user_id))
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    continue
            if any(role.id in ADMIN_ROLE_IDS for role in member.roles):
                return True
        return False

    try:
        result = await asyncio.wait_for(
            asyncio.wrap_future(asyncio.run_coroutine_threadsafe(check_roles(), bot.loop)),
            timeout=10,
        )
    except (asyncio.TimeoutError, discord.HTTPException):
        return False
    remember_admin_role(user_id, result)
    return result


@app.get("/room-bookings/options")
async def api_room_booking_options(request: Request, user_id: str = ""):
    _verify_room_booking_proxy(request, await request.body())
    options = _room_booking_options()
    options["viewer"] = {
        "is_admin": await _is_admin(user_id),
        "role": get_account_role(user_id) if str(user_id).isdigit() else None,
    }
    return options


@app.get("/room-bookings")
async def api_list_room_bookings(request: Request, user_id: str = ""):
    _verify_room_booking_proxy(request, await request.body())
    is_admin = await _is_admin(user_id)
    return {
        "rooms": list_bookings(user_id or None, see_all_private=is_admin),
        "viewer": {"is_admin": is_admin},
    }


BOOKING_WEATHER_TEXT = {
    "none": "อากาศปกติ",
    "random": "สุ่มอากาศ",
    "warm": "อากาศอบอุ่น",
    "sunny": "แดดร้อน",
    "rainy": "ฝนตก",
    "snowy": "หิมะตก",
}


def _build_booking_announcement(booking: dict) -> str:
    """Plain-text notice for the booking channel, following the community's template."""
    start_local = datetime.fromisoformat(booking["starts_at"]).astimezone(THAI_TZ)
    settings = booking.get("settings") or {}
    creator_id = str(booking["creator_id"])
    creator_is_trainer = get_account_role(creator_id) == "trainer"

    # Participants = invited Umamusume + everyone who signed up (any role), minus a trainer creator.
    members = list_booking_members(booking["booking_id"])
    member_names = {str(member["user_id"]): member["username"] for member in members}
    candidate_ids = list(dict.fromkeys([
        *([] if creator_is_trainer else [creator_id]),
        *(str(value) for value in booking.get("invited_ids") or [] if get_account_role(str(value)) == "trainee"),
        *member_names,
    ]))
    umamusume = []
    for user_id in candidate_ids:
        if user_id == creator_id and creator_is_trainer:
            continue
        summary = get_player_summary(user_id) or {}
        umamusume.append(summary.get("name") or member_names.get(user_id) or user_id)

    extras = []
    if booking["booking_type"] == "legend":
        extras.append(f"Legend {booking.get('legend_name') or settings.get('legend_key', '')} Lv.{settings.get('legend_level', 1)}")
    elif booking["booking_type"] == "debut":
        extras.append("Debut")
    if settings.get("mob_level") and (settings.get("mobs") or booking["booking_type"] != "practice"):
        extras.append(f"บอทเวล{settings['mob_level']}")
    elif booking["booking_type"] == "practice":
        extras.append("ไม่มีบอท")
    weather = settings.get("weather", "none")
    extras.append(BOOKING_WEATHER_TEXT.get(weather, weather))
    if settings.get("fast_mode"):
        extras.append("Fast Mode")
    if booking["visibility"] == "private":
        extras.append("🔒 Private (เฉพาะผู้ได้รับเชิญ)")

    return "\n".join([
        *(["❌ ยกเลิกการจองแล้ว"] if booking.get("status") == "cancelled" else []),
        f"ชื่อเทรนเนอร์: {booking['creator_name'] if creator_is_trainer else '-'}",
        f"สาวม้าที่เข้าร่วมสนาม: {'、'.join(umamusume) if umamusume else '-'}",
        f"วันและเวลา: {start_local:%d/%m/%Y} {start_local:%H:%M}",
        f"สนาม: {booking.get('stage_name') or booking['stage_key']}",
        f"เพิ่มเติม: {' '.join(extras)}",
    ])


async def _sync_booking_announcement(booking_id: str) -> None:
    """Post the booking notice once, then edit that same message on later calls."""
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        return
    booking = get_booking(booking_id)
    if not booking:
        return
    content = _build_booking_announcement(booking)
    no_pings = discord.AllowedMentions.none()

    async def run():
        channel = bot.get_channel(ROOM_BOOKING_ANNOUNCE_CHANNEL_ID) or await bot.fetch_channel(ROOM_BOOKING_ANNOUNCE_CHANNEL_ID)
        message_id = booking.get("announce_message_id")
        if message_id:
            try:
                message = await channel.fetch_message(int(message_id))
                await message.edit(content=content, allowed_mentions=no_pings)
                return
            except discord.NotFound:
                pass
        message = await channel.send(content, allowed_mentions=no_pings)
        save_booking_announce_message(booking["booking_id"], str(message.id))

    try:
        future = asyncio.run_coroutine_threadsafe(run(), bot.loop)
        await asyncio.wait_for(asyncio.wrap_future(future), timeout=15)
    except Exception as exc:  # The booking itself must not fail because of the notice.
        print(f"[room-booking] Could not announce {booking_id}: {exc}", flush=True)


def _validate_booking_payload(booking_type: str, stage_key: str, settings: dict, invited_ids: list[str]) -> list[str]:
    """Check choices against the live option lists; returns the de-duplicated invite list."""
    options = _room_booking_options()
    if booking_type != "legend" and stage_key not in {item["key"] for item in options["stages"]}:
        raise HTTPException(status_code=400, detail="ไม่พบสนามที่เลือก")
    if booking_type not in ROOM_TYPES:
        raise HTTPException(status_code=400, detail="ประเภทห้องไม่ถูกต้อง")
    if booking_type == "legend" and settings.get("legend_preset_key") not in {item["key"] for item in options["legend_presets"]}:
        raise HTTPException(status_code=400, detail="ไม่พบ Legend preset ที่เลือก")
    allowed_mobs = {item["key"] for item in options["mobs"]}
    for mob in settings.get("mobs") or []:
        if not isinstance(mob, dict) or mob.get("key") not in allowed_mobs:
            raise HTTPException(status_code=400, detail="ไม่พบ Mob ที่เลือก")
    known_players = {item["id"] for item in [*options["players"], *options["trainers"]]}
    invited = list(dict.fromkeys(str(value) for value in invited_ids))
    if any(value not in known_players for value in invited):
        raise HTTPException(status_code=400, detail="มีสมาชิกที่เลือกไม่ถูกต้อง")
    return invited


@app.post("/room-bookings")
async def api_create_room_booking(request: Request, payload: RoomBookingCreatePayload):
    _verify_room_booking_proxy(request, await request.body())
    role = get_account_role(payload.user_id) if str(payload.user_id).isdigit() else None
    is_admin = await _is_admin(payload.user_id)
    # Legend Race and Debut bookings are admin-only; Trainers may book practice rooms.
    if not is_admin and not (role == "trainer" and payload.booking_type == "practice"):
        raise HTTPException(status_code=403, detail="Trainer สร้างได้เฉพาะห้องฝึกซ้อม (Legend Race และ Debut สร้างได้เฉพาะ Admin)")
    invited_ids = _validate_booking_payload(payload.booking_type, payload.stage_key, payload.settings, payload.invited_ids)
    creator = (get_profile_preset(payload.user_id, "trainer") if role == "trainer" else None) or get_player_summary(payload.user_id) or {}
    creator_name = creator.get("name") or ("Trainer" if role == "trainer" else ("Admin" if is_admin else "Umamusume"))
    try:
        booking = create_booking(
            booking_type=payload.booking_type,
            creator_id=payload.user_id,
            creator_name=creator_name,
            stage_key=payload.stage_key,
            local_date=payload.date,
            local_time=payload.time,
            visibility=payload.visibility,
            invited_ids=invited_ids,
            settings=payload.settings,
            is_admin=is_admin,
        )
        await _sync_booking_announcement(booking["booking_id"])
        return get_booking(booking["booking_id"]) or booking
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/room-bookings/{booking_id}/update")
async def api_update_room_booking(booking_id: str, request: Request, payload: RoomBookingUpdatePayload):
    """Let the creator (or an admin) change time, stage and settings before the room is created."""
    _verify_room_booking_proxy(request, await request.body())
    if not str(payload.user_id).isdigit():
        raise HTTPException(status_code=403, detail="ไม่พบผู้ใช้")
    is_admin = await _is_admin(payload.user_id)
    booking = get_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="ไม่พบห้องที่เลือก")
    if not is_admin and str(booking["creator_id"]) != str(payload.user_id):
        raise HTTPException(status_code=403, detail="เฉพาะผู้สร้างห้องเท่านั้นที่แก้ไขได้")
    invited_ids = _validate_booking_payload(booking["booking_type"], payload.stage_key, payload.settings, payload.invited_ids)
    try:
        updated = update_booking(
            booking_id,
            editor_id=payload.user_id,
            stage_key=payload.stage_key,
            local_date=payload.date,
            local_time=payload.time,
            visibility=payload.visibility,
            invited_ids=invited_ids,
            settings=payload.settings,
            is_admin=is_admin,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _sync_booking_announcement(booking_id)
    return get_booking(booking_id) or updated


@app.post("/room-bookings/{booking_id}/cancel")
async def api_cancel_room_booking(booking_id: str, request: Request, payload: RoomBookingJoinPayload):
    """Creator (or admin) cancels a booking before its Discord room is created."""
    _verify_room_booking_proxy(request, await request.body())
    if not str(payload.user_id).isdigit():
        raise HTTPException(status_code=403, detail="ไม่พบผู้ใช้")
    is_admin = await _is_admin(payload.user_id)
    try:
        cancelled = cancel_booking(booking_id, editor_id=payload.user_id, is_admin=is_admin)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _sync_booking_announcement(booking_id)
    return cancelled


@app.post("/room-bookings/{booking_id}/withdraw")
async def api_withdraw_room_booking(booking_id: str, request: Request, payload: RoomBookingJoinPayload):
    """A signed-up player removes their name before the room opens."""
    _verify_room_booking_proxy(request, await request.body())
    if not str(payload.user_id).isdigit():
        raise HTTPException(status_code=403, detail="ไม่พบผู้ใช้")
    try:
        updated = withdraw_from_booking(booking_id, payload.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _sync_booking_announcement(booking_id)
    return updated


@app.post("/room-bookings/{booking_id}/join")
async def api_join_room_booking(booking_id: str, request: Request, payload: RoomBookingJoinPayload):
    _verify_room_booking_proxy(request, await request.body())
    if not str(payload.user_id).isdigit():
        raise HTTPException(status_code=403, detail="ไม่พบผู้ใช้")
    is_admin = await _is_admin(payload.user_id)
    role = get_account_role(payload.user_id)
    # Booked rooms are open to everyone (Umamusume, Trainer, Admin, accounts without a role).
    player = get_player_summary(payload.user_id) or {}
    display_name = (
        player.get("name")
        or ((get_profile_preset(payload.user_id, "trainer") or {}).get("name") if role == "trainer" else None)
        or payload.username.strip()
        or str(payload.user_id)
    )
    try:
        booking = get_booking(booking_id)
        if not booking:
            raise ValueError("ไม่พบห้องที่เลือก")
        if any(str(member["user_id"]) == str(payload.user_id) for member in booking.get("members", [])):
            return booking
        if booking["status"] == "open" and booking.get("thread_id") is None:
            raise ValueError("ห้องยังไม่พร้อมรับสมาชิก")
        # Signing up only reserves a spot and pings the player; they enter the
        # race themselves from the lobby in the Discord thread.
        updated = register_for_booking(booking_id, payload.user_id, display_name, is_admin=is_admin)
        await _sync_booking_announcement(booking_id)
        if booking["status"] == "open" and booking.get("thread_id"):
            bot = bot_instance.bot
            if bot and bot.is_ready():
                thread = bot.get_channel(int(booking["thread_id"]))
                if thread is None:
                    thread = await bot.fetch_channel(int(booking["thread_id"]))
                if booking["visibility"] == "private":
                    try:
                        await thread.add_user(discord.Object(id=int(payload.user_id)))
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                await thread.send(
                    f"<@{payload.user_id}> ลงชื่อเข้าร่วมแล้ว กดเข้าร่วมใน Lobby เพื่อเข้าสนาม",
                    allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                )
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _deliver_room_booking(booking: dict):
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        raise RuntimeError("Discord bot is not ready")

    from utils.game.manager import games
    from utils.race.race_weather import WEATHER_RULE
    from views.create_game_view import build_lobby_message_payload

    marker = f"[RB:{booking['booking_id']}]"
    parent = None
    existing_thread = None
    if booking.get("thread_id"):
        try:
            existing_thread = bot.get_channel(int(booking["thread_id"])) or await bot.fetch_channel(int(booking["thread_id"]))
            parent_id = int(booking.get("parent_channel_id") or 0)
            parent = bot.get_channel(parent_id) or await bot.fetch_channel(parent_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError):
            existing_thread = None
            parent = None
    for candidate_id in RACE_ROOM_CHANNEL_IDS:
        if existing_thread is not None:
            break
        candidate = bot.get_channel(candidate_id)
        if candidate is None:
            try:
                candidate = await bot.fetch_channel(candidate_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                continue
        match = next((thread for thread in getattr(candidate, "threads", []) if marker in thread.name), None)
        if match is None and booking.get("status") == "creating":
            try:
                async for archived_thread in candidate.archived_threads(limit=100):
                    if marker in archived_thread.name:
                        match = archived_thread
                        break
            except (discord.Forbidden, discord.HTTPException, AttributeError):
                match = None
        if match is not None:
            parent, existing_thread = candidate, match
            break
    if parent is None:
        usage = {channel_id: 0 for channel_id in RACE_ROOM_CHANNEL_IDS}
        for room in list_bookings(include_past=True):
            parent_id = room.get("parent_channel_id")
            if parent_id and int(parent_id) in usage and room.get("status") == "open":
                usage[int(parent_id)] += 1
        for channel_id in RACE_ROOM_CHANNEL_IDS:
            if get_game(channel_id) is not None:
                usage[channel_id] += 1
        ordered_channels = sorted(RACE_ROOM_CHANNEL_IDS, key=lambda value: usage[value])
        for candidate_id in ordered_channels:
            candidate = bot.get_channel(candidate_id)
            if candidate is None:
                try:
                    candidate = await bot.fetch_channel(candidate_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    continue
            if booking["visibility"] == "private" and isinstance(candidate, discord.ForumChannel):
                continue
            parent = candidate
            break
        if parent is None:
            raise RuntimeError("No accessible race channel supports this room visibility")
    parent_id = int(parent.id)
    title = "Practice" if booking["booking_type"] == "practice" else ("Debut" if booking["booking_type"] == "debut" else f"Legend {booking['settings'].get('legend_key', '')}")
    if booking["booking_type"] == "legend":
        title = MOB_PRESETS.get(booking["settings"].get("legend_key"), {}).get("name", title)
    stage_name = RACE_PRESET[booking["stage_key"]]["name"]
    thread_prefix = f"{booking['creator_name']} {stage_name} {title}"[:82].rstrip()
    thread_name = f"{thread_prefix} {marker}"
    if existing_thread is None:
        is_private = booking["visibility"] == "private"
        if isinstance(parent, discord.ForumChannel):
            if is_private:
                raise RuntimeError("Private scheduled rooms require a text channel")
            created_post = await parent.create_thread(
                name=thread_name,
                content=f"Race room for {title} at {booking['starts_at']}",
                auto_archive_duration=10080,
                reason=f"Scheduled room booking {booking['booking_id']}",
            )
            existing_thread = created_post.thread
        else:
            existing_thread = await parent.create_thread(
                name=thread_name,
                type=discord.ChannelType.private_thread if is_private else discord.ChannelType.public_thread,
                invitable=False if is_private else True,
                auto_archive_duration=10080,
            )
    thread = existing_thread
    if getattr(thread, "archived", False):
        await thread.edit(archived=False)
    room_id = int(thread.id)
    save_booking_thread(booking["booking_id"], str(room_id), str(parent_id), str(parent.guild.id))
    if get_game(room_id) is None:
        is_legend = booking["booking_type"] == "legend"
        if not create_game(room_id, booking["stage_key"], int(booking["creator_id"]), is_legend=is_legend):
            raise RuntimeError("Could not initialize the race room")
        game = get_game(room_id)
        game["booking_type"] = booking["booking_type"]
        game["booking_id"] = booking["booking_id"]
        game["booking_starts_at"] = booking["starts_at"]
        game["room_parent_channel_id"] = parent_id
        game["legend_key"] = booking["settings"].get("legend_key")
        if booking["booking_type"] == "legend":
            game["record_type"] = booking["settings"].get("record_type", "official")
        else:
            game["record_type"] = "official" if booking["booking_type"] == "debut" else "practice"
        set_game_rule(room_id, WEATHER_RULE, booking["settings"].get("weather", "none"))
        if booking["settings"].get("fast_mode"):
            game["mob_render_mode"] = "compact"
        if booking["booking_type"] == "practice" and booking["settings"].get("record_type") in {"official", "practice"}:
            game["record_type"] = booking["settings"]["record_type"]
        if booking["booking_type"] == "legend":
            for player_id, player in list(game["players"].items()):
                if player.get("is_mob"):
                    del game["players"][player_id]
            add_mob_from_preset(room_id, booking["settings"]["legend_key"], int(booking["settings"].get("legend_level", 1)))
        for mob in booking["settings"].get("mobs", []):
            add_mob_from_preset(room_id, mob["key"], int(mob.get("level", 1)))
        if booking["booking_type"] == "debut":
            for player in game["players"].values():
                if not player.get("is_mob"):
                    continue
                preset = MOB_PRESETS.get(player.get("mob_preset_key"))
                if preset:
                    player["race_profile"] = apply_mob_level(copy.deepcopy(preset["race_profile"]), 2)
                    player["mob_level"] = 2
                    player["ai_level"] = 2
        # Signups are only pinged when the room opens; they enter from the lobby.
        # A restored room re-adds just the players who had already entered it.
        entrant_ids = list_booking_entrant_ids(booking["booking_id"]) if booking.get("status") == "open" else set()
        for member in booking.get("members", []):
            member_id = str(member["user_id"])
            if member_id not in entrant_ids:
                continue
            avatar = get_player_summary(member_id) or {}
            add_player(
                room_id, int(member_id), member["username"], avatar.get("image_url", ""), "Pace",
                is_admin=await _is_admin(member_id),
            )

    if booking["visibility"] == "private":
        member_ids = [str(member["user_id"]) for member in booking.get("members", [])]
        for user_id in dict.fromkeys([booking["creator_id"], *booking["invited_ids"], *member_ids]):
            member = parent.guild.get_member(int(user_id))
            if member is None:
                try:
                    member = await parent.guild.fetch_member(int(user_id))
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    continue
            try:
                await thread.add_user(member)
            except (discord.Forbidden, discord.HTTPException):
                continue

    if booking.get("status") == "open":
        await thread.send("ห้องถูกกู้คืนหลังบอตเริ่มทำงานใหม่ รายชื่อผู้ลงทะเบียนถูกโหลดกลับแล้ว")
    else:
        mention_ids = [
            booking["creator_id"],
            *(str(member["user_id"]) for member in booking.get("members", [])),
            *booking.get("invited_ids", []),
        ]
        mentions = [f"<@{user_id}>" for user_id in mention_ids]
        await thread.send(
            content=(
                f"ห้อง {title} พร้อมเปิดแล้ว {', '.join(dict.fromkeys(mentions))}\n"
                "กดเข้าร่วมใน Lobby ด้านล่างเพื่อเข้าสนาม"
            ),
            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
        )
    embed, file = build_lobby_message_payload(room_id)
    if file:
        await thread.send(file=file, view=LobbyView(room_id))
    else:
        await thread.send(embed=embed, view=LobbyView(room_id))
    mark_booking_open(booking["booking_id"], str(thread.id), str(parent_id), str(parent.guild.id))


async def _room_booking_worker():
    while True:
        try:
            retry_failed_bookings()
            for booking in claim_due_bookings():
                try:
                    bot = bot_instance.bot
                    if bot is None or not bot.is_ready():
                        release_booking_claim(booking["booking_id"])
                        continue
                    future = asyncio.run_coroutine_threadsafe(_deliver_room_booking(booking), bot.loop)
                    await asyncio.wrap_future(future)
                except Exception as exc:
                    mark_booking_failed(booking["booking_id"], str(exc))
                    print(f"[room-booking] Could not open {booking['booking_id']}: {exc}", flush=True)
            bot = bot_instance.bot
            if bot is not None and bot.is_ready():
                from utils.game.manager import get_game

                for booking in list_open_bookings():
                    if not booking.get("thread_id"):
                        continue
                    if has_completed_race_for_room(booking["thread_id"]):
                        from utils.room_bookings import mark_bookings_completed_for_thread

                        mark_bookings_completed_for_thread(booking["thread_id"])
                        continue
                    if get_game(int(booking["thread_id"])) is not None:
                        continue
                    if not claim_open_booking_for_restore(booking["booking_id"]):
                        continue
                    try:
                        future = asyncio.run_coroutine_threadsafe(_deliver_room_booking(booking), bot.loop)
                        await asyncio.wrap_future(future)
                    except Exception as exc:
                        mark_booking_failed(booking["booking_id"], str(exc))
                        print(f"[room-booking] Could not restore {booking['booking_id']}: {exc}", flush=True)
        except Exception as exc:
            print(f"[room-booking] Worker error: {exc}", flush=True)
        await asyncio.sleep(60)


async def _registration_report_worker():
    while True:
        delete_expired_pending_race_registrations()
        await flush_pending_race_registration_forum_posts()
        await flush_due_registration_reports()
        try:
            race_web_manager.sweep_stale_rooms()
        except Exception as exc:
            print(f"[race-web] Stale room sweep failed: {exc}", flush=True)
        try:
            await asyncio.to_thread(trim_memory)
        except Exception as exc:
            print(f"[memory] Trim failed: {exc}", flush=True)
        await asyncio.sleep(60)


@app.on_event("startup")
async def api_startup():
    init_db()
    init_room_booking_tables()
    ensure_upload_dirs()
    migrate_embedded_preset_profile_images()
    asyncio.create_task(_registration_report_worker())
    asyncio.create_task(_room_booking_worker())


def _save_profile_image(file_bytes: bytes, output_path: Path) -> None:
    """Validate, resize, and persist one avatar as a compact WebP image."""
    try:
        source_image = open_upload_image(file_bytes, PROFILE_IMAGE_SIZE)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Invalid image file") from exc

    fitted_image = ImageOps.fit(
        source_image.convert("RGBA"),
        PROFILE_IMAGE_SIZE,
        method=Image.Resampling.LANCZOS,
    )
    fitted_image.save(output_path, format="WEBP", quality=90, method=6)


def migrate_embedded_preset_profile_images() -> None:
    """One-time-safe migration for legacy data:image preset avatars.

    Older clients stored cropped Trainer/NPC images in SQLite as Base64.  Those
    values made the public character-summary response grow with every image.
    Convert only valid, bounded legacy values and leave malformed rows alone.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT user_id, profile_type, image_url
            FROM profile_presets
            WHERE LTRIM(image_url) LIKE 'data:image/%'
            """
        ).fetchall()
        max_base64_chars = ((MAX_PROFILE_IMAGE_BYTES + 1) * 4) // 3

        for row in rows:
            raw_data_url = str(row["image_url"] or "").strip()
            try:
                header, encoded_image = raw_data_url.split(",", 1)
                if ";base64" not in header.lower() or len(encoded_image) > max_base64_chars:
                    continue
                image_bytes = base64.b64decode(encoded_image, validate=True)
                if not image_bytes or len(image_bytes) > MAX_PROFILE_IMAGE_BYTES:
                    continue
                profile_type = normalize_profile_preset_type(row["profile_type"])
                user_id = sanitize_numeric_user_id(row["user_id"])
                updated_at = int(time.time())
                output_path = get_profile_uploads_dir() / f"{user_id}-{profile_type}.webp"
                _save_profile_image(image_bytes, output_path)
                conn.execute(
                    """
                    UPDATE profile_presets
                    SET image_url = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ? AND profile_type = ?
                    """,
                    (
                        build_profile_preset_image_relative_url(user_id, profile_type, updated_at),
                        user_id,
                        profile_type,
                    ),
                )
            except (ValueError, UnicodeError, base64.binascii.Error):
                continue
        conn.commit()
    finally:
        conn.close()

@app.get("/player/{user_id}")
def api_get_player(user_id: str, username: str = "Unknown"):
    player = get_player(user_id)

    if not player:
        ensure_player(user_id, username)
        player = get_player(user_id)

    return player


async def _run_title_task(user_id: str, task) -> tuple[bool, str]:
    """Run a title role coroutine on the bot loop. Returns (done, warning)."""
    bot = bot_instance.bot
    if bot is None or not bot.is_ready() or not user_id.isdigit():
        return False, "บอต Discord ยังไม่พร้อม"
    guild_env = os.getenv("DISCORD_GUILD_ID", "")

    async def run_in_guilds() -> bool:
        guilds = [bot.get_guild(int(guild_env))] if guild_env.isdigit() else list(bot.guilds)
        done = False
        for guild in guilds:
            if guild is not None:
                done = await task(guild, user_id) or done
        return done

    try:
        done = await asyncio.wait_for(
            asyncio.wrap_future(asyncio.run_coroutine_threadsafe(run_in_guilds(), bot.loop)),
            timeout=15,
        )
    except discord.Forbidden:
        return False, PERMISSION_HINT
    except (asyncio.TimeoutError, discord.HTTPException):
        return False, "ติดต่อ Discord ไม่สำเร็จ"
    return done, "" if done else "ไม่พบผู้เล่นใน Discord server"


def _title_state(user_id: str) -> dict:
    active_id = get_active_title_id(user_id)
    return {
        "active_title_id": active_id,
        "titles": [
            {"id": title_id, "name": TITLES[title_id]["name"], "color": f"#{TITLES[title_id]['color']:06x}"}
            for title_id in owned_title_ids(user_id)
        ],
    }


@app.get("/player/{user_id}/titles")
async def api_get_player_titles(user_id: str):
    await _run_title_task(user_id, import_member_titles)
    return _title_state(user_id)


@app.post("/titles/active")
async def api_set_active_title(request: Request):
    """Signed by the web app proxy, which takes user_id from the login session."""
    body = await request.body()
    _verify_room_booking_proxy(request, body)
    try:
        payload = json.loads(body)
        user_id = str(payload["user_id"])
        title_id = payload["title_id"]
        if not user_id.isdigit() or not (title_id is None or isinstance(title_id, str)):
            raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail="Invalid request") from exc

    await _run_title_task(user_id, import_member_titles)
    try:
        set_active_title(user_id, title_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    synced, warning = await _run_title_task(user_id, sync_member_title_role)
    return {**_title_state(user_id), "discord_synced": synced, "warning": warning}


@app.get("/player/{user_id}/basic-profile")
def api_get_character_basic_profile(user_id: str, profile_type: str = "trainee"):
    if profile_type not in {"trainee", "trainer", "npc"}:
        raise HTTPException(status_code=400, detail="Choose a valid profile type")
    return {"profile": get_character_basic_profile(user_id, profile_type)}


class CharacterBasicProfilePayload(BaseModel):
    self_intro: str = ""
    name_th: str = ""
    name_en: str = ""
    division: str = ""
    age: int | None = None
    birthday_day: int | None = None
    birthday_month: int | None = None
    height_cm: int | None = None
    dorm: str = ""
    likes: str = ""
    dislikes: str = ""
    personality: str = ""
    biography: str = ""
    additional: str = ""
    word_counts: dict[str, int] | None = None


@app.put("/player/{user_id}/basic-profile")
def api_save_character_basic_profile(user_id: str, payload: CharacterBasicProfilePayload, profile_type: str = "trainee"):
    if profile_type not in {"trainee", "trainer", "npc"}:
        raise HTTPException(status_code=400, detail="Choose a valid profile type")
    profile = payload.dict()
    word_counts = payload.word_counts or {}
    for field, limit in (("self_intro", 100),):
        profile[field] = str(profile[field] or "").strip()
        if len(profile[field]) > limit:
            raise HTTPException(status_code=400, detail=f"{field} must be {limit} characters or fewer")
    for field in ("likes", "dislikes"):
        profile[field] = str(profile[field] or "").strip()
        word_count = word_counts.get(field, len(profile[field].split()))
        if word_count < 0 or word_count > 60:
            raise HTTPException(status_code=400, detail=f"{field} must be 60 words or fewer")
    for field, limit in (("personality", 200), ("biography", 800), ("additional", 200)):
        profile[field] = str(profile[field] or "").strip()
        word_count = word_counts.get(field, len(profile[field].split()))
        if word_count < 0 or word_count > limit:
            raise HTTPException(status_code=400, detail=f"{field} must be {limit} words or fewer")

    profile["name_th"] = profile["name_th"].strip()
    profile["name_en"] = profile["name_en"].strip()
    profile["division"] = profile["division"].strip()
    profile["dorm"] = profile["dorm"].strip()
    if not profile["name_th"] or not profile["name_en"]:
        raise HTTPException(status_code=400, detail="Thai and English names are required")
    if profile_type == "trainee":
        if profile["division"] not in {"Junior Division", "Senior Division"}:
            raise HTTPException(status_code=400, detail="Choose a valid division")
        if profile["dorm"] not in {"Ritto", "Miho"}:
            raise HTTPException(status_code=400, detail="Choose a valid dorm")
    if profile["age"] is not None and not 1 <= profile["age"] <= 150:
        raise HTTPException(status_code=400, detail="Age must be between 1 and 150")
    if profile["birthday_month"] not in range(1, 13) or profile["birthday_day"] not in range(1, 32):
        raise HTTPException(status_code=400, detail="Choose a valid birthday")
    if profile["birthday_month"] in {4, 6, 9, 11} and profile["birthday_day"] > 30:
        raise HTTPException(status_code=400, detail="Choose a valid birthday")
    if profile["birthday_month"] == 2 and profile["birthday_day"] > 29:
        raise HTTPException(status_code=400, detail="Choose a valid birthday")
    if profile["height_cm"] is None or not 1 <= profile["height_cm"] <= 300:
        raise HTTPException(status_code=400, detail="Height must be between 1 and 300 cm")

    save_character_basic_profile(user_id, profile_type, profile)
    return {"success": True, "profile": get_character_basic_profile(user_id, profile_type)}


@app.get("/player/{user_id}/race-history")
async def api_get_player_race_history(
    request: Request,
    user_id: str,
    record_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    viewer_id: str = "",
):
    viewer, is_admin = await _race_history_viewer(request, viewer_id)
    return {
        "races": get_participant_history(
            column="uma_id", value=user_id, record_type=record_type, limit=limit, offset=offset,
            viewer_id=viewer, is_admin=is_admin,
        )
    }


@app.get("/trainer/{user_id}/race-history")
async def api_get_trainer_race_history(
    request: Request,
    user_id: str,
    record_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    viewer_id: str = "",
):
    viewer, is_admin = await _race_history_viewer(request, viewer_id)
    return {
        "races": get_participant_history(
            column="trainer_id", value=user_id, record_type=record_type, limit=limit, offset=offset,
            viewer_id=viewer, is_admin=is_admin,
        )
    }


class AccountRolePayload(BaseModel):
    user_id: str
    username: str
    role: str


@app.get("/account/{user_id}/role")
def api_get_account_role(user_id: str):
    return {"role": get_account_role(user_id)}


@app.post("/account/role")
def api_select_account_role(payload: AccountRolePayload):
    try:
        role = select_account_role(payload.user_id, payload.username, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "role": role,
        "player": get_player(payload.user_id) if role == "trainee" else None,
    }


@app.get("/api/players/summary")
def api_get_players_summary():
    return {"players": [*list_player_summaries(), *list_uploaded_profile_summaries()]}


class ProfilePresetPayload(BaseModel):
    user_id: str
    profile_type: str
    name: str
    image_url: str = ""


@app.get("/profiles/preset/{user_id}")
def api_get_profile_preset(user_id: str, profile_type: str | None = None):
    selected_type = profile_type or get_account_role(user_id) or "trainee"
    if selected_type not in {"trainee", "trainer", "npc"}:
        raise HTTPException(status_code=400, detail="Choose a valid profile type")

    if selected_type == "trainee":
        player = get_player(user_id)
        if player is None:
            return {"profile": None}
        profile = {
            "user_id": str(user_id),
            "profile_type": "trainee",
            "name": player.get("username") or "Trainee",
            "image_url": player.get("profile_image_url") or "",
        }
    else:
        profile = get_profile_preset(user_id, selected_type)

    return {"profile": profile}


@app.post("/profiles/preset")
def api_save_profile_preset(payload: ProfilePresetPayload):
    if str(payload.image_url or "").lstrip().lower().startswith("data:"):
        raise HTTPException(
            status_code=400,
            detail="Embedded images are not supported; upload through /profiles/preset-image",
        )
    try:
        save_profile_preset(payload.user_id, payload.profile_type, payload.name, payload.image_url)
        return {"success": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/profiles/preset-image")
async def api_upload_preset_profile_image(
    user_id: str = Form(...),
    profile_type: str = Form(...),
    file: UploadFile = File(...),
):
    """Upload a Trainer/NPC avatar and store only its WebP URL in SQLite."""
    try:
        safe_user_id = sanitize_numeric_user_id(user_id)
        safe_profile_type = normalize_profile_preset_type(profile_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    content_type = (file.content_type or "").lower().strip()
    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported image type")

    raw_bytes = await file.read(MAX_PROFILE_IMAGE_BYTES + 1)
    await file.close()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty upload")
    if len(raw_bytes) > MAX_PROFILE_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="File too large")

    updated_at = int(time.time())
    output_path = get_profile_uploads_dir() / f"{safe_user_id}-{safe_profile_type}.webp"
    try:
        _save_profile_image(raw_bytes, output_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    image_url = build_profile_preset_image_relative_url(
        safe_user_id, safe_profile_type, updated_at
    )
    set_profile_preset_image(safe_user_id, safe_profile_type, image_url)
    return {
        "ok": True,
        "user_id": safe_user_id,
        "profile_type": safe_profile_type,
        "image_url": resolve_public_url(image_url),
    }


@app.get("/api/players/{user_id}/summary")
def api_get_player_summary(user_id: str):
    player = get_player_summary(user_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return player


@app.post("/player/{user_id}/profile-image")
async def api_upload_profile_image(user_id: str, file: UploadFile = File(...)):
    try:
        safe_user_id = sanitize_numeric_user_id(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    player = get_player(safe_user_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    content_type = (file.content_type or "").lower().strip()
    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported image type")

    raw_bytes = await file.read(MAX_PROFILE_IMAGE_BYTES + 1)
    await file.close()

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty upload")
    if len(raw_bytes) > MAX_PROFILE_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="File too large")

    try:
        source_image = open_upload_image(raw_bytes, PROFILE_IMAGE_SIZE)
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Invalid image file") from exc

    fitted_image = ImageOps.fit(
        source_image.convert("RGBA"),
        PROFILE_IMAGE_SIZE,
        method=Image.Resampling.LANCZOS,
    )

    output_path = get_profile_uploads_dir() / f"{safe_user_id}.webp"
    fitted_image.save(output_path, format="WEBP", quality=90, method=6)

    updated_at = int(time.time())
    relative_url = build_profile_image_relative_url(safe_user_id, updated_at)
    set_player_profile_image(safe_user_id, relative_url, updated_at)

    return {
        "ok": True,
        "user_id": safe_user_id,
        "profile_image_url": resolve_public_url(relative_url),
        "profile_image_updated_at": updated_at,
    }

class UpdateStatsPayload(BaseModel):
    user_id: str
    speed: int
    stamina: int
    power: int
    gut: int
    wit: int
    stats_point: int

@app.post("/player/stats/update")
def update_player_stats(payload: UpdateStatsPayload):
    try:
        player = update_player_stat_pool(
            payload.user_id,
            stats={
                "speed": payload.speed,
                "stamina": payload.stamina,
                "power": payload.power,
                "gut": payload.gut,
                "wit": payload.wit,
            },
            stats_point=payload.stats_point,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"success": True, "message": "Stats updated successfully", "player": player}

@app.get("/game-config")
def api_game_config():
    return {
        "auto_turn_skip_cooldown_seconds": AUTO_TURN_SKIP_COOLDOWN_SECONDS,
        "max_core_stat": MAX_CORE_STAT,
        "max_aptitude_level": MAX_APTITUDE_LEVEL,
        "stamina_penalty_base_percent": STAMINA_PENALTY_BASE_PERCENT,
        "stamina_penalty_guts_reduction": STAMINA_PENALTY_GUTS_REDUCTION,
    }


@app.post("/internal/admin-data")
async def admin_data(request: Request):
    import sqlite3
    import tempfile
    from contextlib import closing
    from utils.storage.database import DB_PATH

    secret = os.getenv("ADMIN_DATA_SECRET", "")
    guild_id = os.getenv("DISCORD_GUILD_ID", "")
    role_id = os.getenv("ADMIN_ROLE_ID", "")
    if not secret or not guild_id.isdigit() or role_id not in {"1526245809459298417", "1494752623683834038"}:
        raise HTTPException(503, "Admin data service is not configured")
    body = await request.body()
    if len(body) > 1024 * 1024:
        raise HTTPException(413, "Request too large")
    timestamp = request.headers.get("x-admin-timestamp", "")
    signature = request.headers.get("x-admin-signature", "")
    try:
        valid_time = abs(time.time() - int(timestamp)) <= 30
    except ValueError:
        valid_time = False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not valid_time or not hmac.compare_digest(signature, expected):
        raise HTTPException(403, "Invalid authorization")
    try:
        data = json.loads(body)
        user_id = str(data["user_id"])
        if not user_id.isdigit():
            raise ValueError("Invalid user")
    except (ValueError, TypeError, KeyError):
        raise HTTPException(400, "Invalid request")
    bot = bot_instance.bot
    if bot is None or not bot.is_ready():
        raise HTTPException(503, "Discord bot is not ready")
    async def check_role():
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return False
        try:
            member = await guild.fetch_member(int(user_id))
        except discord.NotFound:
            return False
        return any(str(role.id) == role_id for role in member.roles)
    try:
        authorized = await asyncio.wait_for(asyncio.wrap_future(asyncio.run_coroutine_threadsafe(check_role(), bot.loop)), timeout=10)
    except (discord.HTTPException, asyncio.TimeoutError):
        raise HTTPException(503, "Discord role check unavailable")
    if not authorized:
        raise HTTPException(403, "Admin role required")
    def q(name):
        return '"' + name.replace('"', '""') + '"'
    try:
        with closing(sqlite3.connect(f"{Path(DB_PATH).resolve().as_uri()}?mode=rw", uri=True, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            operation = data.get("operation")
            if operation == "check":
                return {"ok": True}
            if operation == "export":
                # SQLite backup takes a consistent snapshot, including WAL data.
                with tempfile.TemporaryDirectory() as temp_dir:
                    snapshot_path = Path(temp_dir) / "snapshot.sqlite3"
                    with closing(sqlite3.connect(snapshot_path)) as snapshot:
                        db.backup(snapshot)
                        snapshot.execute("PRAGMA journal_mode=DELETE")
                    content = snapshot_path.read_bytes()
                return Response(content, media_type="application/vnd.sqlite3", headers={"Cache-Control": "no-store"})
            if operation == "tables":
                names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                return {"tables": [{"name": n, "count": db.execute("SELECT COUNT(*) FROM " + q(n)).fetchone()[0]} for n in names]}
            table = data.get("table", "")
            if not isinstance(table, str) or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=? AND name NOT LIKE 'sqlite_%'", (table,)).fetchone():
                raise ValueError("Table not found")
            columns = [dict(r) for r in db.execute("PRAGMA table_info(" + q(table) + ")")]
            names = [c["name"] for c in columns]
            if operation == "rows":
                term = str(data.get("query", ""))[:200]
                where = ' WHERE ' + ' OR '.join('CAST(' + q(n) + ' AS TEXT) LIKE ?' for n in names) if term else ''
                params = ['%' + term + '%'] * len(names) if term else []
                count = db.execute('SELECT COUNT(*) FROM ' + q(table) + where, params).fetchone()[0]
                page = max(1, min(int(data.get('page', 1)), 100000))
                rows = db.execute('SELECT * FROM ' + q(table) + where + ' LIMIT 50 OFFSET ?', params + [(page - 1) * 50]).fetchall()
                def json_value(value):
                    if isinstance(value, bytes):
                        return {"binary_bytes": len(value)}
                    # JavaScript cannot represent Discord snowflakes exactly as numbers.
                    if isinstance(value, int) and abs(value) > 2**53 - 1:
                        return str(value)
                    return value
                return {"columns": columns, "rows": [{k: json_value(v) for k, v in dict(row).items()} for row in rows], "total": count, "page": page}
            if operation == "update":
                original, changes = data.get('original'), data.get('changes')
                if not isinstance(original, dict) or not isinstance(changes, dict) or not changes or set(original) != set(names) or not set(changes) <= set(names) or not any(c['pk'] for c in columns):
                    raise ValueError("Invalid update")
                if any(isinstance(v, (dict, list)) for v in list(original.values()) + list(changes.values())):
                    raise ValueError("Binary data is not editable")
                sql = 'UPDATE ' + q(table) + ' SET ' + ', '.join(q(n) + ' = ?' for n in changes) + ' WHERE ' + ' AND '.join(q(n) + ' IS ?' for n in names)
                result = db.execute(sql, list(changes.values()) + [original[n] for n in names])
                if result.rowcount != 1:
                    raise ValueError("Data changed; refresh before saving")
                return {"ok": True}
            raise ValueError("Invalid operation")
    except (ValueError, TypeError, sqlite3.Error, OSError) as exc:
        raise HTTPException(400, str(exc))


@app.post("/internal/trainer-aptitudes")
async def api_update_trainer_aptitudes(request: Request):
    return await _update_trainer_profile_values(request, "aptitudes", update_trainer_aptitudes)


@app.post("/internal/trainer-stats")
async def api_update_trainer_stats(request: Request):
    return await _update_trainer_profile_values(request, "stats", update_trainer_stats)


async def _update_trainer_profile_values(request: Request, field: str, update_values):
    secret = os.getenv("APTITUDE_SYNC_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="บริการบอตยังไม่ได้ตั้งค่า APTITUDE_SYNC_SECRET")
    body = await request.body()
    timestamp = request.headers.get("x-aptitude-timestamp", "")
    signature = request.headers.get("x-aptitude-signature", "")
    try:
        valid_time = abs(time.time() - int(timestamp)) <= 60
    except ValueError:
        valid_time = False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not valid_time or not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid authorization")
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get("user_id"), str) or not isinstance(payload.get(field), dict):
            raise ValueError("Invalid payload")
        player = update_values(payload["user_id"], payload[field])
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"player": player}


@app.get("/mailbox/{user_id}")
def get_mailbox(user_id: str, profile_type: str = "trainee"):
    delete_expired_pending_race_registrations()
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        DELETE FROM mailbox
        WHERE is_read = 1
          AND created_at <= datetime('now', '-7 days')
    """)

    # A request can have been resolved by another browser/session before its
    # action mail was marked read. Archive those stale actions on load so they
    # cannot remain in the List or be answered a second time.
    cur.execute("""
        UPDATE mailbox
        SET is_read = 1
        WHERE is_read = 0
          AND (
            (action_type = 'race_registration_trainer' AND EXISTS (
                SELECT 1 FROM race_registrations
                WHERE race_registrations.id = mailbox.action_id
                  AND race_registrations.status <> 'trainer_pending'
            ))
            OR
            (action_type = 'race_registration_trainee' AND EXISTS (
                SELECT 1 FROM race_registrations
                WHERE race_registrations.id = mailbox.action_id
                  AND race_registrations.status <> 'trainee_pending'
            ))
          )
    """)

    cur.execute("""
        SELECT id, title, message, reward_type, reward_amount, is_read, created_at, invitation_id, action_type, action_id
        FROM mailbox
        WHERE CAST(user_id AS TEXT) = ? AND profile_type = ?
        ORDER BY id DESC
    """, (str(user_id), profile_type))

    rows = cur.fetchall()
    conn.commit()
    conn.close()

    return [
        {
            "id": row[0],
            "title": row[1],
            "message": row[2],
            "reward_type": row[3],
            "reward_amount": row[4],
            "is_read": bool(row[5]),
            "created_at": row[6],
            "invitation_id": row[7],
            "action_type": row[8],
            "action_id": row[9],
        }
        for row in rows
    ]


class TeamInvitePayload(BaseModel):
    trainer_user_id: str
    trainee_user_id: str


class TeamNamePayload(BaseModel):
    name: str = ""


class TeamInviteResponsePayload(BaseModel):
    trainee_user_id: str
    accepted: bool


class RaceRegistrationRequestPayload(BaseModel):
    actor_user_id: str
    trainee_user_id: str | None = None


class RaceRegistrationDecisionPayload(BaseModel):
    actor_user_id: str
    accepted: bool
    availability: str | None = None
    mail_id: int | None = None


def _registration_event(race_id: str) -> dict:
    event = next((item for item in get_race_calendar() if item.get("id") == race_id and item.get("kind") == "race"), None)
    if not event:
        raise HTTPException(status_code=404, detail="ไม่พบรายการแข่งขัน")
    return event


@app.get("/race-registrations/race/{race_id}")
def api_race_registration_roster(race_id: str):
    event = _registration_event(race_id)
    roster = list_race_registration_roster(race_id)
    window = race_registration_window(event["date"], event["time"])
    return {
        "event": event,
        "window": {
            "opens_at": window["opens_at"].isoformat(),
            "closes_at": window["closes_at"].isoformat(),
            "is_open": window["is_open"],
        },
        "entries": roster[:18],
        "waitlist": roster[18:],
        "capacity": 18,
    }


@app.get("/race-registrations/{registration_id}")
def api_race_registration_detail(registration_id: int):
    delete_expired_pending_race_registrations()
    registration = get_race_registration(registration_id)
    if not registration:
        raise HTTPException(status_code=404, detail="ไม่พบคำขอลงทะเบียน")
    return registration


@app.post("/race-registrations/{race_id}/request")
def api_create_race_registration(race_id: str, payload: RaceRegistrationRequestPayload):
    delete_expired_pending_race_registrations()
    role = get_account_role(payload.actor_user_id)
    trainee_user_id = payload.trainee_user_id or payload.actor_user_id
    try:
        return create_race_registration_request(_registration_event(race_id), payload.actor_user_id, role or "", trainee_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/race-registrations/{registration_id}/respond")
async def api_respond_race_registration(registration_id: int, payload: RaceRegistrationDecisionPayload):
    delete_expired_pending_race_registrations()
    role = get_account_role(payload.actor_user_id)
    try:
        registration = respond_to_race_registration(
            registration_id, payload.actor_user_id, role or "", payload.accepted, payload.availability,
        )
        if payload.mail_id:
            mark_mail_read(payload.mail_id)
    except ValueError as exc:
        # Treat a retry on an already-resolved mail as successful cleanup. This
        # covers mails produced before automatic archiving was available.
        if "ถูกตอบแล้ว" in str(exc):
            registration = get_race_registration(registration_id)
            if registration:
                if payload.mail_id:
                    mark_mail_read(payload.mail_id)
                registration = {**registration, "already_processed": True}
            else:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if registration.get("status") == "confirmed":
        try:
            registration["forum_post_synced"] = await _run_registration_forum_sync(registration)
        except Exception as exc:
            # Registration approval must remain successful even if Discord is unavailable.
            registration["forum_post_synced"] = False
            print(f"[registration] Forum sync failed for registration {registration_id}: {exc}")
    return registration


@app.get("/teams")
def api_list_teams():
    return {"teams": list_teams()}


@app.get("/trainer/{trainer_user_id}/team")
def api_get_trainer_team(trainer_user_id: str):
    members = get_trainer_team(trainer_user_id)
    return {
        "members": members,
        "fans": sum(int(member["fans"] or 0) for member in members),
        "team_name": get_team_name(trainer_user_id),
    }


@app.put("/trainer/{trainer_user_id}/team/name")
def api_set_team_name(trainer_user_id: str, payload: TeamNamePayload):
    if get_account_role(trainer_user_id) != "trainer":
        raise HTTPException(status_code=403, detail="Only trainers can name a team")
    name = " ".join(payload.name.split())
    if len(name) > 40:
        raise HTTPException(status_code=400, detail="Team name must be 40 characters or fewer")
    return {"team_name": set_team_name(trainer_user_id, name)}


@app.get("/trainee/{trainee_user_id}/trainer")
def api_get_trainee_trainer(trainee_user_id: str):
    return {"trainer": get_trainee_trainer(trainee_user_id)}


@app.get("/trainer/{trainer_user_id}/available-trainees")
def api_get_available_trainees(trainer_user_id: str):
    return {"trainees": get_available_trainees(trainer_user_id)}


@app.post("/trainer/invitations")
def api_create_team_invitation(payload: TeamInvitePayload):
    try:
        return {"invitation_id": create_team_invitation(payload.trainer_user_id, payload.trainee_user_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/trainer/invitations/{invitation_id}")
def api_get_team_invitation(invitation_id: int, trainee_user_id: str):
    invitation = get_team_invitation(invitation_id, trainee_user_id)
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return invitation


@app.post("/trainer/invitations/{invitation_id}/respond")
def api_respond_team_invitation(invitation_id: int, payload: TeamInviteResponsePayload):
    try:
        respond_to_team_invitation(invitation_id, payload.trainee_user_id, payload.accepted)
        return {"success": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/mailbox/{mail_id}/read")
def mark_mail_read(mail_id: int):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE mailbox
        SET is_read = 1
        WHERE id = ?
    """, (mail_id,))

    conn.commit()
    conn.close()

    return {"success": True}

class UpdateUsernamePayload(BaseModel):
    user_id: str
    username: str

@app.post("/player/username/update")
def api_update_username(payload: UpdateUsernamePayload):
    username = payload.username.strip()

    if not username:
        raise HTTPException(status_code=400, detail="Username cannot be empty")

    if len(username) > 24:
        raise HTTPException(status_code=400, detail="Username too long")

    try:
        update_player_username(payload.user_id, username)
    except ValueError:
        raise HTTPException(status_code=404, detail="Player not found")

    return {
        "success": True,
        "username": username
    }



class ZoneUpdatePayload(BaseModel):
    user_id: str
    name: str
    image_url: str = ""
    build: dict


def calc_zone_used(build: dict) -> int:
    return sum(
        int(build.get(key, 0)) * cost
        for key, cost in ZONE_POINT_COST.items()
    )


@app.post("/player/zone/update")
def api_update_player_zone(payload: ZoneUpdatePayload):
    safe_build = {
        key: max(0, int(value))
        for key, value in normalize_zone_build(payload.build).items()
    }

    over_limit = [key for key, value in safe_build.items() if value > ZONE_MAX_PER_FIELD]
    if over_limit:
        raise HTTPException(
            status_code=400,
            detail=f"Each zone item can be picked at most {ZONE_MAX_PER_FIELD} times: {', '.join(over_limit)}",
        )

    used_points = calc_zone_used(safe_build)

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT zone_points
            FROM player_skill_zone
            WHERE CAST(user_id AS TEXT) = ?
        """, (str(payload.user_id),))

        row = cur.fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Player not found")

        max_points = int(row["zone_points"] or 0)

        if used_points > max_points:
            raise HTTPException(
                status_code=400,
                detail=f"Not enough zone points: used={used_points}, max={max_points}"
            )

        zone_name = payload.name.strip() or "Default Zone"

        cur.execute("""
            UPDATE player_skill_zone
            SET zone_name = ?,
                zone_image_url = ?,
                zone_build = ?
            WHERE CAST(user_id AS TEXT) = ?
        """, (
            zone_name,
            payload.image_url,
            json.dumps(safe_build),
            str(payload.user_id),
        ))

        conn.commit()

        return {
            "success": True,
            "zone": {
                "name": zone_name,
                "image_url": resolve_public_url(payload.image_url),
                "points": max_points,
                "build": safe_build,
            }
        }

    finally:
        conn.close()

@app.get("/races")
def api_get_all_races(distance: str = "all"):
    result = []

    for race_id, race in RACE_PRESET.items():
        race_distance = get_race_distance_type(race)

        if distance != "all" and race_distance.lower() != distance.lower():
            continue

        result.append({
            "id": race_id,
            "name": race.get("name"),
            "grade": race.get("grade"),
            "image": race.get("image"),
            "thumbnail": race.get("thumnail"),
            "track": race.get("track"),
            "venue": get_race_venue(race_id),
            "distance": race_distance,
            "turn": get_race_turns(race),
            "path": race.get("path", []),
            "finish_distance": get_web_race_finish_distance(race),
            "description": race.get("story"),
            "requirements": (
                {"fans_required": (race.get("fans") or {}).get("required")}
                if (race.get("fans") or {}).get("required") is not None
                else {}
            ),
            "fans_required": (race.get("fans") or {}).get("required"),
            "fans_reward_first": (race.get("fans") or {}).get("reward_first"),
            "fans_rewards": (race.get("fans") or {}).get("rewards", {}),
            "distance_m": get_race_distance_m(race),
            "month": race.get("month"),
            "season": race.get("season"),
            "time_of_day": race.get("time_of_day"),
            "possible_weather": race.get("possible_weather", []),
            "weather_weights": race.get("weather_weights", {}),
            "course": race.get("course", {}),
        })

    return result


@app.get("/race-history")
async def api_list_race_history(
    request: Request,
    stage_key: str | None = None,
    record_type: str | None = None,
    limit: int = 20,
    offset: int = 0,
    viewer_id: str = "",
):
    viewer, is_admin = await _race_history_viewer(request, viewer_id)
    return {
        "races": list_race_history(
            stage_key=stage_key, record_type=record_type, limit=limit, offset=offset,
            viewer_id=viewer, is_admin=is_admin,
        ),
        "total": count_race_history(
            stage_key=stage_key, record_type=record_type, viewer_id=viewer, is_admin=is_admin,
        ),
        "viewer": {"is_admin": is_admin},
    }


@app.get("/race-events")
def api_list_race_events(stage_key: str | None = None, limit: int = 20, offset: int = 0):
    """Compatibility alias for the centralized completed Race History list (official only)."""
    return {"events": list_race_history(stage_key=stage_key, limit=limit, offset=offset)}


@app.get("/race-history/{race_id}")
@app.get("/race-events/{race_id}")
async def api_get_race_history_detail(request: Request, race_id: str, viewer_id: str = ""):
    viewer, is_admin = await _race_history_viewer(request, viewer_id)
    race = get_race_by_id(race_id)
    if race is None or not can_view_race(race["race"], race["participants"], viewer, is_admin):
        raise HTTPException(status_code=404, detail="Race history not found")
    return race


@app.get("/races/{stage_key}/leaderboard")
def api_get_course_leaderboard(stage_key: str, limit: int = 10, include_practice: bool = False):
    record_type = None if include_practice else OFFICIAL
    if record_type is None:
        official = get_course_leaderboard(stage_key, limit=limit, record_type=OFFICIAL)
        practice = get_course_leaderboard(stage_key, limit=limit, record_type=PRACTICE)
        return {"stage_key": stage_key, "rankings": official + practice}
    return {"stage_key": stage_key, "rankings": get_course_leaderboard(stage_key, limit=limit, record_type=record_type)}



class CreateRaceRoomPayload(BaseModel):
    user_id: str
    race_id: str


class WebRacePlayerPayload(BaseModel):
    user_id: str
    username: str = "Unknown"
    avatar_url: str = ""
    style: str = "Pace"
    stage_key: str = "Debut"
    mob_preset: str | None = None
    level: int = 1
    record_type: str = "practice"


class WebRaceSkillPayload(BaseModel):
    user_id: str
    skill_id: str | None = None
    slot: int | None = None


class WebRaceLanePayload(BaseModel):
    user_id: str
    target_lane: int

async def send_lobby_message(channel_id: int):
    bot = bot_instance.bot

    if bot is None or not bot.is_ready():
        return False, "Bot ยังไม่พร้อม"

    channel = bot.get_channel(channel_id)
    if channel is None:
        channel = await bot.fetch_channel(channel_id)

    embed, file = build_lobby_message_payload(channel_id)

    if file:
        await channel.send(
            file=file,
            view=LobbyView(channel_id)
        )
    else:
        await channel.send(
            embed=embed,
            view=LobbyView(channel_id)
        )

    return True, "ส่ง lobby embed แล้ว"

async def send_test_log_to_discord(bot, log_channel_id, log_embed, log_file):
    log_channel = bot.get_channel(log_channel_id)

    if log_channel is None:
        return False, "ไม่พบห้อง log ที่กำหนด"

    await log_channel.send(embed=log_embed, file=log_file)
    return True, "ส่ง log สำเร็จ"

async def run_api_test_bot_race(bot, channel_id: int):
    game = get_game(channel_id)

    if game is None:
        return {"success": False, "message": "ยังไม่มีเกมในห้องนี้"}

    success, payload = run_bot_race_test(channel_id)

    if not success:
        delete_game(channel_id)
        return {
            "success": False,
            "message": payload.get("message", "ทดสอบบอทไม่สำเร็จ"),
        }

    game = payload["game"]
    game["record_type"] = PRACTICE
    ranked_players = payload["ranked_players"]
    try:
        ranked_players, _result, _history_id = finalize_race(
            game, ranked_players=ranked_players
        )
    except Exception as exc:
        print(f"Practice Race History save error: {exc}")

    log_embed = build_race_log_embed(game, ranked_players)
    log_file = build_race_log_file(game, ranked_players)

    log_channel_id = RACE_LOG_CHANNEL_ID

    future = asyncio.run_coroutine_threadsafe(
        send_test_log_to_discord(bot, log_channel_id, log_embed, log_file),
        bot.loop
    )

    ok, msg = future.result(timeout=10)

    if not ok:
        delete_game(channel_id)
        return {
            "success": False,
            "message": msg,
        }

    delete_game(channel_id)

    return {
        "success": True,
        "message": "✅ Test Bot Race จบแล้ว ส่ง log และปิดห้องแข่งเรียบร้อย",
        "channel_id": str(channel_id),
    }

@app.post("/race/room/create")
async def api_create_race_room(payload: CreateRaceRoomPayload):
    bot = bot_instance.bot

    if bot is None or not bot.is_ready():
        return {"success": False, "message": "Bot ยังไม่พร้อม"}

    for channel_id in RACE_ROOM_CHANNEL_IDS:
        if get_game(channel_id) is None:
            success = create_game(
                channel_id=channel_id,
                stage_key=payload.race_id,
                owner_id=int(payload.user_id),
            )

            if not success:
                return {"success": False, "message": "สร้างห้องไม่สำเร็จ"}

            race_name = str(payload.race_id).lower()

            if race_name.startswith("test"):
                result = await run_api_test_bot_race(
                    bot=bot,
                    channel_id=channel_id,
                )

                return result

            future = asyncio.run_coroutine_threadsafe(
                send_lobby_message(channel_id),
                bot.loop
            )

            ok, msg = future.result(timeout=10)

            if not ok:
                return {"success": False, "message": msg}

            return {
                "success": True,
                "message": "สร้างห้องสำเร็จ",
                "channel_id": str(channel_id),
            }

    return {"success": False, "message": "ไม่มีห้องว่าง"}

@app.get("/race/rooms")
def api_web_race_rooms(user_id: str | None = None):
    return {"rooms": race_web_manager.list_rooms(user_id)}


@app.post("/race/rooms/create")
async def api_web_race_create_room(payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.create_room(
            owner_id=payload.user_id,
            username=payload.username,
            avatar_url=payload.avatar_url,
            stage_key=payload.stage_key,
            style=payload.style,
            record_type=payload.record_type,
        )
        await race_web_manager.broadcast(room["room_id"])
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/race/rooms/{room_id}")
def api_web_race_room(room_id: str, user_id: str = ""):
    try:
        return race_web_manager.get_room(room_id, user_id or None)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/race/rooms/{room_id}/players/{user_id}/preview.png")
async def api_web_race_player_preview(room_id: str, user_id: str, v: str = ""):
    try:
        _ = v
        image_bytes = await race_web_manager.build_player_preview_png(room_id, user_id)
        return StreamingResponse(
            io.BytesIO(image_bytes),
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/race/rooms/{room_id}/players/{user_id}/preview.webp")
async def api_web_race_player_preview_webp(room_id: str, user_id: str, v: str = ""):
    try:
        _ = v
        image_bytes = await race_web_manager.build_player_preview_webp(room_id, user_id)
        return StreamingResponse(
            io.BytesIO(image_bytes),
            media_type="image/webp",
            headers={
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/race/rooms/{room_id}/join")
async def api_web_race_join_room(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.join_room(
            room_id=room_id,
            user_id=payload.user_id,
            username=payload.username,
            avatar_url=payload.avatar_url,
            style=payload.style,
            mob_preset=payload.mob_preset,
        )
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/leave")
async def api_web_race_leave_room(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.leave_room(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/bot")
async def api_web_race_add_bot(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.add_bot(
            room_id=room_id,
            user_id=payload.user_id,
            preset_key=payload.mob_preset or "rookie_pace",
            level=payload.level,
        )
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/start")
async def api_web_race_start_room(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.start_room(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/run")
async def api_web_race_run(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.run(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/confirm")
async def api_web_race_confirm(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.confirm(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/reroll")
async def api_web_race_reroll(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.reroll(room_id, payload.user_id, use_wit=False)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/wit-reroll")
async def api_web_race_wit_reroll(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.reroll(room_id, payload.user_id, use_wit=True)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/skill")
async def api_web_race_skill(room_id: str, payload: WebRaceSkillPayload):
    try:
        room = race_web_manager.skill(
            room_id=room_id,
            user_id=payload.user_id,
            skill_id=payload.skill_id,
            slot=payload.slot,
        )
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/zone")
async def api_web_race_zone(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.zone(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/block")
async def api_web_race_block(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.block(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/rush")
async def api_web_race_rush(room_id: str, payload: WebRacePlayerPayload):
    try:
        room = race_web_manager.rush(room_id, payload.user_id)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/race/rooms/{room_id}/change-lane")
async def api_web_race_change_lane(room_id: str, payload: WebRaceLanePayload):
    try:
        room = race_web_manager.change_lane(room_id, payload.user_id, payload.target_lane)
        await race_web_manager.broadcast(room_id)
        return room
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.websocket("/ws/race/{room_id}")
async def websocket_race_room(websocket: WebSocket, room_id: str, user_id: str = ""):
    try:
        await race_web_manager.connect(room_id, websocket)
        # Only the socket that just connected needs the initial state; the
        # others already have it, so don't re-send it to the whole room.
        await race_web_manager.send_state(room_id, websocket)
    except ValueError:
        await websocket.close(code=1008)
        return

    try:
        while True:
            message = await websocket.receive_json()
            try:
                message_type = message.get("type")
                action_user_id = user_id or message.get("user_id")
                if message_type == "RUN":
                    race_web_manager.run(room_id, action_user_id)
                elif message_type == "CONFIRM":
                    race_web_manager.confirm(room_id, action_user_id)
                elif message_type == "REROLL":
                    race_web_manager.reroll(room_id, action_user_id, use_wit=False)
                elif message_type == "WIT_REROLL":
                    race_web_manager.reroll(room_id, action_user_id, use_wit=True)
                elif message_type == "SKILL":
                    race_web_manager.skill(
                        room_id,
                        action_user_id,
                        skill_id=message.get("skill_id"),
                        slot=message.get("slot"),
                    )
                elif message_type == "ZONE":
                    race_web_manager.zone(room_id, action_user_id)
                elif message_type == "BLOCK":
                    race_web_manager.block(room_id, action_user_id)
                elif message_type == "RUSH":
                    race_web_manager.rush(room_id, action_user_id)
                elif message_type == "CHANGE_LANE":
                    race_web_manager.change_lane(room_id, action_user_id, message.get("target_lane"))
                elif message_type == "LEAVE_ROOM":
                    race_web_manager.leave_room(room_id, action_user_id)
                await race_web_manager.broadcast(room_id)
            except ValueError as exc:
                await websocket.send_json({"type": "ERROR", "message": str(exc)})
    except WebSocketDisconnect:
        race_web_manager.disconnect(room_id, websocket)


@app.get("/race/calendar")
def get_race_calendar():
    events = []

    for item in RACE_SCHEDULE:
        race = RACE_PRESET.get(item["race_id"])
        if race:
            events.append({
                "id": item["race_id"],
                "kind": "race",
                "date": item["date"],
                "time": item["time"],
                "name": race['name'],
                "venue": get_race_venue(item["race_id"]),
                "image": race.get("image"),
                "thumbnail": race.get("thumnail"),
                "track": race.get("track"),
                "distance": get_race_distance_type(race),
                "description": race.get("story"),
                "requirements": (
                    {"fans_required": (race.get("fans") or {}).get("required")}
                    if (race.get("fans") or {}).get("required") is not None
                    else {}
                ),
                "fans_required": (race.get("fans") or {}).get("required"),
                "fans_reward_first": (race.get("fans") or {}).get("reward_first"),
                "course": race.get("course", {}),
                "season": race.get("season"),
                "time_of_day": race.get("time_of_day"),
                "possible_weather": race.get("possible_weather", []),
                "playable": True,
            })
            continue

        # Calendar-only races let the schedule represent every JRA venue even
        # before gameplay path data has been authored for that racecourse.
        events.append({
            "id": item["race_id"],
            "kind": "race",
            "date": item["date"],
            "time": item["time"],
            "name": item.get("name", item["race_id"]),
            "venue": item.get("venue", "Other"),
            "image": item.get("image"),
            "thumbnail": item.get("thumbnail"),
            "track": item.get("track"),
            "distance": item.get("distance"),
            "playable": False,
        })

    # Event content is maintained separately from RACE_SCHEDULE and has no
    # gameplay preset.  The UI combines both lists only for chronological display.
    events.extend(EVENT_SCHEDULE)

    return events


def _stored_community_event(row: dict) -> dict:
    return {
        "id": row["id"],
        "kind": "event",
        "name": row["name"],
        "description": row["description"],
        "date": row["event_date"],
        "time": row["event_time"],
        "image_url": row["image_url"],
        "details": row["details"],
        "capacity": row["capacity"],
    }


@app.get("/news")
def get_news():
    """Return the calendar plus community-authored events as one dated feed."""
    entries = [*get_race_calendar(), *(_stored_community_event(row) for row in list_community_events())]
    return sorted(entries, key=lambda item: (item.get("date", ""), item.get("time", ""), item.get("name", "")))


_SKILLS_JSON_CACHE: dict[str, bytes] = {}


def _build_skills_list(tag: str) -> list[dict]:
    result = []

    for skill_id, skill in SKILLS.items():
        tags = skill.get("tags", [])

        if tag != "all" and tag not in tags:
            continue

        categories = get_skill_category_groups(skill)
        result.append({
            "id": skill_id,
            "name": skill['name'],
            "icon": skill.get("icon"),
            "cooldown": skill.get("cooldown", 0),
            "cost": skill.get("cost", 0),
            "tags": tags,
            "aptitude_categories": categories["aptitude"],
            "detail_categories": categories["detail"],
            "target": describe_target(skill.get("target", {})),
            "trigger": describe_trigger(skill.get("trigger", {})),
            "effects": [
                describe_effect(effect)
                for effect in skill.get("effects", [])
            ],
        })

    return result


@app.get("/skills")
def api_get_skills(tag: str = "all"):
    # SKILLS is static after import, so the serialized body is built once per
    # known tag. Unknown tags are not cached so client input cannot grow memory.
    cached = _SKILLS_JSON_CACHE.get(tag)
    if cached is not None:
        return Response(content=cached, media_type="application/json")

    body = json.dumps(_build_skills_list(tag), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    known_tags = {"all"} | {value for value, _ in SKILL_TAG_OPTIONS}
    if tag in known_tags:
        _SKILLS_JSON_CACHE[tag] = body
    return Response(content=body, media_type="application/json")


@app.get("/skills/tags")
def api_get_skill_tags():
    return [
        {"value": value, "label": label}
        for value, label in SKILL_TAG_OPTIONS
    ]


@app.get("/skills/categories")
def api_get_skill_categories():
    """Category metadata for the two skill-library filters."""
    return {
        "aptitude": [
            {"value": value, "label": label}
            for value, label in SKILL_APTITUDE_OPTIONS
        ],
        "detail": [
            {"value": value, "label": label}
            for value, label in SKILL_DETAIL_OPTIONS
        ],
    }

class EquipSkillPayload(BaseModel):
    user_id: str
    username: str = "Unknown"
    slot: int
    skill_id: str


class SkillLoadoutPresetPayload(BaseModel):
    name: str = ""
    skill_ids: list[str | None] | None = None


@app.get("/player/{user_id}/skill-access")
async def api_get_player_skill_access(user_id: str):
    return {"can_use_all": await _has_all_skill_access(user_id)}


@app.post("/player/skill/equip")
async def api_equip_skill(payload: EquipSkillPayload):
    user_id = int(payload.user_id)
    skill_id = payload.skill_id.strip().lower()

    ensure_player(user_id, payload.username)

    if payload.slot not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="slot ต้องเป็น 1-4")

    if skill_id not in SKILLS:
        raise HTTPException(status_code=404, detail=f"ไม่พบสกิล `{skill_id}`")

    has_all_skill_access = await _has_all_skill_access(user_id)
    if (
        not has_all_skill_access
        and get_skill_rarity(SKILLS[skill_id]) != "common"
        and skill_id not in get_player_acquired_skills(user_id)
    ):
        raise HTTPException(status_code=403, detail="คุณยังไม่ได้รับสกิลนี้")

    slots = get_player_skill_slots(user_id)
    if slots and skill_id in slots.values():
        raise HTTPException(status_code=400, detail="คุณติดตั้งสกิลนี้ไว้แล้ว")

    success, message = set_player_skill_slot(
        user_id=user_id,
        slot=payload.slot,
        skill_id=skill_id
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {
        "success": True,
        "message": message,
        "slot": payload.slot,
        "skill_id": skill_id,
        "skill_text": get_skill_display(skill_id),
    }

@app.get("/player/{user_id}/skills")
def api_get_player_skills(user_id: str):
    slots = get_player_skill_slots(int(user_id))

    if slots is None:
        raise HTTPException(status_code=404, detail="Player not found")

    result = {}

    for slot_key, skill_id in slots.items():
        if not skill_id:
            result[slot_key] = None
            continue

        skill = SKILLS.get(skill_id)
        if not skill:
            result[slot_key] = {
                "id": skill_id,
                "missing": True,
            }
            continue

        result[slot_key] = {
            "id": skill_id,
            "name": skill['name'],
            "icon": skill.get("icon"),
            "cooldown": skill.get("cooldown", 0),
            "cost": skill.get("cost", 0),
            "tags": skill.get("tags", []),
            "target": describe_target(skill.get("target", {})),
            "trigger": describe_trigger(skill.get("trigger", {})),
            "effects": [
                describe_effect(effect)
                for effect in skill.get("effects", [])
            ],
        }

    return result


@app.get("/player/{user_id}/skill-inventory")
def api_get_player_skill_inventory(user_id: str):
    acquired_ids = get_player_acquired_skills(int(user_id))
    return {
        "skills": [
            {"id": skill_id, "name": SKILLS[skill_id]["name"], "icon": SKILLS[skill_id].get("icon")}
            for skill_id in acquired_ids
            if skill_id in SKILLS
        ]
    }


@app.get("/player/{user_id}/skill-loadout-presets")
def api_get_skill_loadout_presets(user_id: str):
    return {"presets": list_player_skill_loadout_presets(int(user_id))}


@app.put("/player/{user_id}/skill-loadout-presets/{preset_slot}")
async def api_save_skill_loadout_preset(
    user_id: str,
    preset_slot: int,
    payload: SkillLoadoutPresetPayload,
):
    if preset_slot not in (1, 2, 3):
        raise HTTPException(status_code=400, detail="Preset slot must be 1-3")

    preset_name = payload.name.strip()[:48] or f"Preset {preset_slot}"
    skill_ids = None
    if payload.skill_ids is not None:
        if len(payload.skill_ids) != 4:
            raise HTTPException(status_code=400, detail="Preset must have 4 skill slots")
        skill_ids = [
            str(skill_id).strip().lower() if skill_id else None
            for skill_id in payload.skill_ids
        ]
        missing_skills = [skill_id for skill_id in skill_ids if skill_id and skill_id not in SKILLS]
        if missing_skills:
            raise HTTPException(status_code=400, detail=f"Unknown skill: {missing_skills[0]}")
        saved_skill_ids = [skill_id for skill_id in skill_ids if skill_id]
        if len(set(saved_skill_ids)) != len(saved_skill_ids):
            raise HTTPException(status_code=400, detail="Preset has duplicate skills")
        conflict = find_incompatible_skill_pair(saved_skill_ids)
        if conflict:
            raise HTTPException(status_code=400, detail=skill_conflict_message(conflict))
        has_all_skill_access = await _has_all_skill_access(user_id)
        acquired_ids = set(get_player_acquired_skills(int(user_id)))
        unavailable_skills = [] if has_all_skill_access else [
            skill_id for skill_id in saved_skill_ids
            if get_skill_rarity(SKILLS[skill_id]) != "common" and skill_id not in acquired_ids
        ]
        if unavailable_skills:
            raise HTTPException(
                status_code=403,
                detail=f"You have not acquired skill: {unavailable_skills[0]}",
            )

    if skill_ids is None:
        skill_ids = list((get_player_skill_slots(int(user_id)) or {}).values())

    preset = save_player_skill_loadout_preset(
        int(user_id),
        preset_slot,
        preset_name,
        skill_ids=skill_ids,
    )
    if preset is None:
        raise HTTPException(status_code=404, detail="Player not found")

    return {"success": True, "preset": preset}


@app.post("/player/{user_id}/skill-loadout-presets/{preset_slot}/apply")
async def api_apply_skill_loadout_preset(user_id: str, preset_slot: int):
    if preset_slot not in (1, 2, 3):
        raise HTTPException(status_code=400, detail="Preset slot must be 1-3")

    preset = next(
        (
            item
            for item in list_player_skill_loadout_presets(int(user_id))
            if item["slot"] == preset_slot
        ),
        None,
    )
    if preset is None:
        raise HTTPException(status_code=404, detail="Preset not found")

    skill_ids = [skill_id for skill_id in preset["skill_ids"] if skill_id]
    missing_skills = [skill_id for skill_id in skill_ids if skill_id not in SKILLS]
    if missing_skills:
        raise HTTPException(
            status_code=400,
            detail=f"Preset has unavailable skill: {missing_skills[0]}",
        )
    if len(set(skill_ids)) != len(skill_ids):
        raise HTTPException(status_code=400, detail="Preset has duplicate skills")
    conflict = find_incompatible_skill_pair(skill_ids)
    if conflict:
        raise HTTPException(status_code=400, detail=skill_conflict_message(conflict))

    has_all_skill_access = await _has_all_skill_access(user_id)
    acquired_ids = set(get_player_acquired_skills(int(user_id)))
    unavailable_skills = [] if has_all_skill_access else [
        skill_id for skill_id in skill_ids
        if get_skill_rarity(SKILLS[skill_id]) != "common" and skill_id not in acquired_ids
    ]
    if unavailable_skills:
        raise HTTPException(
            status_code=403,
            detail=f"You have not acquired skill: {unavailable_skills[0]}",
        )

    applied_preset = apply_player_skill_loadout_preset(int(user_id), preset_slot)
    if applied_preset is None:
        raise HTTPException(status_code=404, detail="Preset not found")

    return {"success": True, "preset": applied_preset}


@app.delete("/player/{user_id}/skill-loadout-presets/{preset_slot}")
def api_delete_skill_loadout_preset(user_id: str, preset_slot: int):
    if not delete_player_skill_loadout_preset(int(user_id), preset_slot):
        raise HTTPException(status_code=404, detail="Preset not found")
    return {"success": True}
