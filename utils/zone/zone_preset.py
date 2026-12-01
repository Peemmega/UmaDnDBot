ZONE_FIELDS = (
    "flat",
    "add_dkh",
    "cap_floor",
    "self_heal_stamina",
    "modify_current_speed",
    "race_speed",
    "reduce_block_penalty",
)

DEFAULT_ZONE_IMAGE = "https://media.discordapp.net/attachments/697810514448744448/1495378081085657162/tm_zone.gif"

ZONE_IMAGE_PRESET = {
    "tm_opera": "https://media.discordapp.net/attachments/697810514448744448/1495378081085657162/tm_zone.gif",
    "tamamo_cross": "https://media.discordapp.net/attachments/1494733536656097340/1495420048062546122/tamamo-tamamocross.gif?ex=69e62df3&is=69e4dc73&hm=7f1896cd43375c4a4cc6087a0dd72e3dc434ecd7d365ba76bb9acced6bf52927&=&width=747&height=422",
    "agnes_tech": "https://media.discordapp.net/attachments/1494733536656097340/1495422476195463249/agnes-tachyon-watch-me-run.gif?ex=69e63035&is=69e4deb5&hm=d87aa97763cde7b148bc8f62ac29acd29866b808cdf157fd9958fd0eceb15112&=&width=561&height=317",
    "oguri_cap": "https://media.discordapp.net/attachments/1494733536656097340/1495423631050932345/umamusume-cinderella-gray.gif?ex=69e63149&is=69e4dfc9&hm=efc429c56cafcf5bc7a4fb35683dfdd4a08f18c696280960c92ba7cec8afe441&=&width=561&height=317",
    "dicta_striker": "https://media.discordapp.net/attachments/1494733536656097340/1495423998337617922/uma-musume-cinderella-gray.gif?ex=69e631a0&is=69e4e020&hm=7bfaa234ef86619864d4457f8f4c56b467ffa3923178ca2d89e18e4b2a280a84&=&width=561&height=320",
    "obey_your_master": "https://media.discordapp.net/attachments/1494733536656097340/1495424210129129573/obey-your-master-umamusume.gif?ex=69e631d3&is=69e4e053&hm=198642c5eab9cfb54f07b4d7ba9f1d23dbdf3240a7751ed9a92393ab44222165&=&width=561&height=317",
    "jungle_pocket": "https://media.discordapp.net/attachments/1494733536656097340/1495425409184174191/uma-musume-anime.gif?ex=69e632f1&is=69e4e171&hm=621a4f3ffb8053eee63d14e62ac6ed635030c9657a50126821b1ce31bcccef54&=&width=560&height=237",
}

ZONE_POINT_COST = {
    "flat": 1,
    "add_dkh": 1,
    "cap_floor": 1,
    "self_heal_stamina": 1,
    "modify_current_speed": 1,
    "race_speed": 1,
    "reduce_block_penalty": 1,
}

# Each Zone item can be picked at most this many times.
ZONE_MAX_PER_FIELD = 3

ZONE_VALUE = {
    "flat": 20,
    "add_dkh": 1,
    "cap_floor": 3,
    "self_heal_stamina": 10,
    "modify_current_speed": 1,
    "race_speed": 2,
    "reduce_block_penalty": 10,
}

DEFAULT_ZONE = {
    "name": "Default Zone",
    "image_url": "",
    "points": 5,
    "build": {
        "flat": 0,
        "add_dkh": 0,
        "cap_floor": 0,
        "self_heal_stamina": 0,
        "modify_current_speed": 0,
        "race_speed": 0,
        "reduce_block_penalty": 0,
    }
}


def normalize_zone_build(build: dict | None) -> dict:
    """Auto-correct missing Zone fields to zero, including future additions."""
    build = build or {}
    shared_cap_floor = int(build.get("cap_floor", 0))
    legacy_floor = int(build.get("floor", 0))
    legacy_cap = int(build.get("cap", 0))
    normalized = {field: int(build.get(field, 0)) for field in ZONE_FIELDS}
    normalized["cap_floor"] = shared_cap_floor + legacy_floor + legacy_cap
    return normalized
