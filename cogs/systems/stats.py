import asyncio
import io
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFont

from utils import stats_db
from utils import stats_card


PERIODS = {
    "1": ("24 heures", 1),
    "7": ("7 jours", 7),
    "30": ("30 jours", 30),
    "90": ("90 jours", 90),
    "0": ("Depuis le debut", 0),
}
PERIOD_CHOICES = {
    "1": ("Dernieres 24 heures", "L'activité heure par heure", "⚡"),
    "7": ("7 derniers jours", "Le résumé de la semaine", "📆"),
    "30": ("30 derniers jours", "La tendance du mois", "🗓️"),
    "90": ("90 derniers jours", "L'évolution sur 3 mois", "📈"),
    "0": ("Depuis le début", "Tout l'historique enregistré", "🏆"),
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
    try:
        image = Image.open("assets/cards/stats_template.png").convert("RGB")
    except OSError:
        image = Image.new("RGB", (1199, 768), (235, 238, 242))
    draw = ImageDraw.Draw(image)

    navy = (35, 42, 54)
    white = (245, 248, 252)
    grey = (205, 218, 232)
    blue = (83, 174, 236)
    cyan = (102, 210, 238)
    green = (117, 211, 160)
    red = (236, 130, 130)

    online = sum(
        member.status != discord.Status.offline
        for member in guild.members
        if not member.bot
    )
    bots = sum(member.bot for member in guild.members)
    human_count = max(0, member_count - bots)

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
        ("DEPARTS", str(leaves), red),
    ]

    draw.text((78, 69), "STATISTIQUES DU SERVEUR", font=_font(27, True), fill=white)
    draw.text((78, 99), guild.name[:50], font=_font(17, False), fill=grey)
    draw.text((1118, 86), period_label, font=_font(17, True), fill=white, anchor="ra")

    card_boxes = [
        (64, 132, 230, 241),
        (248, 132, 400, 241),
        (420, 132, 570, 241),
        (586, 132, 755, 241),
        (770, 132, 923, 241),
        (941, 132, 1134, 241),
    ]
    for index, (label, value, accent) in enumerate(cards):
        x0, y0, x1, y1 = card_boxes[index]
        draw.text((x0 + 17, y0 + 24), label, font=_font(16, True), fill=grey)
        draw.text((x0 + 17, y0 + 67), value, font=_font(30, True), fill=accent)

    draw.text((82, 280), "ACTIVITE", font=_font(21, True), fill=white)
    message_values = [row[1] for row in series]
    voice_values = [row[2] // 60 for row in series]
    _line_chart(draw, (82, 315, 726, 455), message_values, blue)
    if voice_values:
        scale = (max(message_values) if max(message_values) else 1) / (max(voice_values) if max(voice_values) else 1)
        _line_chart(draw, (82, 315, 726, 455), [value * scale for value in voice_values], cyan)

    draw.text((826, 280), "TOP MEMBRES", font=_font(21, True), fill=white)
    y = 318
    for index, (user_id, score) in enumerate(top_messages[:5], 1):
        member = guild.get_member(user_id)
        name = member.display_name if member else f"Membre {user_id}"
        draw.text((826, y), f"{index}.", font=_font(18, True), fill=grey)
        draw.text((862, y), name[:21], font=_font(18, True), fill=white)
        draw.text((1120, y), str(score), font=_font(17, True), fill=blue, anchor="ra")
        y += 31

    draw.text((78, 520), "VOCAL", font=_font(21, True), fill=white)
    y = 556
    for index, (user_id, seconds) in enumerate(top_voice[:5], 1):
        member = guild.get_member(user_id)
        name = member.display_name if member else f"Membre {user_id}"
        hours, remainder = divmod(seconds // 60, 60)
        duration = f"{hours} h {remainder:02d} min" if hours else f"{remainder} min"
        draw.text((78, y), f"{index}. {name[:28]}", font=_font(18, True), fill=white)
        draw.text((566, y), duration, font=_font(17, True), fill=cyan, anchor="ra")
        y += 30

    draw.text((626, 520), "CROISSANCE", font=_font(21, True), fill=white)
    growth = (joins - leaves)
    draw.text((626, 558), f"{member_count} membres", font=_font(28, True), fill=white)
    draw.text((626, 606), f"{growth:+d} sur la periode", font=_font(19, True), fill=green if growth >= 0 else red)

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92, subsampling=0)
    buffer.seek(0)
    return buffer


PAGES = (
    ("general", "General", "📊"),
    ("messages", "Messages", "💬"),
    ("vocal", "Vocal", "🎙️"),
    ("moi", "Mes stats", "👤"),
)
MEDALS = ["🥇", "🥈", "🥉"]


def _value(kind, score):
    if kind == "messages":
        return f"{score:,} msg".replace(",", " ")
    hours, minutes = divmod(score // 60, 60)
    return f"{hours} h {minutes:02d}" if hours else f"{minutes} min"


class StatsView(discord.ui.View):
    def __init__(self, cog, guild, author_id, period="30"):
        super().__init__(timeout=600)
        self.cog = cog
        self.guild = guild
        self.author_id = author_id
        self.period = period
        self.page = "general"

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Lance ta propre commande /stats.",
                ephemeral=True,
            )
            return False
        return True

    def build(self):
        self.clear_items()
        select = discord.ui.Select(
            placeholder="Choisir la période à afficher",
            row=0,
            options=[
                discord.SelectOption(
                    label=label,
                    value=value,
                    description=description,
                    emoji=emoji,
                    default=value == self.period,
                )
                for value, (label, description, emoji) in PERIOD_CHOICES.items()
            ],
        )

        async def choose(interaction):
            self.period = select.values[0]
            await self.refresh(interaction)

        select.callback = choose
        self.add_item(select)

        for page, label, emoji in PAGES:
            button = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=(
                    discord.ButtonStyle.primary
                    if page == self.page
                    else discord.ButtonStyle.secondary
                ),
                row=1,
            )

            async def click(interaction, selected=page):
                self.page = selected
                await self.refresh(interaction)

            button.callback = click
            self.add_item(button)

        refresh_button = discord.ui.Button(
            emoji="🔄",
            style=discord.ButtonStyle.success,
            row=1,
        )

        async def refresh_click(interaction):
            await self.refresh(interaction)

        refresh_button.callback = refresh_click
        self.add_item(refresh_button)

    async def refresh(self, interaction):
        await interaction.response.defer()
        self.build()
        if self.page == "general":
            image = await self.cog.build_stats_file(
                self.guild,
                self.period,
            )
            await interaction.edit_original_response(
                embed=None,
                attachments=[
                    discord.File(image, filename="stats.jpg")
                ],
                view=self,
            )
        else:
            if self.page == "moi":
                embed = self.mine()
            else:
                embed = self.ranking(self.page)
            await interaction.edit_original_response(
                embed=embed,
                attachments=[],
                view=self,
            )

    def _embed(self, title):
        embed = discord.Embed(title=title, color=0x3A9BDC)
        embed.set_footer(
            text=(
                f"{self.guild.name} • "
                f"{PERIODS[self.period][0]}"
            )
        )
        return embed

    def _rows(self, kind):
        return stats_db.top(
            self.guild.id,
            kind,
            PERIODS[self.period][1] or None,
        )

    def ranking(self, kind):
        rows = self._rows(kind)
        total = sum(score for _, score in rows)
        title = (
            "Classement messages"
            if kind == "messages"
            else "Classement vocal"
        )
        embed = self._embed(title)
        lines = []
        for index, (user_id, score) in enumerate(rows[:10]):
            medal = MEDALS[index] if index < 3 else f"`{index + 1:>2}`"
            share = f"{score / total:.0%}" if total else "0%"
            lines.append(
                f"{medal} <@{user_id}> — "
                f"**{_value(kind, score)}** ({share})"
            )
        embed.description = (
            "\n".join(lines)
            if lines
            else "Aucune activité sur cette periode."
        )
        if rows:
            embed.add_field(name="Total", value=_value(kind, total))
            embed.add_field(name="Membres actifs", value=str(len(rows)))
            embed.add_field(
                name="Moyenne par actif",
                value=_value(kind, total // len(rows)),
            )
        return embed

    def mine(self):
        embed = self._embed("Mes statistiques")
        for kind, name in (
            ("messages", "Messages"),
            ("vocal", "Vocal"),
        ):
            rows = self._rows(kind)
            total = sum(score for _, score in rows)
            found = next(
                (
                    (rank, score)
                    for rank, (user_id, score) in enumerate(rows, 1)
                    if user_id == self.author_id
                ),
                None,
            )
            if found:
                rank, score = found
                share = f"{score / total:.0%}" if total else "0%"
                value = (
                    f"**{_value(kind, score)}**\n"
                    f"Rang: #{rank} sur {len(rows)}\n"
                    f"Part du serveur: {share}"
                )
                if rank > 1:
                    gap = rows[rank - 2][1] - score
                    value += f"\nEcart avec le rang precedent: {_value(kind, gap)}"
            else:
                value = "Aucune activité."
            embed.add_field(name=name, value=value)
        return embed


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
        return await stats_card.build(
            self.bot,
            guild,
            PERIODS[period],
        )

    @app_commands.command(name="stats", description="Affiche les statistiques du serveur")
    @app_commands.guild_only()
    async def stats(self, interaction):
        await interaction.response.defer()
        view = StatsView(self, interaction.guild, interaction.user.id, "30")
        view.build()
        image = await self.build_stats_file(interaction.guild, "30")
        await interaction.followup.send(
            file=discord.File(image, filename="stats.jpg"),
            view=view,
        )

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
