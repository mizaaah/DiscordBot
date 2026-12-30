import asyncio
import io
import time
import unicodedata

import discord
from PIL import Image, ImageDraw, ImageFont

from utils import stats_db


WHITE = (245, 248, 252)
GREY = (185, 210, 235)
BLUE = (105, 190, 255)
CYAN = (90, 230, 225)
GREEN = (125, 225, 165)
RED = (255, 140, 140)
RANKS = [(255, 207, 80), (210, 222, 235), (230, 160, 100)]


def _font(size, bold=True):
    name = "Bold" if bold else "SemiBold"
    dejavu = "DejaVuSans-Bold" if bold else "DejaVuSans"
    for path in (
        f"assets/fonts/Poppins-{name}.ttf",
        f"/usr/share/fonts/truetype/dejavu/{dejavu}.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def _fmt(value):
    return f"{value:,}".replace(",", " ")


def _duration(seconds):
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours} h {minutes:02d}" if hours else f"{minutes} min"


def _fit(draw, text, font, width):
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        c
        for c in text
        if unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Mn", "Cf")
    ).strip() or "Membre"
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "..."


def _avatar(image, data, center, size, name, ring=WHITE):
    scale = 4
    big = size * scale
    try:
        picture = Image.open(io.BytesIO(data)).convert("RGBA")
        picture = picture.resize((big, big), Image.Resampling.LANCZOS)
    except (OSError, TypeError):
        picture = Image.new("RGBA", (big, big), (60, 120, 180, 255))
        ImageDraw.Draw(picture).text(
            (big / 2, big / 2),
            name[:1].upper(),
            font=_font(big // 2),
            fill=WHITE,
            anchor="mm",
        )
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    tile = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    tile.paste(picture, (0, 0), mask)
    ImageDraw.Draw(tile).ellipse(
        (0, 0, big - 1, big - 1),
        outline=ring,
        width=2 * scale,
    )
    tile = tile.resize((size, size), Image.Resampling.LANCZOS)
    image.paste(
        tile,
        (center[0] - size // 2, center[1] - size // 2),
        tile,
    )


def _buckets(rows, days):
    now = int(time.time() // 3600)
    step = 1 if days == 1 else 24
    if days:
        count = 24 if days == 1 else days
    else:
        first = min((row[0] for row in rows), default=now)
        count = max(7, now // 24 - first // 24 + 1)
        step = 24
    last = now // step
    messages = [0] * count
    voice = [0] * count
    for row in rows:
        index = count - 1 - (last - row[0] // step)
        if 0 <= index < count:
            messages[index] += row[1]
            voice[index] += row[2] // 60
    start = (last - count + 1) * step * 3600
    return messages, voice, start


def _chart(image, box, series):
    x0, y0, x1, y1 = box
    scale = 3
    layer = Image.new(
        "RGBA",
        (image.width * scale, image.height * scale),
        (0, 0, 0, 0),
    )
    draw = ImageDraw.Draw(layer)
    for index in range(4):
        y = (y0 + index * (y1 - y0) / 3) * scale
        draw.line(
            (x0 * scale, y, x1 * scale, y),
            fill=(255, 255, 255, 35),
            width=scale,
        )
    for values, color in series:
        maximum = max(max(values), 1)
        points = [
            (
                (x0 + index * (x1 - x0) / max(1, len(values) - 1)) * scale,
                (y1 - value * (y1 - y0) / maximum) * scale,
            )
            for index, value in enumerate(values)
        ]
        area = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(area).polygon(
            [(x0 * scale, y1 * scale), *points, (x1 * scale, y1 * scale)],
            fill=(*color, 40),
        )
        layer.alpha_composite(area)
        draw = ImageDraw.Draw(layer)
        draw.line(points, fill=color, width=3 * scale, joint="curve")
    layer = layer.resize(image.size, Image.Resampling.LANCZOS)
    image.paste(layer, (0, 0), layer)


def render(data):
    try:
        image = Image.open("assets/cards/stats_template.png").convert("RGB")
    except OSError:
        image = Image.new("RGB", (1199, 768), (20, 55, 90))
    draw = ImageDraw.Draw(image)

    def text(xy, value, size, fill=WHITE, anchor="mm", bold=True):
        draw.text(
            xy,
            value,
            font=_font(size, bold),
            fill=fill,
            anchor=anchor,
        )

    _avatar(
        image,
        data["icon"],
        (105, 70),
        52,
        data["guild"],
    )
    text((145, 60), "STATISTIQUES DU SERVEUR", 25, anchor="lm")
    text(
        (145, 86),
        _fit(draw, data["guild"], _font(16, False), 500),
        16,
        GREY,
        "lm",
        False,
    )
    text((1026, 71), data["period"], 17)

    messages, voice, start = _buckets(data["series"], data["days"])
    voice_total = sum(row[2] for row in data["series"])
    cards = [
        (146, "MEMBRES", _fmt(data["humans"]), BLUE),
        (330, "EN LIGNE", _fmt(data["online"]), GREEN),
        (509, "MESSAGES", _fmt(sum(row[1] for row in data["series"])), CYAN),
        (691, "VOCAL", _duration(voice_total), BLUE),
        (873, "ARRIVEES", _fmt(data["joins"]), GREEN),
        (1055, "DEPARTS", _fmt(data["leaves"]), RED),
    ]
    for x, label, value, color in cards:
        text((x, 149), label, 15)
        text((x, 201), value, 34 if len(value) <= 6 else 26, color)

    text((175, 291), "ACTIVITE", 18)
    legend_y = 291
    legend_items = (
        (520, "Messages", BLUE),
        (750, "Vocal", CYAN),
    )
    for x, label, color in legend_items:
        draw.ellipse(
            (x - 12, legend_y - 5, x - 3, legend_y + 4),
            fill=color,
        )
        text((x, legend_y), label, 13, GREY, "rm", False)
    _chart(
        image,
        (92, 325, 752, 448),
        [(messages, BLUE), (voice, CYAN)],
    )
    draw = ImageDraw.Draw(image)
    date_format = "%Hh" if data["days"] == 1 else "%d/%m"
    text(
        (92, 464),
        time.strftime(date_format, time.localtime(start)),
        12,
        GREY,
        "lm",
        False,
    )
    text(
        (752, 464),
        "Maintenant" if data["days"] == 1 else "Aujourd'hui",
        12,
        GREY,
        "rm",
        False,
    )

    text((971, 290), "TOP MESSAGES", 18)
    for index, y in enumerate((333, 369, 405, 442)):
        if index >= len(data["top_messages"]):
            text((971, y), "-", 15, GREY)
            continue
        name, avatar, score = data["top_messages"][index]
        color = RANKS[index] if index < 3 else GREY
        text((836, y), str(index + 1), 16, color)
        _avatar(image, avatar, (866, y), 26, name, color)
        text(
            (887, y),
            _fit(draw, name, _font(16), 165),
            16,
            WHITE,
            "lm",
        )
        text((1110, y), _fmt(score), 16, BLUE, "rm")

    text((175, 525), "TOP VOCAL", 18)
    for index, y in enumerate((565, 597, 631, 664, 696)):
        if index >= len(data["top_voice"]):
            text((321, y), "-", 15, GREY)
            continue
        name, avatar, seconds = data["top_voice"][index]
        color = RANKS[index] if index < 3 else GREY
        text((98, y), str(index + 1), 16, color)
        _avatar(image, avatar, (128, y), 26, name, color)
        text(
            (150, y),
            _fit(draw, name, _font(16), 300),
            16,
            WHITE,
            "lm",
        )
        text((548, y), _duration(seconds), 16, CYAN, "rm")

    growth = data["joins"] - data["leaves"]
    text((735, 527), "CROISSANCE", 18)
    text((874, 605), _fmt(data["total"]), 54)
    text((874, 649), "membres au total", 16, GREY, "mm", False)
    text(
        (874, 686),
        f"{growth:+d} sur la periode",
        20,
        GREEN if growth > 0 else RED if growth < 0 else GREY,
    )

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    buffer.seek(0)
    return buffer


async def _read(asset):
    if asset is None:
        return None
    try:
        return await asset.replace(size=128, static_format="png").read()
    except (discord.HTTPException, ValueError, discord.DiscordException):
        return None


async def _member(bot, guild, user_id, score):
    user = guild.get_member(user_id) or bot.get_user(user_id)
    if user is None:
        try:
            user = await bot.fetch_user(user_id)
        except discord.HTTPException:
            return "Ancien membre", None, score
    return (
        user.display_name,
        await _read(user.display_avatar),
        score,
    )


async def build(bot, guild, period):
    label, days = period
    series = stats_db.guild_series(guild.id, days)
    humans = [member for member in guild.members if not member.bot]
    top_messages_rows = stats_db.top(guild.id, "messages", days or None)[:4]
    top_voice_rows = stats_db.top(guild.id, "vocal", days or None)[:5]
    top_messages = await asyncio.gather(
        *(
            _member(bot, guild, user_id, score)
            for user_id, score in top_messages_rows
        )
    )
    top_voice = await asyncio.gather(
        *(
            _member(bot, guild, user_id, score)
            for user_id, score in top_voice_rows
        )
    )
    icon = await _read(guild.icon) if guild.icon else None
    data = {
        "guild": guild.name,
        "icon": icon,
        "period": "Depuis le debut" if not days else label,
        "days": days,
        "series": series,
        "humans": len(humans),
        "total": guild.member_count,
        "online": sum(
            member.status != discord.Status.offline
            for member in humans
        ),
        "joins": sum(row[4] for row in series),
        "leaves": sum(row[5] for row in series),
        "top_messages": top_messages,
        "top_voice": top_voice,
    }
    return await asyncio.to_thread(render, data)
