import asyncio
import io
import unicodedata

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps


WHITE = (245, 248, 252)
GREY = (205, 218, 232)
PINK = (255, 170, 230)
PURPLE = (205, 145, 255)


def _font(size, bold=True):
    name = "Bold" if bold else "SemiBold"
    for path in (
        f"assets/fonts/Poppins-{name}.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def _clean(text):
    text = unicodedata.normalize("NFKC", str(text))
    return "".join(
        char
        for char in text
        if unicodedata.category(char) not in ("Mn", "Cf")
    ).strip()


def _fit(draw, text, size, width, bold=True):
    text = _clean(text)
    font = _font(size, bold)
    if draw.textlength(text, font=font) <= width:
        return text, font
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "...", font


def _avatar(image, data, cx, cy, size):
    try:
        picture = Image.open(io.BytesIO(data)).convert("RGB")
        picture = ImageOps.fit(picture, (size, size), method=Image.Resampling.LANCZOS)
    except (OSError, TypeError):
        picture = Image.new("RGB", (size, size), (75, 82, 180))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    image.paste(picture, (cx - size // 2, cy - size // 2), mask)
    ring = ImageDraw.Draw(image)
    ring.ellipse(
        (cx - size // 2 - 8, cy - size // 2 - 8, cx + size // 2 + 8, cy + size // 2 + 8),
        outline=(205, 235, 255),
        width=8,
    )


def render(member_name, server_name, boost_count, tier, role_name, avatar_data):
    template = "assets/6e6d1e52-ae33-4fb2-abcc-3eca936c3791.png"
    try:
        image = Image.open(template).convert("RGB")
    except OSError:
        image = Image.new("RGB", (1942, 809), (55, 105, 160))
    if image.size != (1942, 809):
        image = image.resize((1942, 809), Image.Resampling.LANCZOS)

    draw = ImageDraw.Draw(image)
    _avatar(image, avatar_data, 346, 326, 390)
    draw = ImageDraw.Draw(image)

    name, name_font = _fit(draw, member_name, 58, 1000)
    draw.text((560, 228), "MERCI POUR LE BOOST", font=_font(38, True), fill=PINK)
    draw.text((560, 292), name, font=name_font, fill=WHITE)
    draw.text((560, 370), f"Serveur {server_name}", font=_font(30, False), fill=GREY)

    role_label, role_font = _fit(draw, role_name or "Récompense booster", 28, 590)
    draw.text((262, 580), "BOOSTER", font=_font(24, True), fill=PINK)
    draw.text((262, 630), role_label, font=role_font, fill=WHITE)

    count_label = f"{boost_count} boost{'s' if boost_count != 1 else ''}"
    draw.text((1125, 580), "NIVEAU DU SERVEUR", font=_font(24, True), fill=PURPLE)
    draw.text((1125, 630), f"{tier}  ·  {count_label}", font=_font(42, True), fill=WHITE)

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    buffer.seek(0)
    return buffer


async def avatar_bytes(member):
    try:
        return await member.display_avatar.replace(size=512, static_format="png").read()
    except (discord.HTTPException, ValueError):
        return b""


async def build(member, role_name):
    avatar = await avatar_bytes(member)
    return await asyncio.to_thread(
        render,
        member.display_name,
        member.guild.name,
        member.guild.premium_subscription_count,
        member.guild.premium_tier,
        role_name,
        avatar,
    )
