import asyncio
import io
from functools import lru_cache
import os
import unicodedata

import discord
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps


WHITE, GREY = (255, 255, 255), (185, 215, 235)
GOLD, SILVER, BRONZE = (255, 214, 110), (220, 232, 250), (240, 180, 140)
NAVY = (8, 45, 80)

PODIUM = [(834, 256, 162), (421, 294, 158), (1251, 300, 158)]
PODIUM_TEXT = [(384, 426, 36), (408, 437, 26), (409, 437, 26)]
STARS = [(834, 367), (421, 405), (1253, 406)]
ROWS_PAGE1 = [488, 553, 617, 681, 744, 808]
ROWS_NEXT = [236, 304, 370, 435, 500, 566, 633, 699, 763, 826]


@lru_cache(maxsize=64)
def font(size, bold=True):
    font_name = "Bold" if bold else "SemiBold"
    font_path = f"assets/fonts/Poppins-{font_name}.ttf"
    if os.path.exists(font_path):
        return ImageFont.truetype(font_path, size)
    return ImageFont.load_default()


@lru_cache(maxsize=2048)
def _has_glyph(char):
    selected_font = font(32)
    missing = selected_font.getmask("\U0010FFFF")
    mask = selected_font.getmask(char)
    return char.isspace() or (mask.size, bytes(mask)) != (missing.size, bytes(missing))


def readable(user):
    name = unicodedata.normalize("NFKC", user.display_name)
    return name if all(map(_has_glyph, name)) else user.name


def fmt(number):
    return f"{int(number):,}".replace(",", " ")


def write(image, xy, text, size, width=None, fill=WHITE, anchor="lm", bold=True):
    text = str(text)
    selected_font = font(size, bold)
    if width:
        while size > 18 and selected_font.getlength(text) > width:
            size -= 1
            selected_font = font(size, bold)
        if selected_font.getlength(text) > width:
            while text and selected_font.getlength(text + "...") > width:
                text = text[:-1]
            text += "..."

    draw = ImageDraw.Draw(image)
    x0, y0, x1, y1 = draw.textbbox(xy, text, font=selected_font, anchor=anchor)
    pad = 12
    box = (int(x0) - pad, int(y0) - pad, int(x1) + pad, int(y1) + pad)
    shadow = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.text(
        (xy[0] - box[0], xy[1] - box[1] + 3),
        text,
        font=selected_font,
        fill=170,
        anchor=anchor,
    )
    image.paste((0, 20, 45), box[:2], shadow.filter(ImageFilter.GaussianBlur(3)))
    ImageDraw.Draw(image).text(xy, text, font=selected_font, fill=fill, anchor=anchor)


@lru_cache(maxsize=8)
def _load(name):
    image = Image.open(f"assets/cards/{name}.png").convert("RGB")
    if name == "classement_page1":
        for x, y in STARS:
            patch = image.crop((x - 70, y - 20, x - 28, y + 22))
            mask = Image.new("L", patch.size, 0)
            ImageDraw.Draw(mask).rectangle((5, 5, 36, 36), fill=255)
            image.paste(patch, (x - 21, y - 21), mask.filter(ImageFilter.GaussianBlur(2)))
    return image


def template(name):
    return _load(name).copy()


def avatar(image, data, cx, cy, size):
    try:
        picture = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), (size, size))
    except Exception:
        return
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    image.paste(
        picture,
        (cx - size // 2, cy - size // 2),
        mask.resize((size, size), Image.Resampling.LANCZOS),
    )


def export(image, width):
    image = image.resize(
        (width, round(image.height * width / image.width)),
        Image.Resampling.BICUBIC,
    )
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90, subsampling=0)
    buffer.seek(0)
    return buffer


def _leaderboard(server, entries, page, total_pages, ranked, footer):
    image = template("classement_page1" if page == 0 else "classement_suite")
    title_y = 69 if page == 0 else 90
    write(image, (290, title_y), f"CLASSEMENT · {server}", 34, 640)
    write(image, (1385, title_y), f"{footer}  ·  {page + 1}/{total_pages}", 24, 420, GREY, "rm")

    podium = entries[:3] if page == 0 else []
    for index, entry in enumerate(podium):
        cx, cy, size = PODIUM[index]
        name_y, xp_y, text_size = PODIUM_TEXT[index]
        color = (GOLD, SILVER, BRONZE)[index]
        if entry.get("empty"):
            write(image, (cx, (name_y + xp_y) // 2), "Place libre", text_size, 280, GREY, "mm")
            continue
        avatar(image, entry["avatar"], cx, cy, size - 8)
        write(image, (cx, name_y), entry["name"], text_size, 290, anchor="mm")
        write(
            image,
            (cx, xp_y),
            f"Niv. {entry['level']} · {fmt(entry['xp'])} XP",
            text_size - 3,
            290,
            color,
            "mm",
        )

    row_positions = ROWS_PAGE1 if page == 0 else ROWS_NEXT
    for entry, y in zip(entries[len(podium):], row_positions):
        write(image, (268, y), f"#{entry['rank']}", 30, 90)
        if entry.get("empty"):
            write(image, (440, y), "Place libre", 24, fill=GREY)
            continue
        avatar(image, entry["avatar"], 392, y, 48)
        write(image, (440, y), entry["name"], 30, 540, bold=False)
        write(image, (1120, y), f"Niveau {entry['level']}", 23, 180, GREY, bold=False)
        write(image, (1425, y), f"{fmt(entry['xp'])} XP", 29, 200, anchor="rm")
    return export(image, 1280)


def _level_up(name, level, data):
    image = template("carte_niveau")
    avatar(image, data, 269, 349, 320)
    write(image, (500, 285), "NIVEAU SUPÉRIEUR !", 50, 1100, GOLD)
    write(image, (500, 365), name, 84, 1100)
    write(image, (500, 445), f"Niveau {level - 1}  ->  Niveau {level}", 46, 1100, GREY)
    write(image, (1870, 310), "NIVEAU", 36, fill=GREY, anchor="mm")
    write(image, (1870, 385), level, 100, 200, anchor="mm")
    return export(image, 1000)


def _rank(name, rank, level, progress, needed, data):
    image = template("carte_rang")
    ratio = min(max(progress / needed, 0), 1) if needed else 0
    if ratio:
        x0, y0, x1, y1 = 498, 434, 1656, 479
        mask = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, x1 - x0 - 1, y1 - y0 - 1),
            (y1 - y0) // 2,
            fill=255,
        )
        width = max(y1 - y0, int((x1 - x0) * ratio))
        ImageDraw.Draw(mask).rectangle((width, 0, x1 - x0, y1 - y0), fill=0)
        image.paste((110, 205, 255), (x0, y0), mask)
    avatar(image, data, 285, 356, 338)
    write(image, (540, 314), name, 70, 620)
    write(image, (1615, 287), f"Niveau {level}", 46, 380, GOLD, "rm")
    write(image, (1615, 345), f"{fmt(progress)} / {fmt(needed)} XP", 38, 380, GREY, "rm")
    write(image, (1873, 290), "RANG", 36, fill=GREY, anchor="mm")
    write(image, (1873, 370), f"#{rank}", 86, 200, anchor="mm")
    return export(image, 1000)


_AVATARS = {}


async def avatar_bytes(user):
    if user is None:
        return b""
    asset = user.display_avatar.replace(size=256, static_format="png")
    if asset.url not in _AVATARS:
        try:
            data = await asset.read()
        except (discord.HTTPException, ValueError):
            return b""
        if len(_AVATARS) >= 300:
            _AVATARS.clear()
        _AVATARS[asset.url] = data
    return _AVATARS[asset.url]


async def leaderboard_card(*args):
    return await asyncio.to_thread(_leaderboard, *args)


async def level_up_card(*args):
    return await asyncio.to_thread(_level_up, *args)


async def rank_card(*args):
    return await asyncio.to_thread(_rank, *args)
