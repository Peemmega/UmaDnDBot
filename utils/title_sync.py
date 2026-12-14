"""Mirror equipped titles onto Discord roles. Every coroutine runs on the bot loop."""

import asyncio

import discord

from utils.storage.titles import (
    get_active_title_id,
    get_title_role_id,
    import_held_titles,
    is_title_imported,
    save_title_role_id,
)
from utils.title_presets import TITLES

PERMISSION_HINT = "บอตไม่มีสิทธิ์ Manage Roles หรือ role ของบอตอยู่ต่ำกว่ายศ title"

# Serializes role creation and role swaps.
_lock = asyncio.Lock()


async def ensure_title_roles(guild: discord.Guild) -> dict[str, discord.Role]:
    """Find each title's role in this server, creating the missing ones."""
    async with _lock:
        return await _resolve_roles(guild)


async def _resolve_roles(guild):
    roles = {}
    for title_id, title in TITLES.items():
        saved_id = get_title_role_id(title_id, guild.id)
        role = (
            (guild.get_role(saved_id) if saved_id else None)
            or guild.get_role(title["role_id"])
            or discord.utils.get(guild.roles, name=title["name"])
        )
        if role is None:
            role = await guild.create_role(
                name=title["name"],
                colour=discord.Colour(title["color"]),
                reason="Player title",
            )
        if role.id != saved_id:
            save_title_role_id(title_id, guild.id, role.id)
        roles[title_id] = role
    return roles


async def _fetch_member(guild, user_id):
    # Fetch instead of the cache: the members intent is off, so cached roles can be stale.
    try:
        return await guild.fetch_member(int(user_id))
    except discord.NotFound:
        return None


async def _import_existing(member, roles):
    if is_title_imported(member.id):
        return
    held_ids = {role.id for role in member.roles}
    import_held_titles(member.id, [tid for tid, role in roles.items() if role.id in held_ids])


async def import_member_titles(guild: discord.Guild, user_id) -> bool:
    """Adopt title roles given by hand before this system. Call before changing titles."""
    async with _lock:
        member = await _fetch_member(guild, user_id)
        if member is None:
            return False
        await _import_existing(member, await _resolve_roles(guild))
        return True


async def sync_member_title_role(guild: discord.Guild, user_id) -> bool:
    """Leave the member wearing only the equipped title. False if not in the server."""
    async with _lock:
        member = await _fetch_member(guild, user_id)
        if member is None:
            return False
        roles = await _resolve_roles(guild)
        await _import_existing(member, roles)
        active_id = get_active_title_id(user_id)
        held_ids = {role.id for role in member.roles}
        extra = [role for tid, role in roles.items() if tid != active_id and role.id in held_ids]
        if extra:
            await member.remove_roles(*extra, reason="Player title switch")
        if active_id and roles[active_id].id not in held_ids:
            await member.add_roles(roles[active_id], reason="Player title switch")
        return True
