from utils.icon_presets import SKILL_ICONS

# Selected at startup using BOT_EMOJI_SET (main or test).  Existing presets use
# the rare variants; the lowercase keys are reserved for common skill presets.
RARE_ICON_KEYS = {
    "Concentration": "Concentration_rare",
    "Acceleration": "Acceleration_rare",
    "Velocity": "Velocity_rare",
    "Passive": "Passive_rare",
    "Navigation": "Navigation_rare",
    "Recovery": "Recovery_rare",
    "DecreaseVelocity": "DecreaseVelocity_rare",
    "ReduceSTA": "ReduceSTA_rare",
    "LookUp": "LookUp_rare",
    "Blind": "Blind_rare",
}

COMMON_ICON_KEYS = {
    "acceleration": "Acceleration",
    "velocity": "Velocity",
    "stamina": "Recovery",
    "navigation": "Navigation",
    "passive": "Passive",
}

ICON = {
    **SKILL_ICONS,
    **{
        rare_key: SKILL_ICONS[icon_key] for icon_key, rare_key in RARE_ICON_KEYS.items()
    },
    **{
        common_key: SKILL_ICONS[icon_key]
        for common_key, icon_key in COMMON_ICON_KEYS.items()
    },
}

ICON_URL = {
    "Concentration_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292466570100956/Concentration.png?ex=6a567e21&is=6a552ca1&hm=ba72a3078b0e0cd3cc9ba5128a8280d78bfb14de88c696fe40855a455a597a97&=&format=webp&quality=lossless&width=240&height=240",
    "Acceleration_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292465185722469/Acceleration.png?ex=6a567e20&is=6a552ca0&hm=5887f9dfc6348323c2e75c277470052d38bf9d8f15d50b9e84182107fdf32f67&=&format=webp&quality=lossless&width=240&height=240",
    "Velocity_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292464552640652/Velocity.png?ex=6a567e20&is=6a552ca0&hm=cdec2ebfd23657a87bdcecbfd11d1c8dfd528917561d628b792825a64d017add&=&format=webp&quality=lossless&width=240&height=240",
    "Passive_rare": "https://cdn.discordapp.com/attachments/697810514448744448/1543574020023128115/Passive.png?ex=6a955cd4&is=6a940b54&hm=b50e5dd13c0a5e306d9faa48953d051cdf73d6bb89838d87b3b4baca5ce73766",
    "passive": "https://cdn.discordapp.com/attachments/697810514448744448/1543574020023128115/Passive.png?ex=6a955cd4&is=6a940b54&hm=b50e5dd13c0a5e306d9faa48953d051cdf73d6bb89838d87b3b4baca5ce73766",
    "Navigation_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292468520321267/Navigation.png?ex=6a567e21&is=6a552ca1&hm=bd100dd98982668b999927406c724fdc5cc8d68c2e366286ee9446d03a85b545&=&format=webp&quality=lossless&width=240&height=240",
    "Recovery_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292463436693565/Recovery.png?ex=6a567e20&is=6a552ca0&hm=a8f676d62e27898fcfe21a282a019de5585a298635afa011ec96b472c97f56e1&=&format=webp&quality=lossless&width=240&height=240",
    "DecreaseVelocity_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292466993467513/DecreaseVelocity.png?ex=6a567e21&is=6a552ca1&hm=a12f7f4f7803e42dded5b924be383355dc1bd0861067e8018cd67822bce2f9d7&=&format=webp&quality=lossless&width=240&height=240",
    "ReduceSTA_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292463990472745/ReduceSTA.png?ex=6a567e20&is=6a552ca0&hm=4440cdf2afbcada9225a656eb455334b54e5a8c4fe7bd2377b9c945279ef27ee&=&format=webp&quality=lossless&width=240&height=240",
    "LookUp_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292467794837644/LookUp.png?ex=6a567e21&is=6a552ca1&hm=3b9ea7d0b5969d7c01acbc51b002861014736acf8e78404dfd1402fa01b6b369&=&format=webp&quality=lossless&width=240&height=240",
    "Blind_rare": "https://media.discordapp.net/attachments/697810514448744448/1526292465932566711/Blind.png?ex=6a567e21&is=6a552ca1&hm=5600daab0bbce3ea5864c631eebd5c9e4ea47eae2ebae7b97fc421579841e383&=&format=webp&quality=lossless&width=240&height=240",
    "UniqueVelocity": "https://media.discordapp.net/attachments/697810514448744448/1526293634964787290/UniqueSkillVelocity.png?ex=6a567f37&is=6a552db7&hm=5e684019a190cc2ac0ac7af155d6b3e6407e5393132151b037b8c0d85ff0804d&=&format=webp&quality=lossless&width=240&height=240",
    "UniqueAcceleration": "https://media.discordapp.net/attachments/697810514448744448/1526293634671050953/UniqueSkillAcceleration.png?ex=6a567f37&is=6a552db7&hm=1b6f28a0127dea9deb384c6de4deacb21fca958325aff0cc6c663b44b5fdf5af&=&format=webp&quality=lossless&width=240&height=240",
    "velocity": "https://media.discordapp.net/attachments/697810514448744448/1550789849022464060/velocity_common.png?ex=6aaf9d18&is=6aae4b98&hm=a9f19f91c2533a2c162d872312d4659b7e9bc777533afb4c4019d806ea04dca9&=&format=webp&quality=lossless",
    "acceleration": "https://media.discordapp.net/attachments/697810514448744448/1550789849685172274/acceleration_common.png?ex=6aaf9d18&is=6aae4b98&hm=f37c89fa4aa1a9a20c58b298a88af12bfcd8d82ff151789db567ee9f0e75f27f&=&format=webp&quality=lossless",
    "stamina": "https://media.discordapp.net/attachments/697810514448744448/1550789850221776916/stamina_common.png?ex=6aaf9d18&is=6aae4b98&hm=074c4f6b4e8abc3bbe07487c908cd6239e197e42a49b1a814d503536be81630f&=&format=webp&quality=lossless",
    "navigation": "https://media.discordapp.net/attachments/697810514448744448/1550789850792326144/navigation_common.png?ex=6aaf9d18&is=6aae4b98&hm=3b9ea7d0b5969d7c01acbc51b002861014736acf8e78404dfd1402fa01b6b369&=&format=webp&quality=lossless",
}


def get_skill_rarity(skill: dict) -> str:
    """Classify skill variants using the catalog's established icon naming."""
    icon = str(skill.get("icon") or "")
    if icon.startswith("Unique"):
        return "unique"
    if icon.endswith("_rare"):
        return "rare"
    return "common"


EFFECT_TYPES = {
    "cap_floor",
    "modify_roll_cap_floor",
    "modify_velocity",  # เพิ่มผลรวมตอนวิ่งครั้งนี้
    "modify_roll_floor",  # เพิ่มแต้มต่ำสุดลูกเต๋า
    "modify_roll_cap",  # เพิ่ม/ลดแต้มสูงสุดลูกเต๋า
    "add_dkh",  # เพิ่ม d และ kh พร้อมกัน
    "add_d",  # เพิ่มจำนวนลูกเต๋า
    "add_kh",  # เพิ่มจำนวนลูกที่เลือก
    "recover_stamina",  # เพิ่ม STA
    "reduce_stamina",  # ลด STA เป้าหมาย
    "flat_total",  # เพิ่ม/ลด score ทันที
    "modify_gold_range",  # เพิ่มระยะนับ Gold
    "modify_enemy_gold_range",  # ลดระยะนับ Gold ของศัตรู
    "apply_debuff_next_turn",  # debuff เทิร์นหน้า
    "apply_buff_next_turn",  # buff เทิร์นหน้า
    "block_reroll",  # ห้าม reroll
    "force_path_bonus",  # เปลี่ยนผลของ path
    "modify_current_speed",  # เพิ่ม current speed โดยตรง
    "add_race_velocity_bonus",  # โบนัสความเร็วสะสมตลอดการแข่งขัน
    "reduce_block_penalty",
    "modify_current_speed_delta",  # ปรับ current speed แบบเพิ่ม/ลดตรง ๆ
    "modify_race_stats",  # ปรับ stat เฉพาะการแข่งขันนี้
    "resolve_pending_lane_now",
    "activate_random_equipped_skills",
}

SKILL_TAG_OPTIONS = [
    ("all", "ทั้งหมด"),
    ("corner", "สกิลทางโค้ง"),
    ("straight", "สกิลทางตรง"),
    ("uphill", "สกิลขึ้นเนิน"),
    ("downhill", "สกิลลงเนิน"),
    ("velocity", "เพิ่มความเร็ว"),
    ("acceleration", "เพิ่มความเร่ง"),
    ("recovery", "ฟื้นฟู Stamina"),
    ("debuff", "สกิลแดง ดีบัฟ"),
    ("vision", "สกิลมองทาง"),
    ("front", "แผนวิ่ง Front"),
    ("pace", "แผนวิ่ง Pace"),
    ("late", "แผนวิ่ง Late"),
    ("end", "แผนวิ่ง End"),
    ("start", "ช่วง Early Race"),
    ("mid_race", "ช่วง Mid Race"),
    ("late_race", "ช่วง Late Race"),
    ("unique", "Unique Skill"),
]

# Skill browsing has two independent taxonomies. Aptitude describes where a
# skill can be used; detail describes its effect or activation characteristic.
# The game still evaluates the original trigger/tags fields.
SKILL_APTITUDE_OPTIONS = [
    ("all", "ทั้งหมด"),
    ("turf", "สนามหญ้า"),
    ("dirt", "สนามดิน"),
    ("sprint", "ระยะสั้น"),
    ("mile", "ระยะไมล์"),
    ("medium", "ระยะกลาง"),
    ("long", "ระยะไกล"),
    ("front", "แผนวิ่ง Front"),
    ("pace", "แผนวิ่ง Pace"),
    ("late", "แผนวิ่ง Late"),
    ("end", "แผนวิ่ง End"),
]

# Detail lists what a skill does, worded like the effect text on its card.
SKILL_DETAIL_OPTIONS = [
    ("all", "ทุกผลของสกิล"),
    ("velocity", "เพิ่มผลรวมการวิ่ง"),
    ("roll_bonus", "เพิ่มโบนัสคะแนนทอย"),
    ("acceleration", "เร่งความเร็วปัจจุบัน"),
    ("speed_cap", "เพิ่มเพดานความเร็ว"),
    ("burst", "เพิ่มจำนวนลูกเต๋า"),
    ("cap_boost", "เพิ่มแต้มสูงสุด/ขั้นต่ำลูกเต๋า"),
    ("stats", "เพิ่ม Stats ในการแข่ง"),
    ("recovery", "ฟื้นฟู Stamina"),
    ("vision", "เพิ่มระยะ In Pack"),
    ("positioning", "เปลี่ยนเลน"),
    ("speed_down", "ลด CurrentSpeed เป้าหมาย"),
    ("stamina_drain", "ลด Stamina เป้าหมาย"),
    ("blind", "ลดระยะ In Pack ศัตรู"),
    ("rush", "บังคับเป้าหมายใช้ Rush"),
]

_STYLE_TO_APTITUDE = {"Front": "front", "Pace": "pace", "Late": "late", "End": "end"}
_EFFECT_TO_DETAIL = {
    "modify_velocity": {"velocity"},
    "add_race_velocity_bonus": {"roll_bonus"},
    "modify_current_speed": {"acceleration"},
    "modify_speed_cap": {"speed_cap"},
    "add_d": {"burst"},
    "add_kh": {"burst"},
    "add_dkh": {"burst"},
    "cap_floor": {"cap_boost"},
    "modify_roll_cap_floor": {"cap_boost"},
    "modify_roll_floor": {"cap_boost"},
    "modify_race_stats": {"stats"},
    # Healing always applies to the user, whatever the skill targets.
    "recover_stamina": {"recovery"},
    "self_heal_stamina": {"recovery"},
    "modify_gold_range": {"vision"},
    "modify_gold_lane_range": {"vision"},
    "resolve_pending_lane_now": {"positioning"},
    "modify_enemy_gold_range": {"blind"},
    "modify_enemy_gold_lane_range": {"blind"},
    "force_rush": {"rush"},
}


def _effect_categories(effect: dict, targets_self: bool) -> set[str]:
    """Categories describing what one effect actually does in a race."""
    effect_type = effect.get("type")
    value = effect.get("value") or 0

    # These three depend on who is affected or on the sign of the value.
    if effect_type == "modify_current_speed_delta":
        return {"acceleration"} if value > 0 else {"speed_down"}
    if effect_type == "modify_roll_cap":
        return {"cap_boost"} if value > 0 else set()
    if effect_type == "reduce_stamina":
        return set() if targets_self else {"stamina_drain"}
    return _EFFECT_TO_DETAIL.get(effect_type, set())


def get_skill_category_groups(skill: dict) -> dict[str, list[str]]:
    """Return stable aptitude/detail categories for a skill preset.

    Categories come from effects and trigger rather than from ``tags``, which
    drive game rules and AI scoring.
    """
    trigger = skill.get("trigger", {})
    effects = skill.get("effects", [])
    aptitude = set()
    detail = set()

    for source in (trigger, *((effect.get("condition") or {}) for effect in effects)):
        track = str(source.get("track", "")).lower()
        if track in {"turf", "dirt"}:
            aptitude.add(track)
        distance = str(source.get("distance_type", "")).lower()
        if distance in {"sprint", "mile", "medium", "long"}:
            aptitude.add(distance)
        style = _STYLE_TO_APTITUDE.get(source.get("style"))
        if style:
            aptitude.add(style)

    targets_self = skill.get("target", {}).get("scope", "self") == "self"
    for effect in effects:
        detail |= _effect_categories(effect, targets_self)

    return {
        "aptitude": [key for key, _ in SKILL_APTITUDE_OPTIONS if key in aptitude],
        "detail": [key for key, _ in SKILL_DETAIL_OPTIONS if key in detail],
    }


TRIGGER_SCHEMA = {
    "path_type": None,
    "style": None,
    "turn_min": None,
    "last_turn": None,
    "turn_max": None,
    "phase_min": None,
    "phase_max": None,
    "lastspurt": None,
    "last_corner": None,
    "distance_color": None,
    "position_group": None,
    "not_front": None,
    "distance_type": None,
    "track": None,
    "target_distance_min": None,
    "target_distance_max": None,
    "front_blocked": None,
    "nearby_uma_count": None,
    "skill_use_count_min": None,
    "used_rush": None,
    "base_stats_min": None,
}

TARGET_SCHEMA = {
    "scope": "self",  # self / nearest_front / nearest_back / all_front / all_back / random_enemy
    "limit": 1,
    "same_lane_only": None,
}

from utils.skill.presets import SKILLS
