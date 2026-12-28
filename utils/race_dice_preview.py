from pathlib import Path
from io import BytesIO
import os
import math
from PIL import Image, ImageDraw, ImageFont
from utils.race.wit import build_single_wit_regen_text
from utils.race.runtime_stamina import format_runtime_stamina
from utils.race.result_display import format_bonus_display, format_stamina_line
import aiohttp
from utils.profile_images import localize_self_hosted_url
import re
from collections import OrderedDict
from functools import lru_cache

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"

BG_PATH = ASSETS_DIR / "race_dice_preview_bg.png"
FONT_PATH = ASSETS_DIR / "fonts" / "Prompt-Bold.ttf"

ICON_MAP = {
    "Speed": ASSETS_DIR / "stats_icon/utx_ico_obtain_00.png",
    "Stamina": ASSETS_DIR / "stats_icon/utx_ico_obtain_01.png",
    "Power": ASSETS_DIR / "stats_icon/utx_ico_obtain_02.png",
    "Gut": ASSETS_DIR / "stats_icon/utx_ico_obtain_03.png",
    "Velocity": ASSETS_DIR / "skill_icons/Velocity.png",
    "Navigation": ASSETS_DIR / "skill_icons/Navigation.png",
    "Block": ASSETS_DIR / "icons" / "block_icon.png",
}

DEFAULT_IMAGE = BASE_DIR / "assets" / "characters" / "mob_01.webp"
# Bounded LRU: keys include file mtimes, so an unbounded dict kept every old
# avatar version (full RGBA bitmaps) alive for the life of the process.
_REMOTE_IMAGE_CACHE: "OrderedDict[str, Image.Image]" = OrderedDict()
_REMOTE_IMAGE_CACHE_MAX = 12
# The largest area a character image is drawn into.
_CHARACTER_SIZE = (480, 500)


def _cache_get(key: str) -> Image.Image | None:
    image = _REMOTE_IMAGE_CACHE.get(key)
    if image is not None:
        _REMOTE_IMAGE_CACHE.move_to_end(key)
    return image


def _cache_put(key: str, image: Image.Image) -> None:
    _REMOTE_IMAGE_CACHE[key] = image
    _REMOTE_IMAGE_CACHE.move_to_end(key)
    while len(_REMOTE_IMAGE_CACHE) > _REMOTE_IMAGE_CACHE_MAX:
        _REMOTE_IMAGE_CACHE.popitem(last=False)


def _open_rgba(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGBA")


def _shrink_to_cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    scale = max(size[0] / image.width, size[1] / image.height)
    if scale >= 1:
        return image
    target = (round(image.width * scale), round(image.height * scale))
    return image.resize(target, Image.LANCZOS)


# Only for the background and icons: character images are too big to keep.
@lru_cache(maxsize=64)
def _load_local_rgba(path: str, modified_at_ns: int = 0) -> Image.Image:
    return Image.open(path).convert("RGBA")


@lru_cache(maxsize=8)
def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(FONT_PATH), size)
    except OSError:
        return ImageFont.load_default()


async def load_image_url(path_or_url):
    try:
        if not path_or_url:
            raise ValueError("empty image path")

        path_or_url = localize_self_hosted_url(str(path_or_url))
        cached = _cache_get(path_or_url)
        if cached is not None:
            return cached.copy()

        # Decoded on every render: a few ms each, instead of ~1 MB kept per image.
        local_path = Path(path_or_url)
        if local_path.exists():
            return _open_rgba(local_path)

        # URL
        if path_or_url.startswith(("http://", "https://")):
            timeout = aiohttp.ClientTimeout(total=8)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(path_or_url) as resp:
                    if resp.status != 200:
                        raise ValueError(f"HTTP {resp.status}")

                    data = await resp.read()
                    image = Image.open(BytesIO(data)).convert("RGBA")
                    image = _shrink_to_cover(image, _CHARACTER_SIZE)
                    _cache_put(path_or_url, image)
                    return image.copy()

        raise ValueError(f"invalid image path: {path_or_url}")

    except Exception as e:
        if DEFAULT_IMAGE.exists():
            return _open_rgba(DEFAULT_IMAGE)

        # fallback สุดท้าย: สร้างรูปโปร่งใส กัน crash
        return Image.new("RGBA", (512, 512), (0, 0, 0, 0))


def draw_text_with_underline(
    draw, xy, text, font, fill, underline_offset=5, thickness=3
):
    x, y = xy

    # วาดข้อความ
    draw.text((x, y), text, font=font, fill=fill)

    # วัดขนาดข้อความ
    bbox = draw.textbbox((x, y), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]

    # วาดเส้นใต้
    underline_y = y + text_height + underline_offset

    draw.line((x, underline_y, x + text_width, underline_y), fill=fill, width=thickness)


def crop_cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    img = img.convert("RGBA")
    tw, th = size
    sw, sh = img.size

    scale = max(tw / sw, th / sh)
    nw, nh = int(sw * scale), int(sh * scale)

    img = img.resize((nw, nh), Image.LANCZOS)

    left = (nw - tw) // 2
    top = (nh - th) // 2

    return img.crop((left, top, left + tw, top + th))


def draw_text_outline(
    draw, xy, text, font, fill, outline=(255, 255, 255), width=3, anchor="la"
):
    x, y = xy
    for dx in range(-width, width + 1):
        for dy in range(-width, width + 1):
            if dx or dy:
                draw.text(
                    (x + dx, y + dy), text, font=font, fill=outline, anchor=anchor
                )
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def paste_icon(card: Image.Image, path: Path, pos, size):
    icon = _load_local_rgba(str(path.resolve())).resize(size, Image.LANCZOS)
    card.paste(icon, pos, icon)


def draw_debug_grid(draw):
    for x in range(0, 1500, 50):
        draw.line((x, 0, x, 800), fill=(255, 0, 0, 90), width=1)
        draw.text((x + 2, 2), str(x), fill=(255, 0, 0))

    for y in range(0, 800, 50):
        draw.line((0, y, 1500, y), fill=(0, 0, 255, 90), width=1)
        draw.text((2, y + 2), str(y), fill=(0, 0, 255))


def parse_display_text(text: str):
    tokens = []

    # split ด้วย __ __ และ emoji
    pattern = r"(__.*?__|<:.*?:\d+>|Speed|Power|Gut|Velocity|Navigation|Stamina|Block)"
    parts = re.split(pattern, text)

    for part in parts:
        if not part:
            continue

        # underline
        if part.startswith("__") and part.endswith("__"):
            tokens.append(("underline", part[2:-2]))

        # discord emoji
        elif part.startswith("<:"):
            name = part.split(":")[1]
            tokens.append(("icon", name))

        elif part in ICON_MAP:
            tokens.append(("icon", part))

        else:
            tokens.append(("text", part))

    return tokens


def combine_race_velocity_bonus(text: str) -> str:
    """Show race and skill velocity bonuses under one icon in the run image."""
    pattern = re.compile(r"(?<!\S)([+-]\d+)(RACE|<:Velocity:\d+>|Velocity)(?=\s|$)")
    matches = list(pattern.finditer(text))
    if not any(match.group(2) == "RACE" for match in matches):
        return text
    total = sum(int(match.group(1)) for match in matches)
    icon = next(
        (match.group(2) for match in matches if match.group(2) != "RACE"), "Velocity"
    )
    first = matches[0]
    parts = [text[: first.start()], f"{total:+d}{icon}"]
    last_end = first.end()
    for match in matches[1:]:
        parts.append(text[last_end : match.start()])
        last_end = match.end()
    parts.append(text[last_end:])
    return " ".join("".join(parts).split())


def sort_dice_display(display: str) -> str:
    """Sort the dice preview from highest to lowest while keeping keep marks."""
    dice = [part.strip() for part in str(display or "").split(",") if part.strip()]

    def dice_value(part: str) -> int:
        try:
            return int(part.strip("_"))
        except ValueError:
            return -1

    return " , ".join(sorted(dice, key=dice_value, reverse=True))


def draw_rich_text(card, draw, base_pos, tokens, font, color, icon_size=42):
    x, y = base_pos

    for t_type, value in tokens:
        if t_type == "text":
            draw.text((x, y), value, font=font, fill=color)
            bbox = draw.textbbox((x, y), value, font=font)
            x += bbox[2] - bbox[0]

        elif t_type == "underline":
            draw.text((x, y), value, font=font, fill=color)

            bbox = draw.textbbox((x, y), value, font=font)
            w = bbox[2] - bbox[0]

            underline_y = y + icon_size + 8
            draw.line((x, underline_y, x + w, underline_y), fill=color, width=3)
            x += w

        elif t_type == "icon":
            icon_path = ICON_MAP.get(value)

            if icon_path and icon_path.exists():
                icon = (
                    Image.open(icon_path)
                    .convert("RGBA")
                    .resize((icon_size, icon_size), Image.LANCZOS)
                )
                icon_offset = max(2, icon_size // 10)
                card.paste(icon, (x + icon_offset, y + icon_offset), icon)
                x += icon_size + icon_offset * 2
            else:
                fallback = value
                draw.text((x, y), fallback, font=font, fill=color)
                bbox = draw.textbbox((x, y), fallback, font=font)
                x += bbox[2] - bbox[0]


def draw_sun_icon(draw, center_x: int, center_y: int):
    """Draw a small emoji-style sun using Pillow shapes for font portability."""
    ray_color = (232, 142, 22)
    center_color = (255, 207, 64)
    for start, end in (
        ((center_x, center_y - 14), (center_x, center_y - 10)),
        ((center_x, center_y + 10), (center_x, center_y + 14)),
        ((center_x - 14, center_y), (center_x - 10, center_y)),
        ((center_x + 10, center_y), (center_x + 14, center_y)),
        ((center_x - 10, center_y - 10), (center_x - 7, center_y - 7)),
        ((center_x + 10, center_y - 10), (center_x + 7, center_y - 7)),
        ((center_x - 10, center_y + 10), (center_x - 7, center_y + 7)),
        ((center_x + 10, center_y + 10), (center_x + 7, center_y + 7)),
    ):
        draw.line((start, end), fill=ray_color, width=4)
    draw.ellipse(
        (center_x - 9, center_y - 9, center_x + 9, center_y + 9),
        fill=center_color,
        outline=ray_color,
        width=2,
    )


async def create_race_dice_preview(
    *,
    game_player: dict,
    result: dict,
    payload: dict,
    path_label: str,
    character_image_url: str,
    sunny_overlay: bool | None = None,
):
    if sunny_overlay is None:
        sunny_overlay = (payload.get("game") or {}).get("weather") == "sunny" or int(
            result.get("weather_stamina_cost", 0) or 0
        ) > 0
    card = _load_local_rgba(str(BG_PATH.resolve())).copy()
    draw = ImageDraw.Draw(card)

    font_big = _font(58)
    font_mid = _font(42)
    font_dice = _font(36)
    font_small = _font(30)
    font_score = _font(92)

    brown = (112, 70, 35)
    green = (105, 178, 45)
    white = (255, 255, 255)

    # ===== left character image =====
    LEFT_POS = (0, 0)
    LEFT_SIZE = (480, 500)

    char_img = await load_image_url(character_image_url)
    char_img = crop_cover(char_img, LEFT_SIZE)
    card.paste(char_img, LEFT_POS, char_img)

    # ===== left text =====
    phase = result.get("phase", "?")
    turn = result.get("turn", "?")
    distance_color = (
        "In Pack" if result.get("distance_color", "White") == "Gold" else "Off Pack"
    )
    style = game_player.get("style", "-")

    draw_text_outline(
        draw,
        (90, 20),
        f"{phase}",
        font_score,
        fill=(255, 205, 80),
        outline=(80, 45, 20),
        width=4,
        anchor="ra",
    )

    draw_text_outline(
        draw,
        (100, 85),
        f"/{turn}",
        font_mid,
        fill=white,
        outline=(80, 45, 20),
        width=4,
    )

    draw_text_outline(
        draw,
        (30, 400),
        style,
        font_big,
        fill=white,
        outline=(80, 45, 20),
        width=4,
    )

    draw_text_outline(
        draw,
        (345, 370),
        "คะแนน",
        font_small,
        fill=white,
        outline=(80, 45, 20),
        width=3,
    )

    newscore = payload["new_score"]
    draw_text_outline(
        draw,
        (435, 405),
        str(newscore),
        font_big,
        fill=white,
        outline=(80, 45, 20),
        width=4,
        anchor="ra",
    )

    # ===== right content =====
    current_speed = math.floor(game_player.get("current_max_speed", 0))

    draw.text(
        (520, 30),
        f"ความเร็วปัจจุบัน {current_speed}",
        font=font_big,
        fill=green,
    )

    total = result.get("total", 0)
    draw.text(
        (1325, 18),
        str(total),
        font=font_score,
        fill=brown,
        anchor="ra",
    )

    current_lane = int(
        game_player.get("current_lane", game_player.get("entry_number", 1)) or 1
    )
    draw.text(
        (520, 100),
        f"{path_label} / {distance_color} / lane {current_lane}",
        font=font_mid,
        fill=brown,
    )

    # dice breakdown
    display = sort_dice_display(result.get("display", ""))
    bonus = format_bonus_display(
        result.get("dice_preview_bonus_display", result.get("bonus_display", "")),
        block_label="Block",
    )
    bonus = combine_race_velocity_bonus(bonus)

    draw_rich_text(
        card,
        draw,
        (520, 160),
        parse_display_text(display),
        font_dice,
        brown,
        icon_size=36,
    )

    draw_rich_text(
        card,
        draw,
        (520, 225),
        parse_display_text(bonus),
        font_dice,
        brown,
        icon_size=36,
    )

    # stamina
    current_stamina = int(game_player.get("stamina_left", 0) or 0)
    stamina_drain = int(game_player.get("last_stamina_drain", 0) or 0)
    sta_text = (
        f"{current_stamina} (-{stamina_drain})"
        if stamina_drain > 0
        else str(current_stamina)
    )
    sta_text = format_stamina_line(
        sta_text,
        drafting_active=bool(
            result.get("drafting_active", game_player.get("drafting_active", False))
        ),
    )
    sun_marker = f"(-{stamina_drain})" if sunny_overlay and stamina_drain > 0 else None
    if sun_marker and sun_marker in sta_text:
        prefix, suffix = sta_text.split(sun_marker, 1)
        draw.text((595, 340), prefix, font=font_mid, fill=brown)
        prefix_width = draw.textlength(prefix, font=font_mid)
        drain_text = f"(-{stamina_drain}"
        drain_x = 595 + prefix_width
        draw.text((drain_x, 340), drain_text, font=font_mid, fill=brown)
        sun_x = int(drain_x + draw.textlength(drain_text, font=font_mid) + 17)
        draw_sun_icon(draw, sun_x, 362)
        closing_x = sun_x + 18
        draw.text((closing_x, 340), ")", font=font_mid, fill=brown)
        suffix_x = closing_x + draw.textlength(")", font=font_mid)
        draw.text((suffix_x, 340), suffix, font=font_mid, fill=brown)
    else:
        draw.text((595, 340), sta_text, font=font_mid, fill=brown)

    # wit mana
    wit_text = build_single_wit_regen_text(game_player)

    draw.text((595, 415), f"{wit_text} pt.", font=font_mid, fill=brown)

    # reroll
    draw.text(
        (1130, 400), str(game_player.get("reroll_left", 0)), font=font_mid, fill=brown
    )
    draw.text(
        (1245, 400),
        str(game_player.get("wit_reroll_left", 0)),
        font=font_mid,
        fill=brown,
    )

    # draw_debug_grid(draw)

    if sunny_overlay:
        # Add a light orange tint while keeping the artwork visible.
        overlay = Image.new("RGBA", card.size, (255, 119, 0, 35))
        card = Image.alpha_composite(card, overlay)
    elif (payload.get("game") or {}).get("weather") == "snowy":
        # Same light tint as sunny weather, in a cold blue.
        overlay = Image.new("RGBA", card.size, (60, 150, 255, 35))
        card = Image.alpha_composite(card, overlay)

    return card
