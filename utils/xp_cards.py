import asyncio
import io
import os
import unicodedata

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps


WHITE = (255, 255, 255)
GREY = (185, 215, 235)
GOLD = (255, 214, 110)
SILVER = (220, 232, 250)
BRONZE = (240, 180, 140)
NAVY = (8, 45, 80)

PODIUM = [(834, 256, 162), (421, 294, 158), (1251, 300, 158)]
PODIUM_TEXT = [(398, 432, 28), (426, 446, 20), (428, 447, 19)]
ROWS_PAGE1 = [488, 553, 617, 681, 744, 808]
ROWS_NEXT = [236, 304, 370, 435, 500, 566, 633, 699, 763, 826]


def font(size, bold=True):
    name = "Bold" if bold else "Regular"
    dejavu = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for path in (
        f"assets/fonts/Inter-{name}.ttf",
        f"/usr/share/fonts/TTF/{dejavu}",
        f"/usr/share/fonts/truetype/dejavu/{dejavu}",
    ):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def fmt(number):
    return f"{int(number):,}".replace(",", " ")


def write(draw, xy, text, size, width=None, fill=WHITE, anchor="lm"):
    text = unicodedata.normalize("NFKC", str(text))
    selected_font = font(size)
    if width:
        while size > 14 and draw.textlength(text, font=selected_font) > width:
            size -= 1
            selected_font = font(size)
        if draw.textlength(text, font=selected_font) > width:
            while text and draw.textlength(text + "...", font=selected_font) > width:
                text = text[:-1]
            text += "..."
    draw.text(
        xy,
        text,
        font=selected_font,
        fill=fill,
        anchor=anchor,
        stroke_width=max(1, size // 20),
        stroke_fill=NAVY,
    )


def template(name):
    return Image.open(f"assets/cards/{name}.png").convert("RGB")


def avatar(image, data, cx, cy, size):
    try:
        picture = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), (size, size))
    except Exception:
        return
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    image.paste(picture, (cx - size // 2, cy - size // 2), mask)


def to_png(image, width):
    image = image.resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def _leaderboard(server, entries, page, total_pages, footer):
    image = template("classement_page1" if page == 0 else "classement_suite")
    draw = ImageDraw.Draw(image)
    title_y = 69 if page == 0 else 90
    write(draw, (290, title_y), f"CLASSEMENT · {server}", 34, 640)
    write(draw, (1385, title_y), f"{footer}  ·  {page + 1}/{total_pages}", 24, 420, GREY, "rm")

    podium = entries[:3] if page == 0 else []
    for index, entry in enumerate(podium):
        cx, cy, size = PODIUM[index]
        name_y, xp_y, text_size = PODIUM_TEXT[index]
        color = (GOLD, SILVER, BRONZE)[index]
        if entry.get("empty"):
            write(draw, (cx, (name_y + xp_y) // 2), "Place libre", text_size, 280, GREY, "mm")
            continue
        avatar(image, entry["avatar"], cx, cy, size - 8)
        draw = ImageDraw.Draw(image)
        write(draw, (cx, name_y), entry["name"], text_size, 290, anchor="mm")
        write(draw, (cx, xp_y), f"Niv. {entry['level']} · {fmt(entry['xp'])} XP", text_size - 3, 290, color, "mm")

    positions = entries[len(podium):]
    row_positions = ROWS_PAGE1 if page == 0 else ROWS_NEXT
    for entry, y in zip(positions, row_positions):
        write(draw, (268, y), f"#{entry['rank']}", 28, 80)
        if entry.get("empty"):
            write(draw, (440, y), "Place libre", 24, fill=GREY)
            continue
        avatar(image, entry["avatar"], 392, y, 48)
        draw = ImageDraw.Draw(image)
        write(draw, (440, y), entry["name"], 28, 540)
        write(draw, (1120, y), f"Niveau {entry['level']}", 23, 180, GREY)
        write(draw, (1425, y), f"{fmt(entry['xp'])} XP", 27, 200, GREY, "rm")
    return to_png(image, 1400)


def _level_up(name, level, data):
    image = template("carte_niveau")
    draw = ImageDraw.Draw(image)
    avatar(image, data, 269, 349, 320)
    draw = ImageDraw.Draw(image)
    write(draw, (500, 285), "NIVEAU SUPÉRIEUR !", 50, 1100, GOLD)
    write(draw, (500, 365), name, 84, 1100)
    write(draw, (500, 445), f"Niveau {level - 1}  →  Niveau {level}", 46, 1100, GREY)
    write(draw, (1870, 310), "NIVEAU", 36, fill=GREY, anchor="mm")
    write(draw, (1870, 385), level, 100, 200, anchor="mm")
    return to_png(image, 1100)


def _rank(name, rank, level, progress, needed, data):
    image = template("carte_rang")
    ratio = min(max(progress / needed, 0), 1) if needed else 0
    if ratio:
        x0, y0, x1, y1 = 498, 434, 1656, 479
        width = max(y1 - y0, int((x1 - x0) * ratio))
        bar = Image.new("RGBA", (x1 - x0, y1 - y0), (110, 205, 255, 255))
        mask = Image.new("L", (x1 - x0, y1 - y0), 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle((0, 0, width - 1, y1 - y0 - 1), radius=(y1 - y0) // 2, fill=255)
        image.paste(bar, (x0, y0), mask)
    draw = ImageDraw.Draw(image)
    avatar(image, data, 285, 356, 338)
    draw = ImageDraw.Draw(image)
    write(draw, (540, 314), name, 70, 620)
    write(draw, (1615, 287), f"Niveau {level}", 46, 380, GOLD, "rm")
    write(draw, (1615, 345), f"{fmt(progress)} / {fmt(needed)} XP", 38, 380, GREY, "rm")
    write(draw, (1873, 290), "RANG", 36, fill=GREY, anchor="mm")
    write(draw, (1873, 370), f"#{rank}", 86, 200, anchor="mm")
    return to_png(image, 1100)


async def avatar_bytes(user):
    if user is None:
        return b""
    try:
        return await user.display_avatar.replace(size=256, static_format="png").read()
    except (discord.HTTPException, ValueError):
        return b""


async def leaderboard_card(*args):
    return await asyncio.to_thread(_leaderboard, *args)


async def level_up_card(*args):
    return await asyncio.to_thread(_level_up, *args)


async def rank_card(*args):
    return await asyncio.to_thread(_rank, *args)
