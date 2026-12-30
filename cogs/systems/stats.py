import asyncio
import io
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFont

from utils import stats_db


PERIODS = {
    "1": ("24 heures", 1),
    "7": ("7 jours", 7),
    "30": ("30 jours", 30),
    "90": ("90 jours", 90),
    "0": ("Depuis le debut", 0),
}


def _font(size, bold=True):
    paths = [
        "assets/fonts/Poppins-Bold.ttf" if bold else "assets/fonts/Poppins-SemiBold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def _line_chart(draw, box, values, color):
    x0, y0, x1, y1 = box
    if not values:
        values = [0]
    maximum = max(values) if max(values) > 0 else 1
    width = max(1, x1 - x0)
    height = max(1, y1 - y0)
    points = []
    for index, value in enumerate(values):
        x = x0 + int(index * width / max(1, len(values) - 1))
        y = y1 - int(value * height / maximum)
        points.append((x, y))
    if len(points) == 1:
        points.append((points[0][0] + 1, points[0][1]))
    draw.line(points, fill=color, width=5, joint="curve")
    for x, y in points:
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color)


def render_stats_card(guild, period_label, series, top_messages, top_voice, member_count):
    image = Image.new("RGB", (1400, 900), (235, 238, 242))
    draw = ImageDraw.Draw(image)

    white = (252, 253, 255)
    navy = (35, 42, 54)
    grey = (118, 126, 138)
    blue = (88, 101, 242)
    cyan = (70, 180, 220)
    green = (92, 184, 126)

    draw.rounded_rectangle((40, 38, 1360, 862), radius=28, fill=white)
    draw.text((90, 74), "STATISTIQUES DU SERVEUR", font=_font(42, True), fill=navy)
    draw.text((90, 126), guild.name[:60], font=_font(28, False), fill=grey)
    draw.text((1310, 100), period_label, font=_font(24, True), fill=blue, anchor="ra")

    online = sum(
        member.status != discord.Status.offline
        for member in guild.members
        if not member.bot
    )
    bots = sum(member.bot for member in guild.members)
    human_count = member_count if member_count is not None else member_count
    human_count = max(0, human_count - bots)

    message_total = sum(row[1] for row in series)
    voice_total = sum(row[2] for row in series)
    joins = sum(row[4] for row in series)
    leaves = sum(row[5] for row in series)

    cards = [
        ("MEMBRES", f"{human_count:,}".replace(",", " "), blue),
        ("EN LIGNE", str(online), green),
        ("MESSAGES", f"{message_total:,}".replace(",", " "), cyan),
        ("VOCAL", f"{int(voice_total // 3600)} h", blue),
        ("ARRIVEES", str(joins), green),
        ("DEPARTS", str(leaves), (206, 105, 105)),
    ]
    card_width = 190
    for index, (label, value, accent) in enumerate(cards):
        x = 90 + index * 205
        _rounded(draw, (x, 170, x + card_width, 290), 18, (245, 247, 250))
        draw.text((x + 18, 190), label, font=_font(18, True), fill=grey)
        draw.text((x + 18, 225), value, font=_font(34, True), fill=accent)

    draw.text((90, 330), "ACTIVITE", font=_font(26, True), fill=navy)
    _rounded(draw, (90, 370, 860, 610), 18, (245, 247, 250))
    message_values = [row[1] for row in series]
    voice_values = [row[2] // 60 for row in series]
    _line_chart(draw, (130, 410, 820, 560), message_values, blue)
    if voice_values:
        scaled_voice = [value * (max(message_values) if max(message_values) else 1) / (max(voice_values) if max(voice_values) else 1) for value in voice_values]
        _line_chart(draw, (130, 410, 820, 560), scaled_voice, cyan)

    draw.text((900, 330), "TOP MEMBRES", font=_font(26, True), fill=navy)
    _rounded(draw, (900, 370, 1310, 610), 18, (245, 247, 250))
    y = 405
    for index, (user_id, score) in enumerate(top_messages[:5], 1):
        member = guild.get_member(user_id)
        name = member.display_name if member else f"Membre {user_id}"
        draw.text((925, y), f"{index}.", font=_font(20, True), fill=grey)
        draw.text((970, y), name[:20], font=_font(20, True), fill=navy)
        draw.text((1285, y), f"{score}", font=_font(18, True), fill=blue, anchor="ra")
        y += 39

    draw.text((90, 650), "VOCAL", font=_font(26, True), fill=navy)
    _rounded(draw, (90, 690, 860, 820), 18, (245, 247, 250))
    y = 712
    for index, (user_id, seconds) in enumerate(top_voice[:5], 1):
        member = guild.get_member(user_id)
        name = member.display_name if member else f"Membre {user_id}"
        hours, remainder = divmod(seconds // 60, 60)
        duration = f"{hours} h {remainder:02d} min" if hours else f"{remainder} min"
        draw.text((115, y), f"{index}. {name[:24]}", font=_font(20, True), fill=navy)
        draw.text((835, y), duration, font=_font(19, True), fill=cyan, anchor="ra")
        y += 27

    draw.text((900, 650), "CROISSANCE", font=_font(26, True), fill=navy)
    _rounded(draw, (900, 690, 1310, 820), 18, (245, 247, 250))
    members_now = member_count
    growth = (joins - leaves)
    draw.text((925, 718), f"{members_now} membres", font=_font(24, True), fill=navy)
    draw.text((925, 758), f"{growth:+d} sur la periode".replace("+", "+"), font=_font(20, True), fill=green if growth >= 0 else (206, 105, 105))

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92, subsampling=0)
    buffer.seek(0)
    return buffer


class StatsView(discord.ui.View):
    def __init__(self, cog, guild, author_id, period="30"):
        super().__init__(timeout=600)
        self.cog = cog
        self.guild = guild
        self.author_id = author_id
        self.period = period

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Lance ta propre commande /stats.",
                ephemeral=True,
            )
            return False
        return True

    async def render(self, interaction):
        await interaction.response.defer()
        file = await self.cog.build_stats_file(self.guild, self.period)
        await interaction.followup.send(file=file, view=self)

    async def select_period(self, interaction):
        self.period = interaction.data["values"][0]
        await interaction.response.defer()
        file = await self.cog.build_stats_file(self.guild, self.period)
        await interaction.edit_original_response(attachments=[file], view=self)

    def build(self):
        self.clear_items()
        options = [
            discord.SelectOption(
                label=label,
                value=value,
                emoji="📅",
                default=value == self.period,
            )
            for value, (label, _) in PERIODS.items()
        ]
        select = discord.ui.Select(
            placeholder="Choisir une periode",
            options=options,
        )
        select.callback = self.select_period
        self.add_item(select)


class Stats(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.stats_updater.start()
        self.voice_stats.start()

    async def cog_unload(self):
        self.stats_updater.cancel()
        self.voice_stats.cancel()

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild and not message.author.bot and not message.content.startswith("+"):
            stats_db.add_guild(message.guild.id, messages=1, member_count=message.guild.member_count)
            stats_db.add(message.guild.id, [message.author.id], messages=1)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if not member.bot:
            stats_db.add_guild(
                member.guild.id,
                member_count=member.guild.member_count,
                joins=1,
            )

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if not member.bot:
            stats_db.add_guild(
                member.guild.id,
                member_count=member.guild.member_count,
                leaves=1,
            )

    @tasks.loop(minutes=1)
    async def voice_stats(self):
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            member_ids = []
            for channel in [*guild.voice_channels, *guild.stage_channels]:
                if channel == guild.afk_channel:
                    continue
                for member in channel.members:
                    if not member.bot:
                        member_ids.append(member.id)
            if member_ids:
                stats_db.add(guild.id, member_ids, voice=60)
                stats_db.add_guild(guild.id, voice=60 * len(member_ids), member_count=guild.member_count)
            else:
                stats_db.add_guild(guild.id, member_count=guild.member_count)

    @voice_stats.before_loop
    async def before_voice_stats(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=10)
    async def stats_updater(self):
        await self.bot.wait_until_ready()
        channels = await self.bot.db.get_all_stats_channels()
        for row in channels:
            guild = self.bot.get_guild(row["guild_id"])
            if not guild:
                continue
            try:
                members = guild.member_count
                bots = sum(member.bot for member in guild.members)
                online = sum(
                    member.status != discord.Status.offline
                    for member in guild.members
                    if not member.bot
                )
                updates = (
                    (row["members_channel_id"], f"Membres : {members}"),
                    (row["online_channel_id"], f"En ligne : {online}"),
                    (row["bots_channel_id"], f"Bots : {bots}"),
                )
                for channel_id, name in updates:
                    channel = guild.get_channel(channel_id)
                    if channel and channel.name != name:
                        await channel.edit(name=name)
            except Exception:
                logging.exception("Erreur mise a jour statistiques pour %s", guild.id)

    async def build_stats_file(self, guild, period):
        days = PERIODS[period][1]
        if days:
            since = int(time.time() // 3600) - days * 24
        else:
            since = 0
        series = [
            row for row in stats_db.guild_series(guild.id, days)
            if row[0] >= since
        ]
        top_messages = stats_db.top(guild.id, "messages", days or None)
        top_voice = stats_db.top(guild.id, "vocal", days or None)
        member_count = guild.member_count
        period_label = PERIODS[period][0]

        if not series:
            series = [[int(time.time() // 3600), 0, 0, member_count, 0, 0]]

        return await asyncio.to_thread(
            render_stats_card,
            guild,
            period_label,
            series,
            top_messages,
            top_voice,
            member_count,
        )

    @app_commands.command(name="stats", description="Affiche les statistiques du serveur")
    @app_commands.guild_only()
    async def stats(self, interaction):
        await interaction.response.defer()
        view = StatsView(self, interaction.guild, interaction.user.id, "30")
        view.build()
        file = await self.build_stats_file(interaction.guild, "30")
        await interaction.followup.send(file=file, view=view)

    async def create_stats_channels(self, guild):
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(connect=False)
        }
        category = await guild.create_category(
            "Statistiques",
            overwrites=overwrites,
            position=0,
        )
        members = await guild.create_voice_channel(
            f"Membres : {guild.member_count}",
            category=category,
        )
        online = await guild.create_voice_channel(
            f"En ligne : {sum(m.status != discord.Status.offline for m in guild.members if not m.bot)}",
            category=category,
        )
        bots = await guild.create_voice_channel(
            f"Bots : {sum(m.bot for m in guild.members)}",
            category=category,
        )
        await self.bot.db.set_stats_channels(
            guild.id,
            category.id,
            members.id,
            online.id,
            bots.id,
        )


async def setup(bot):
    await bot.add_cog(Stats(bot))
