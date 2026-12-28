import discord
import os

from utils.game_manager import (
    get_game,
    get_game_rule,
    set_game_rule,
    add_mob_from_preset,
    build_mob_join_embed,
    set_race_record_type,
)
from utils.mob.mob_presets import MOB_PRESETS


ROOKIE_PRESET_KEYS = (
    "rookie_front",
    "rookie_pace",
    "rookie_late",
    "rookie_end",
    "rookie_alt_front",
    "rookie_alt_pace",
    "rookie_alt_late",
    "rookie_alt_end",
)
UMA_PRESETS = [(key, data) for key, data in MOB_PRESETS.items() if key not in ROOKIE_PRESET_KEYS]
UMA_PAGE_SIZE = 25


def uma_page_count():
    return max(1, (len(UMA_PRESETS) + UMA_PAGE_SIZE - 1) // UMA_PAGE_SIZE)


RULE_LABELS = {
    "AllowSkill": "AllowSkill · Skill / Zone",
    "DreamMode": "DreamMode · Aptitude ทุกด้านเป็น S",
    "NoDebuff": "NoDebuff · ปิด Debuff",
    "testNewBalance": "testNewBalance · ความเร่ง Power x3",
    "Weather": "Weather · สภาพอากาศ",
    "FastMode": "Fast Mode · รูปแบบผลทอยบอท",
    "RaceType": "ประเภทการแข่งขัน · Official / Practice",
}
WEATHER_LABELS = {
    "none": "ไม่กำหนด",
    "random": "สุ่ม",
    "warm": "อบอุ่น",
    "rainy": "ฝนตก",
    "sunny": "แดดจัด",
    "snowy": "หิมะตก",
}


def _room_open(channel_id: int):
    game = get_game(channel_id)
    if game is None:
        return None, "ไม่พบเกมในห้องนี้"
    if game.get("started"):
        return None, "เริ่มแข่งแล้ว จึงเปลี่ยนการตั้งค่าหรือเพิ่ม Bot ไม่ได้"
    return game, None


TRAINER_RULES = ("Weather", "FastMode")


def is_room_admin(interaction: discord.Interaction) -> bool:
    """Bot admins (ID or admin role) and server administrators override every room rule."""
    from utils.admin_config import is_admin_member

    permissions = getattr(interaction.user, "guild_permissions", None)
    return bool(
        is_admin_member(interaction.user)
        or (interaction.guild and permissions and permissions.administrator)
    )


def is_restricted_trainer(interaction: discord.Interaction) -> bool:
    """Non-admin Trainers may only add Rookie mobs and change Weather / Fast Mode."""
    if is_room_admin(interaction):
        return False
    from utils.storage.database import get_account_role

    return get_account_role(str(interaction.user.id)) == "trainer"


def allowed_rules(interaction: discord.Interaction, game: dict) -> list[str]:
    if is_room_admin(interaction):
        return list(RULE_LABELS)
    rules = list(TRAINER_RULES) if is_restricted_trainer(interaction) else list(RULE_LABELS)
    if game.get("booking_type") in {"debut", "legend"}:
        rules = [rule for rule in rules if rule not in {"Weather", "RaceType"}]
    return rules


def can_manage_room(interaction: discord.Interaction, game: dict) -> bool:
    if is_room_admin(interaction):
        return True
    if game.get("booking_id"):
        from utils.storage.database import get_account_role

        return bool(
            interaction.user.id == game["owner_id"]
            and (
                get_account_role(str(interaction.user.id)) == "trainer"
                or (
                    game.get("booking_type") == "legend"
                    and get_account_role(str(interaction.user.id)) == "trainee"
                )
            )
        )
    return bool(interaction.user.id == game["owner_id"])


class SettingsView(discord.ui.View):
    def __init__(self, channel_id: int, owner_id: int, selected_rule: str | None = None, *, rules: list[str] | None = None):
        super().__init__(timeout=300)
        self.channel_id = channel_id
        self.owner_id = owner_id
        self.rules = list(rules) if rules is not None else list(RULE_LABELS)
        self.selected_rule = selected_rule if selected_rule in self.rules else (self.rules[0] if self.rules else None)
        self.refresh_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        game = get_game(self.channel_id)
        if interaction.user.id != self.owner_id or not game or not can_manage_room(interaction, game):
            await interaction.response.send_message("เปิดดูและแก้ Settings ได้เฉพาะเจ้าของห้องหรือ Admin", ephemeral=True)
            return False
        if game is None or game.get("started"):
            await interaction.response.send_message("ห้องนี้ไม่มีอยู่แล้วหรือเริ่มแข่งไปแล้ว", ephemeral=True)
            return False
        return True

    def refresh_components(self):
        self.clear_items()
        if self.selected_rule:
            self.add_item(RuleSelect(self))
            self.add_item(RuleValueSelect(self))
        self.add_item(CloseSettingsButton())

    def build_embed(self) -> discord.Embed:
        game = get_game(self.channel_id)
        if game is None:
            return discord.Embed(title="ไม่พบเกม", color=discord.Color.red())
        rules = game.get("game_rules", {})
        weather = str(rules.get("Weather", "none")).lower()
        fast_mode = str(game.get("mob_render_mode", os.getenv("MOB_RENDER_MODE", "detailed"))).lower() == "compact"
        embed = discord.Embed(
            title="Race Settings",
            description="เจ้าของห้องหรือ Admin สามารถเลือกกฎและค่าที่ต้องการจาก dropdown",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="AllowSkill", value="เปิด" if get_game_rule(game, "AllowSkill") else "ปิด", inline=True)
        embed.add_field(name="DreamMode", value="เปิด" if get_game_rule(game, "DreamMode") else "ปิด", inline=True)
        embed.add_field(name="NoDebuff", value="เปิด" if get_game_rule(game, "NoDebuff") else "ปิด", inline=True)
        embed.add_field(name="testNewBalance", value="เปิด" if get_game_rule(game, "testNewBalance") else "ปิด", inline=True)
        embed.add_field(name="Weather", value=WEATHER_LABELS.get(weather, weather), inline=True)
        embed.add_field(name="Fast Mode", value="เปิด · แสดงผลแบบข้อความ" if fast_mode else "ปิด · แสดงภาพผลทอย", inline=True)
        record_type = str(game.get("record_type", "practice")).lower()
        embed.add_field(name="ประเภทการแข่งขัน", value="Official" if record_type == "official" else "Practice", inline=True)
        embed.set_footer(text=f"กำลังแก้: {RULE_LABELS.get(self.selected_rule, self.selected_rule)}")
        return embed


class RuleSelect(discord.ui.Select):
    def __init__(self, parent_view: SettingsView):
        self.parent_view = parent_view
        options = [
            discord.SelectOption(label=RULE_LABELS[key], value=key, default=key == parent_view.selected_rule)
            for key in parent_view.rules
        ]
        super().__init__(placeholder="เลือก Setting ที่ต้องการแก้", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        self.parent_view.selected_rule = self.values[0]
        self.parent_view.refresh_components()
        await interaction.response.edit_message(embed=self.parent_view.build_embed(), view=self.parent_view)


class RuleValueSelect(discord.ui.Select):
    def __init__(self, parent_view: SettingsView):
        self.parent_view = parent_view
        game = get_game(parent_view.channel_id) or {}
        rule = parent_view.selected_rule
        if rule == "Weather":
            options = [discord.SelectOption(label=label, value=value) for value, label in WEATHER_LABELS.items()]
        elif rule == "FastMode":
            options = [
                discord.SelectOption(label="ปิด · แสดงภาพผลทอย", value="detailed"),
                discord.SelectOption(label="เปิด · แสดงผลแบบข้อความ", value="compact"),
            ]
        elif rule == "RaceType":
            options = [
                discord.SelectOption(label="Practice", value="practice"),
                discord.SelectOption(label="Official", value="official"),
            ]
        else:
            options = [discord.SelectOption(label="ปิด", value="false"), discord.SelectOption(label="เปิด", value="true")]
        super().__init__(placeholder="เลือกค่า", options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        game, error = _room_open(self.parent_view.channel_id)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        rule = self.parent_view.selected_rule
        if rule not in allowed_rules(interaction, game):
            if is_restricted_trainer(interaction):
                message = "Trainer ปรับได้เฉพาะสภาพอากาศและ Fast Mode"
            else:
                message = "ห้อง Debut และ Legend ล็อกสภาพอากาศและประเภทการแข่งขันไว้ตาม preset"
            await interaction.response.send_message(message, ephemeral=True)
            return
        value = self.values[0]
        if rule == "FastMode":
            game["mob_render_mode"] = value
        elif rule == "RaceType":
            success, result = set_race_record_type(self.parent_view.channel_id, value)
            if not success:
                await interaction.response.send_message(str(result), ephemeral=True)
                return
        else:
            success, result = set_game_rule(
                self.parent_view.channel_id,
                rule,
                value if rule == "Weather" else value == "true",
            )
            if not success:
                await interaction.response.send_message(str(result), ephemeral=True)
                return
        await interaction.response.edit_message(embed=self.parent_view.build_embed(), view=self.parent_view)


class CloseSettingsButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="ปิด Settings", style=discord.ButtonStyle.secondary, row=2)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content="ปิด Settings แล้ว", embed=None, view=None)


async def check_add_bot(interaction: discord.Interaction, channel_id: int, *, uma: bool = False) -> bool:
    """Shared permission check for every Add bot step. Sends the rejection itself."""
    game, error = _room_open(channel_id)
    if error:
        await interaction.response.send_message(error, ephemeral=True)
        return False
    if is_room_admin(interaction):
        return True
    if game.get("booking_id") and not can_manage_room(interaction, game):
        await interaction.response.send_message("เพิ่ม Bot ในห้องที่จองไว้ได้เฉพาะเจ้าของห้องหรือ Admin", ephemeral=True)
        return False
    if game.get("booking_type") == "debut":
        await interaction.response.send_message("ห้อง Debut ล็อก Mob ไว้ที่ Lv.2", ephemeral=True)
        return False
    if uma and is_restricted_trainer(interaction):
        await interaction.response.send_message("Trainer เพิ่มได้เฉพาะ Mob Rookie เท่านั้น", ephemeral=True)
        return False
    return True


class AddBotView(discord.ui.View):
    def __init__(self, channel_id: int, *, allow_uma: bool = True):
        super().__init__(timeout=180)
        self.channel_id = channel_id
        if not allow_uma:
            self.remove_item(self.add_uma)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_add_bot(interaction, self.channel_id)

    @discord.ui.button(label="Add Rookie", style=discord.ButtonStyle.primary, emoji="🤖")
    async def add_rookie(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="เลือกเลเวลของ Rookie ทั้ง 8 ตัว:",
            embed=None,
            view=RookieLevelView(self.channel_id),
        )

    @discord.ui.button(label="Add Uma", style=discord.ButtonStyle.success, emoji="🏇")
    async def add_uma(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await check_add_bot(interaction, self.channel_id, uma=True):
            return
        await interaction.response.edit_message(
            content=f"เลือกหน้า 1/{uma_page_count()} และตัวละคร Uma ที่ต้องการเพิ่ม:",
            embed=None,
            view=UmaPageView(self.channel_id),
        )

    @discord.ui.button(label="ยกเลิก", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="ปิดเมนู Add bot แล้ว", embed=None, view=None)


def level_options():
    return [discord.SelectOption(label=f"Level {level}", value=str(level)) for level in range(1, 9)]


class RookieLevelView(discord.ui.View):
    def __init__(self, channel_id: int):
        super().__init__(timeout=180)
        self.channel_id = channel_id
        self.add_item(RookieLevelSelect(channel_id))


class RookieLevelSelect(discord.ui.Select):
    def __init__(self, channel_id: int):
        self.channel_id = channel_id
        super().__init__(placeholder="เลือกระดับ Rookie 1–8", options=level_options())

    async def callback(self, interaction: discord.Interaction):
        if not await check_add_bot(interaction, self.channel_id):
            return
        level = int(self.values[0])
        game = get_game(self.channel_id)
        existing_ids = set(game["players"])
        added = []
        for preset_key in ROOKIE_PRESET_KEYS:
            success, message = add_mob_from_preset(self.channel_id, preset_key, level)
            if not success:
                await interaction.response.send_message(message, ephemeral=True)
                return
            added.append(message)
        rookie_players = [
            player
            for user_id, player in game["players"].items()
            if user_id not in existing_ids and player.get("is_mob")
        ]
        announcement = build_mob_join_embed(game, rookie_players[0])
        announcement.title = "🏇 Rookie ทั้ง 8 ตัวเข้าร่วมสนามแล้ว!"
        announcement.add_field(
            name="Rookie Bots",
            value="\n".join(
                f"• {player.get('display_name', player.get('username', 'Rookie'))}"
                for player in rookie_players
            ),
            inline=False,
        )
        await interaction.response.edit_message(
            content=f"เพิ่ม Rookie ทั้ง 8 ตัวที่ Level {level} แล้ว\n" + "\n".join(added),
            embed=None,
            view=None,
        )
        await interaction.channel.send(embed=announcement)


class UmaPageView(discord.ui.View):
    def __init__(self, channel_id: int, page: int = 0):
        super().__init__(timeout=180)
        self.channel_id = channel_id
        self.page = page
        start = page * UMA_PAGE_SIZE
        entries = UMA_PRESETS[start:start + UMA_PAGE_SIZE]
        self.add_item(UmaPresetSelect(channel_id, entries))
        self.add_item(UmaPageButton(channel_id, page, -1, disabled=page == 0))
        self.add_item(UmaPageButton(channel_id, page, 1, disabled=start + UMA_PAGE_SIZE >= len(UMA_PRESETS)))
        self.add_item(CancelAddBotButton())


class UmaPresetSelect(discord.ui.Select):
    def __init__(self, channel_id: int, entries):
        self.channel_id = channel_id
        options = [
            discord.SelectOption(label=(str(data.get("name") or "").strip() or key)[:100], value=key)
            for key, data in entries
        ]
        super().__init__(placeholder="เลือกตัวละคร Uma", options=options or [discord.SelectOption(label="ไม่มีตัวละคร", value="__none__")], disabled=not options)

    async def callback(self, interaction: discord.Interaction):
        if not await check_add_bot(interaction, self.channel_id, uma=True):
            return
        preset_key = self.values[0]
        if preset_key == "__none__":
            await interaction.response.send_message("ไม่พบตัวละครในหน้านี้", ephemeral=True)
            return
        preset = MOB_PRESETS[preset_key]
        await interaction.response.edit_message(
            content=f"เลือก **{preset['name']}** แล้ว เลือกระดับ 1–8:",
            embed=None,
            view=UmaLevelView(self.channel_id, preset_key, self.view.page),
        )


class UmaPageButton(discord.ui.Button):
    def __init__(self, channel_id: int, page: int, delta: int, *, disabled: bool = False):
        self.channel_id = channel_id
        self.page = page
        self.delta = delta
        label = "ก่อนหน้า" if delta < 0 else "หน้าถัดไป"
        super().__init__(label=label, style=discord.ButtonStyle.secondary, disabled=disabled, row=1)

    async def callback(self, interaction: discord.Interaction):
        _, error = _room_open(self.channel_id)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return
        page_count = uma_page_count()
        next_page = min(page_count - 1, max(0, self.page + self.delta))
        await interaction.response.edit_message(
            content=f"เลือกหน้า {next_page + 1}/{page_count} และตัวละคร Uma ที่ต้องการเพิ่ม:",
            view=UmaPageView(self.channel_id, next_page),
        )


class UmaLevelView(discord.ui.View):
    def __init__(self, channel_id: int, preset_key: str, page: int = 0):
        super().__init__(timeout=180)
        self.channel_id = channel_id
        self.preset_key = preset_key
        self.add_item(UmaLevelSelect(channel_id, preset_key))
        self.add_item(ReturnToUmaPageButton(channel_id, page))


class UmaLevelSelect(discord.ui.Select):
    def __init__(self, channel_id: int, preset_key: str):
        self.channel_id = channel_id
        self.preset_key = preset_key
        super().__init__(placeholder="เลือกระดับ 1–8", options=level_options())

    async def callback(self, interaction: discord.Interaction):
        if not await check_add_bot(interaction, self.channel_id, uma=True):
            return
        success, message = add_mob_from_preset(self.channel_id, self.preset_key, int(self.values[0]))
        if not success:
            await interaction.response.edit_message(content=f"เพิ่มไม่สำเร็จ: {message}", embed=None, view=self.view)
            return
        game = get_game(self.channel_id)
        mob_id = next(reversed(game["players"]))
        mob = game["players"][mob_id]
        await interaction.response.edit_message(content=message, embed=None, view=None)
        await interaction.channel.send(embed=build_mob_join_embed(game, mob))


class ReturnToUmaPageButton(discord.ui.Button):
    def __init__(self, channel_id: int, page: int):
        self.channel_id = channel_id
        self.page = page
        super().__init__(label="กลับไปเลือกตัวละคร", style=discord.ButtonStyle.secondary, row=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(
            content=f"เลือกหน้า {self.page + 1}/{uma_page_count()} และตัวละคร Uma ที่ต้องการเพิ่ม:",
            view=UmaPageView(self.channel_id, self.page),
        )


class CancelAddBotButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="ยกเลิก", style=discord.ButtonStyle.danger, row=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content="ปิดเมนู Add bot แล้ว", embed=None, view=None)
