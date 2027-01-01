import asyncio
import io
import unicodedata

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps


TEMPLATE = "assets/6e6d1e52-ae33-4fb2-abcc-3eca936c3791.png"
SIZE = (1942, 809)

WHITE = (245, 248, 252)
GREY = (205, 218, 232)
PINK = (255, 170, 230)
PURPLE = (215, 165, 255)


def _font(size, bold=True):
    name = "Bold" if bold else "SemiBold"
    for path in (
        f"assets/fonts/Poppins-{name}.ttf",
        f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf",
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
        if unicodedata.category(char) not in ("Mn", "Cf", "So", "Co", "Cn")
    ).strip()


def _text(draw, center, text, size, width, fill, bold=True):
    text = _clean(text) or "Membre"
    font = _font(size, bold)
    while size > 24 and draw.textlength(text, font=font) > width:
        size -= 2
        font = _font(size, bold)
    if draw.textlength(text, font=font) > width:
        while text and draw.textlength(text + "...", font=font) > width:
            text = text[:-1]
        text += "..."
    draw.text(center, text, font=font, fill=fill, anchor="mm")


def _avatar(image, data, center, size):
    big = size * 3
    try:
        picture = Image.open(io.BytesIO(data)).convert("RGB")
        picture = ImageOps.fit(
            picture,
            (size, size),
            method=Image.Resampling.LANCZOS,
        )
    except (OSError, TypeError):
        picture = Image.new("RGB", (size, size), (75, 82, 180))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    image.paste(
        picture,
        (center[0] - size // 2, center[1] - size // 2),
        mask,
    )


def render(member_name, server_name, boost_count, tier, role_name, avatar_data):
    try:
        image = Image.open(TEMPLATE).convert("RGB")
        image = ImageOps.fit(
            image,
            SIZE,
            method=Image.Resampling.LANCZOS,
        )
    except OSError:
        image = Image.new("RGB", SIZE, (55, 105, 160))

    _avatar(image, avatar_data, (341, 338), 380)
    draw = ImageDraw.Draw(image)

    _text(draw, (1173, 260), "MERCI POUR LE BOOST !", 54, 1120, PINK)
    _text(draw, (1173, 355), member_name, 96, 1120, WHITE)
    _text(
        draw,
        (1173, 438),
        f"Serveur {server_name}",
        38,
        1120,
        GREY,
        False,
    )

    _text(draw, (597, 584), "RECOMPENSE", 28, 650, PINK)
    _text(
        draw,
        (597, 634),
        role_name or "Rôle booster",
        46,
        650,
        WHITE,
    )

    plural = "s" if boost_count > 1 else ""
    _text(draw, (1345, 584), "NIVEAU DU SERVEUR", 28, 650, PURPLE)
    _text(
        draw,
        (1345, 634),
        f"Niveau {tier}  ·  {boost_count} boost{plural}",
        46,
        650,
        WHITE,
    )

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    buffer.seek(0)
    return buffer


async def avatar_bytes(member):
    try:
        return await member.display_avatar.replace(
            size=512,
            static_format="png",
        ).read()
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
