import discord
import os

from utils.game_manager import (
    add_player,
    is_game_started,
    get_game,
    start_game,
    drain_pending_passive_skill_embeds,
    get_player,
    build_join_embed,
    process_mob_turn,
    has_real_player
)

from utils.dice.dice_presets import DICE_PRESET
from utils.race_dice_preview import create_race_dice_preview
from utils.mob.mob_fast_output import build_mob_fast_roll_text

from utils.race.race_dice import (
    build_dice_table_grid
)
from utils.race.race_weather import weather_label

import math
from utils.profile_images import resolve_player_avatar_url, resolve_player_render_image
from utils.image_encoding import encode_webp
from views.lobby_management_views import (
    AddBotView,
    SettingsView,
    allowed_rules,
    can_manage_room,
    check_add_bot,
    is_room_admin,
    is_restricted_trainer,
)

def build_phase_text(max_turn: int) -> str:
    phase_size = max_turn / 4

    lines = []
    start_turn = 1

    for phase in range(1, 5):
        end_turn = math.ceil(phase * phase_size)

        if phase == 4:
            end_turn = max_turn

        lines.append(f"Phase {phase} = Turn {start_turn}-{end_turn}")
        start_turn = end_turn + 1

    return "\n".join(lines)

def build_join_style_embed(max_turn: int) -> discord.Embed:
    white_text = build_dice_table_grid(DICE_PRESET, "White")
    gold_text = build_dice_table_grid(DICE_PRESET, "Gold")

    embed = discord.Embed(
        title="🏇 เลือกสายวิ่ง",
        description=(
            "เลือกสายวิ่งก่อนเข้าร่วมการแข่งขัน\n\n"
            f"**Phase จะเปลี่ยนตามสนาม ({max_turn} เทิร์น)**\n"
            f"{build_phase_text(max_turn)}"
        ),
        color=discord.Color.gold()
    )

    embed.add_field(
        name="⬜ Off Pack Roll",
        value=f"```{white_text}```",
        inline=False
    )

    embed.add_field(
        name="🟡 In Pack Roll",
        value=f"```{gold_text}```",
        inline=False
    )

    embed.add_field(
        name="📘 คำอธิบาย",
        value=(
            "`d` = จำนวนลูกเต๋าที่ทอย\n"
            f"`d` 1 ลูก = สุ่ม 1 - Current Speed\n"
            "`kh` = เลือกค่ามากสุดจำนวนที่กำหนด\n"
            "เช่น `6dkh2` = ทอย 6 ลูก แล้วเลือก 2 ลูกที่มากสุดมารวม\n"
            "`Off Pack / In Pack` = ประเภทการทอยตามระยะห่างกับผู้เล่นอื่น"
        ),
        inline=False
    )
    
    embed.set_image(url="https://media.discordapp.net/attachments/697810514448744448/1500584591461978163/Uma_musume_Bot_Discord_2.png?ex=69f8f7ce&is=69f7a64e&hm=435b6b5dfb170b359f0e3732cc3f607d683ebe977e56f1ab4925e173839233f8&=&format=webp&quality=lossless&width=2249&height=1265Z")
    embed.set_footer(text="กดปุ่มด้านล่างเพื่อเลือก Front / Pace / Late / End")
    return embed


class StyleSelectView(discord.ui.View):
    def __init__(self, channel_id: int):
        super().__init__(timeout=60)
        self.channel_id = channel_id

    async def pick_style(self, interaction: discord.Interaction, style: str):
        if is_game_started(self.channel_id):
            await interaction.response.send_message(
                "เกมเริ่มแล้ว ไม่สามารถเข้าร่วมได้",
                ephemeral=True
            )
            return

        success, message = add_player(
            interaction.channel_id,
            interaction.user.id,
            interaction.user.display_name,
            interaction.user.display_avatar.url,
            style,
            is_admin=is_room_admin(interaction),
        )

        if not success:
            await interaction.response.send_message(message, ephemeral=True)
            return

        for item in self.children:
            item.disabled = True

        await interaction.response.edit_message(
            content="เลือกสายเรียบร้อยแล้ว",
            embed=None,
            view=self
        )

        game = get_game(self.channel_id)
        db_player = get_player(interaction.user.id)
        race_player = game["players"].get(interaction.user.id, {})
        race_display_name = race_player.get("display_name") or interaction.user.display_name
        
        embed = build_join_embed(
            game=game,
            display_name=race_display_name,
            display_image=resolve_player_avatar_url(race_player, interaction.user.display_avatar.url),
            style=style,
            aptitude_source=db_player,
            title="🏇 ผู้เล่นเข้าร่วม!",
            color=discord.Color.green(),
            name_field="ผู้เล่น",
            name_value=race_display_name,
        )

        await interaction.followup.send(embed=embed)

    @discord.ui.button(label="Front", style=discord.ButtonStyle.grey)
    async def front_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.pick_style(interaction, "Front")

    @discord.ui.button(label="Pace", style=discord.ButtonStyle.grey)
    async def pace_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.pick_style(interaction, "Pace")

    @discord.ui.button(label="Late", style=discord.ButtonStyle.grey)
    async def late_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.pick_style(interaction, "Late")

    @discord.ui.button(label="End", style=discord.ButtonStyle.grey)
    async def end_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.pick_style(interaction, "End")


class LobbyView(discord.ui.View):
    def __init__(self, channel_id: int):
        super().__init__(timeout=None)
        self.channel_id = channel_id

    @discord.ui.button(label="เข้าร่วม", style=discord.ButtonStyle.success, emoji="🏇")
    async def join_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if is_game_started(self.channel_id):
            await interaction.response.send_message(
                "เกมเริ่มแล้ว ไม่สามารถเข้าร่วมได้",
                ephemeral=True
            )
            return

        game = get_game(self.channel_id)
        if game is None:
            await interaction.response.send_message(
                "ยังไม่มีเกมในห้องนี้",
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            embed=build_join_style_embed(game["max_turn"]),
            view=StyleSelectView(self.channel_id),
            ephemeral=True
        )

    @discord.ui.button(label="Settings", style=discord.ButtonStyle.secondary, emoji="⚙️", row=1)
    async def settings_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = get_game(self.channel_id)
        if game is None or game.get("started"):
            await interaction.response.send_message("ไม่พบห้องรอแข่งที่แก้ Settings ได้", ephemeral=True)
            return
        if not can_manage_room(interaction, game):
            await interaction.response.send_message("เปิดดูและแก้ Settings ได้เฉพาะเจ้าของห้องหรือ Admin", ephemeral=True)
            return
        view = SettingsView(self.channel_id, interaction.user.id, rules=allowed_rules(interaction, game))
        await interaction.response.send_message(embed=view.build_embed(), view=view, ephemeral=True)

    @discord.ui.button(label="Add bot", style=discord.ButtonStyle.secondary, emoji="🤖", row=1)
    async def add_bot_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = get_game(self.channel_id)
        if game is None:
            await interaction.response.send_message("ไม่พบเกมในห้องนี้", ephemeral=True)
            return
        if not await check_add_bot(interaction, self.channel_id):
            return
        await interaction.response.send_message(
            f"เพิ่ม Bot ลงสนาม: {game.get('stage_name', 'สนาม')}",
            view=AddBotView(self.channel_id, allow_uma=not is_restricted_trainer(interaction)),
            ephemeral=True,
        )

    @discord.ui.button(label="เริ่มเกม", style=discord.ButtonStyle.primary, emoji="▶️")
    async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = get_game(self.channel_id)
        if game is None:
            await interaction.response.send_message(
                "ยังไม่มีเกมในห้องนี้",
                ephemeral=True
            )
            return

        if not can_manage_room(interaction, game):
            await interaction.response.send_message(
                "เฉพาะเจ้าของห้องหรือ Admin เท่านั้นที่เริ่มเกมได้",
                ephemeral=True
            )
            return

        success, message = start_game(self.channel_id)
        if not success:
            await interaction.response.send_message(message, ephemeral=True)
            return

        for item in self.children:
            item.disabled = True

        await interaction.response.edit_message(
            view=self
        )

        game = get_game(self.channel_id)

        embed = discord.Embed(
            title="🏁 เกมเริ่มแล้ว!",
            description=f"สนาม: {game['stage_name']} เทิร์นที่ 1",
            color=discord.Color.gold()
        )
        embed.add_field(name="🌤️ สภาพอากาศ", value=weather_label(game), inline=True)
        embed.add_field(name="📢 วิธีเล่น", value=f"ในแต่ละ turn สามาใช้งาน\n /game run เพื่อวิ่ง\nนอกจากนี้ยังสามารถใช้งานสกิลโดยใช้\n/game skill (แนะนำให้ใช้ก่อน run)", inline=True)
        
        embed.set_image(url="https://media.discordapp.net/attachments/697810514448744448/1495728671300780083/uma-musume-running.gif?ex=69e74d60&is=69e5fbe0&hm=958b07dacfcb4c4b2bb82049ac1863c8d1b4ecc2122514250b3b18104b9ce09a&=&width=747&height=422")
        await interaction.followup.send(embed=embed)

        for passive_embed in drain_pending_passive_skill_embeds(self.channel_id):
            await interaction.followup.send(embed=passive_embed)

        for user_id, player in game["players"].items():
            if player.get("is_mob") or player.get("bot_auto"):
                success, payload = process_mob_turn(self.channel_id, user_id)
                if not success:
                    print(f"Mob turn failed for {user_id}: {payload.get('message', payload)}")
                    continue
                if success and payload.get("zone_preview"):
                    await interaction.followup.send(embed=payload["zone_preview"])

                if payload.get("skill_embeds"):
                    for skill_embed in payload["skill_embeds"]:
                        await interaction.followup.send(embed=skill_embed)
                
                mob_render_mode = game.get(
                    "mob_render_mode",
                    os.getenv("MOB_RENDER_MODE", "detailed"),
                )
                if str(mob_render_mode).strip().lower() == "compact":
                    await interaction.followup.send(
                        build_mob_fast_roll_text(
                            game_player=player,
                            result=payload["result"],
                            payload=payload,
                            path_label=payload["path_effect"]["label"],
                        )
                    )
                else:
                    card = await create_race_dice_preview(
                        game_player=player,
                        result=payload["result"],
                        payload=payload,
                        path_label=payload["path_effect"]["label"],
                        character_image_url=resolve_player_render_image(player),
                    )
                    buffer = await encode_webp(card)
                    file = discord.File(buffer, filename="race_dice_preview.webp")
                    await interaction.followup.send(
                        content=f"{player.get('username')}",
                        file=file,
                    )
        
        if not has_real_player(game):
            game_cog = interaction.client.get_cog("game")

            if game_cog:
                await interaction.followup.send(
                    "🤖 ไม่มีผู้เล่นจริง กำลังให้ Mob แข่งต่ออัตโนมัติ..."
                )

                await game_cog._process_next_turn_core(
                    channel_id=self.channel_id,
                    send_func=interaction.followup.send,
                    guild=interaction.guild,
                    title_suffix="(Auto Mob)",
                    require_all_confirmations=False,
                )
