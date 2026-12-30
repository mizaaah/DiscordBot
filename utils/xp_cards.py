"""Images du système XP : on écrit par-dessus les modèles de assets/cards/."""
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

# Positions mesurées sur les modèles (pixels de l'image d'origine)
# (centre x, centre y, diamètre) des ronds du podium : 1er, 2e, 3e
PODIUM = [(834, 256, 162), (421, 294, 158), (1251, 300, 158)]
PODIUM_TEXT = [(384, 426, 36), (408, 437, 26), (409, 437, 26)]  # y pseudo, y XP, taille
STARS = [(834, 367), (421, 405), (1253, 406)]  # étoiles effacées pour laisser la place au texte
ROWS_PAGE1 = [488, 553, 617, 681, 744, 808]
ROWS_NEXT = [236, 304, 370, 435, 500, 566, 633, 699, 763, 826]


@lru_cache(maxsize=64)
def font(size, bold=True):
    return ImageFont.truetype(f"assets/fonts/Poppins-{'Bold' if bold else 'SemiBold'}.ttf", size)


@lru_cache(maxsize=2048)
def _has_glyph(char):
    f = font(32)
    missing = f.getmask("\U0010FFFF")
    mask = f.getmask(char)
    return char.isspace() or (mask.size, bytes(mask)) != (missing.size, bytes(missing))


def readable(user):
    """Pseudo du serveur, ou nom d'utilisateur si la police ne sait pas l'afficher."""
    name = unicodedata.normalize("NFKC", user.display_name)
    return name if all(map(_has_glyph, name)) else user.name


def fmt(n):
    return f"{int(n):,}".replace(",", " ")


def write(img, xy, text, size, width=None, fill=WHITE, anchor="lm", bold=True):
    """Texte avec ombre douce ; réduit puis coupé pour rentrer dans la case."""
    text = str(text)
    f = font(size, bold)
    if width:
        while size > 18 and f.getlength(text) > width:
            size -= 1
            f = font(size, bold)
        if f.getlength(text) > width:
            while text and f.getlength(text + "…") > width:
                text = text[:-1]
            text += "…"
    x0, y0, x1, y1 = ImageDraw.Draw(img).textbbox(xy, text, font=f, anchor=anchor)
    pad = 12
    box = (int(x0) - pad, int(y0) - pad, int(x1) + pad, int(y1) + pad)
    shadow = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
    ImageDraw.Draw(shadow).text((xy[0] - box[0], xy[1] - box[1] + 3), text, font=f, fill=170, anchor=anchor)
    img.paste((0, 20, 45), box[:2], shadow.filter(ImageFilter.GaussianBlur(3)))
    ImageDraw.Draw(img).text(xy, text, font=f, fill=fill, anchor=anchor)


@lru_cache(maxsize=8)
def _load(name):
    img = Image.open(f"assets/cards/{name}.png").convert("RGB")
    if name == "classement_page1":
        for x, y in STARS:  # on recouvre l'étoile avec un morceau voisin du panneau
            patch = img.crop((x - 70, y - 20, x - 28, y + 22))
            mask = Image.new("L", patch.size, 0)
            ImageDraw.Draw(mask).rectangle((5, 5, 36, 36), fill=255)
            img.paste(patch, (x - 21, y - 21), mask.filter(ImageFilter.GaussianBlur(2)))
    return img


def template(name):
    return _load(name).copy()


def avatar(img, data, cx, cy, size):
    try:
        pic = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), (size, size))
    except Exception:
        return  # pas de photo : on laisse le rond du modèle
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    img.paste(pic, (cx - size // 2, cy - size // 2), mask.resize((size, size), Image.LANCZOS))


def export(img, width):
    """JPEG : environ 10 fois plus léger que le PNG, donc envoi bien plus rapide."""
    img = img.resize((width, round(img.height * width / img.width)), Image.BICUBIC)
    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=90, subsampling=0)
    buffer.seek(0)
    return buffer


def _leaderboard(title, entries, page, total_pages, footer):
    img = template("classement_page1" if page == 0 else "classement_suite")
    title_y = 69 if page == 0 else 90
    write(img, (290, title_y), title, 34, 560)
    write(img, (1385, title_y), f"{footer}  ·  {page + 1}/{total_pages}", 24, 500, GREY, "rm")

    podium = entries[:3] if page == 0 else []
    for i, entry in enumerate(podium):
        cx, cy, size = PODIUM[i]
        name_y, xp_y, text_size = PODIUM_TEXT[i]
        color = (GOLD, SILVER, BRONZE)[i]
        if entry.get("empty"):
            write(img, (cx, (name_y + xp_y) // 2), "Place libre", text_size, 280, GREY, "mm")
            continue
        avatar(img, entry["avatar"], cx, cy, size - 8)
        write(img, (cx, name_y), entry["name"], text_size, 290, anchor="mm")
        write(img, (cx, xp_y), entry["value"], text_size - 3, 290, color, "mm")

    for entry, y in zip(entries[len(podium):], ROWS_PAGE1 if page == 0 else ROWS_NEXT):
        write(img, (268, y), f"#{entry['rank']}", 30, 90)
        if entry.get("empty"):
            write(img, (440, y), "Place libre", 24, fill=GREY)
            continue
        avatar(img, entry["avatar"], 392, y, 48)
        write(img, (440, y), entry["name"], 30, 540, bold=False)
        if entry["detail"]:
            write(img, (1120, y), entry["detail"], 23, 180, GREY, bold=False)
        write(img, (1425, y), entry["value"], 29, 200, anchor="rm")
    return export(img, 1280)


def _level_up(name, level, data):
    img = template("carte_niveau")
    avatar(img, data, 269, 349, 320)
    write(img, (500, 285), "NIVEAU SUPÉRIEUR !", 50, 1100, GOLD)
    write(img, (500, 365), name, 84, 1100)
    write(img, (500, 445), f"Niveau {level - 1}  »  Niveau {level}", 46, 1100, GREY)
    write(img, (1870, 310), "NIVEAU", 36, fill=GREY, anchor="mm")
    write(img, (1870, 385), level, 100, 200, anchor="mm")
    return export(img, 1000)


def _rank(name, rank, level, progress, needed, data):
    img = template("carte_rang")
    ratio = min(max(progress / needed, 0), 1) if needed else 0
    if ratio:
        x0, y0, x1, y1 = 498, 434, 1656, 479  # intérieur de la barre
        mask = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), (y1 - y0) // 2, fill=255)
        width = max(y1 - y0, int((x1 - x0) * ratio))
        ImageDraw.Draw(mask).rectangle((width, 0, x1 - x0, y1 - y0), fill=0)
        img.paste((110, 205, 255), (x0, y0), mask)
    avatar(img, data, 285, 356, 338)
    write(img, (540, 314), name, 70, 620)
    write(img, (1615, 287), f"Niveau {level}", 46, 380, GOLD, "rm")
    write(img, (1615, 345), f"{fmt(progress)} / {fmt(needed)} XP", 38, 380, GREY, "rm")
    write(img, (1873, 290), "RANG", 36, fill=GREY, anchor="mm")
    write(img, (1873, 370), f"#{rank}", 86, 200, anchor="mm")
    return export(img, 1000)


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


# Le dessin se fait dans un thread pour ne pas bloquer le bot
async def leaderboard_card(*args):
    return await asyncio.to_thread(_leaderboard, *args)


async def level_up_card(*args):
    return await asyncio.to_thread(_level_up, *args)


async def rank_card(*args):
    return await asyncio.to_thread(_rank, *args)
