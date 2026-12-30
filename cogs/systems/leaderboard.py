import asyncio
import io

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import stats_db
from utils.xp_cards import avatar_bytes, leaderboard_card, readable
from utils.helpers import level_for_xp


CATEGORIES = {
    "xp": ("XP", "⭐"),
    "messages": ("Messages", "💬"),
    "vocal": ("Vocal", "🎙️"),
    "activite": ("Activité", "📈"),
}
PERIODS = {
    "1": "24 dernières heures",
    "7": "7 derniers jours",
    "30": "30 derniers jours",
    "90": "90 derniers jours",
    "0": "Depuis le début",
}


def pages_for(count):
    return 1 + (max(0, count - 9) + 9) // 10


def format_score(kind, score):
    if kind == "vocal":
        hours, minutes = divmod(score // 60, 60)
        return f"{hours} h {minutes:02d}" if hours else f"{minutes} min"
    unit = {"messages": "msg", "activite": "pts", "xp": "XP"}[kind]
    return f"{score:,} {unit}".replace(",", " ")


class Leaderboard(discord.ui.LayoutView):
    def __init__(self, bot, guild, author_id):
        super().__init__(timeout=600)
        self.bot = bot
        self.guild = guild
        self.author_id = author_id
        self.kind = "xp"
        self.period = "30"
        self.page = 0
        self.total = 1
        self.message = None
        self.lock = asyncio.Lock()

    async def rows(self):
        if self.kind == "xp":
            data = await self.bot.db.get_leaderboard(self.guild.id, 1000)
            return [(row["user_id"], row["xp"], f"Niveau {row['level']}") for row in data]
        days = int(self.period) or None
        scores = self._scores(days)
        if scores:
            return [(user, score, "") for user, score in scores]

        if self.kind == "vocal":
            active = [
                (member.id, 0)
                for channel in [
                    *self.guild.voice_channels,
                    *self.guild.stage_channels,
                ]
                if channel != self.guild.afk_channel
                for member in channel.members
                if (
                    not member.bot
                    and member.voice
                )
            ]
            return active
        if self.kind == "messages":
            data = await self.bot.db.get_leaderboard(self.guild.id, 1000)
            return [
                (row["user_id"], row["messages"], "")
                for row in data
                if row["messages"] > 0
            ]
        if self.kind == "activite":
            data = await self.bot.db.get_leaderboard(self.guild.id, 1000)
            return [
                (row["user_id"], row["messages"], "")
                for row in data
                if row["messages"] > 0
            ]
        return []

    def _scores(self, days):
        if self.kind != "activite":
            return stats_db.top(self.guild.id, self.kind, days)
        totals = dict(stats_db.top(self.guild.id, "messages", days))
        for user, seconds in stats_db.top(self.guild.id, "vocal", days):
            totals[user] = totals.get(user, 0) + seconds // 60
        return sorted(
            ((user, score) for user, score in totals.items() if score),
            key=lambda item: -item[1],
        )

    async def render(self):
        rows = await self.rows()
        self.total = pages_for(len(rows))
        self.page = min(max(self.page, 0), self.total - 1)
        size = 9 if self.page == 0 else 10
        start = 0 if self.page == 0 else 9 + (self.page - 1) * 10

        chunk = rows[start:start + size]
        users = [
            self.guild.get_member(row[0]) or self.bot.get_user(row[0])
            for row in chunk
        ]
        avatars = await asyncio.gather(*(avatar_bytes(user) for user in users))
        entries = [
            {
                "rank": rank,
                "name": readable(user) if user else "Membre parti",
                "value": format_score(self.kind, row[1]),
                "detail": row[2],
                "avatar": data,
            }
            for rank, (row, user, data) in enumerate(
                zip(chunk, users, avatars),
                start + 1,
            )
        ]
        entries += [
            {"rank": rank, "empty": True}
            for rank in range(start + len(entries) + 1, start + size + 1)
        ]

        own = next(
            (index for index, row in enumerate(rows, 1) if row[0] == self.author_id),
            None,
        )
        period = "Total" if self.kind == "xp" else PERIODS[self.period]
        footer = f"{period}  ·  Ta place #{own}" if own else period
        image = await leaderboard_card(
            f"{CATEGORIES[self.kind][0].upper()} · {self.guild.name}",
            entries,
            self.page,
            self.total,
            footer,
        )
        self._build()
        return discord.File(io.BytesIO(image.getvalue()), filename="classement.jpg")

    def _button(
        self,
        label,
        callback,
        emoji=None,
        disabled=False,
        primary=False,
    ):
        button = discord.ui.Button(
            label=label,
            emoji=emoji,
            disabled=disabled,
            style=(
                discord.ButtonStyle.primary
                if primary
                else discord.ButtonStyle.secondary
            ),
        )
        button.callback = callback
        return button

    def _build(self):
        self.clear_items()
        tabs = discord.ui.ActionRow(*(
            self._button(
                label,
                self._go(kind=kind, page=0),
                emoji,
                primary=kind == self.kind,
            )
            for kind, (label, emoji) in CATEGORIES.items()
        ))
        pages = discord.ui.ActionRow(
            self._button("◀", self._go(step=-1), disabled=self.page == 0),
            discord.ui.Button(
                label=f"Page {self.page + 1} / {self.total}",
                disabled=True,
            ),
            self._button(
                "▶",
                self._go(step=1),
                disabled=self.page >= self.total - 1,
            ),
        )
        select = discord.ui.Select(
            disabled=self.kind == "xp",
            options=[
                discord.SelectOption(
                    label=text,
                    value=value,
                    default=value == self.period,
                )
                for value, text in PERIODS.items()
            ],
        )

        async def choose(interaction):
            await self._go(period=select.values[0], page=0)(interaction)

        select.callback = choose
        self.add_item(
            discord.ui.Container(
                discord.ui.MediaGallery(
                    discord.MediaGalleryItem("attachment://classement.jpg")
                ),
                tabs,
                pages,
                discord.ui.ActionRow(select),
                accent_colour=discord.Colour(0x5BC8F5),
            )
        )

    def _go(self, step=0, **changes):
        async def callback(interaction: discord.Interaction):
            await interaction.response.defer()
            async with self.lock:
                for name, value in changes.items():
                    setattr(self, name, value)
                self.page += step
                file = await self.render()
                await interaction.edit_original_response(
                    attachments=[file],
                    view=self,
                )

        return callback

    async def interaction_check(self, interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "❌ Lance ta propre commande /leaderboard.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self):
        for item in self.walk_children():
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class LeaderboardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.voice_tick.start()

    def cog_unload(self):
        self.voice_tick.cancel()

    @commands.Cog.listener()
    async def on_message(self, message):
        if (
            message.guild
            and not message.author.bot
            and not message.content.startswith("+")
        ):
            stats_db.add(
                message.guild.id,
                [message.author.id],
                messages=1,
            )

    @tasks.loop(seconds=60)
    async def voice_tick(self):
        for guild in self.bot.guilds:
            ids = [
                member.id
                for channel in [
                    *guild.voice_channels,
                    *guild.stage_channels,
                ]
                if channel != guild.afk_channel
                for member in channel.members
                if (
                    not member.bot
                    and member.voice
                )
            ]
            if ids:
                stats_db.add(guild.id, ids, voice=60)
                for user_id in ids:
                    data = await self.bot.db.add_xp(guild.id, user_id, 2)
                    level = level_for_xp(data["xp"])
                    if level != data["level"]:
                        await self.bot.db.set_xp(guild.id, user_id, data["xp"], level)

    @voice_tick.before_loop
    async def before_voice_tick(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="leaderboard", description="Classements du serveur")
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction):
        await interaction.response.defer()
        view = Leaderboard(self.bot, interaction.guild, interaction.user.id)
        file = await view.render()
        view.message = await interaction.followup.send(
            file=file,
            view=view,
            wait=True,
        )


async def setup(bot):
    await bot.add_cog(LeaderboardCog(bot))
