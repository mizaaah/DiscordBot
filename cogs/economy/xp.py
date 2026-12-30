import discord
import random
import time
from discord import app_commands
from discord.ext import commands
from utils.helpers import total_xp_for_level, level_for_xp
from utils.i18n import t
from utils.colors import Colors
from utils.embeds import error_embed, success_embed
from utils.xp_cards import avatar_bytes, leaderboard_card, level_up_card, rank_card, readable


XP_COOLDOWNS: dict[tuple[int, int], float] = {}
XP_COOLDOWN_SECONDS = 45
XP_MIN = 15
XP_MAX = 25
XP_MIN_LENGTH = 8
LB_PAGE_SIZE = 10


class LevelUpView(discord.ui.View):
    def __init__(self, lang: str = "fr"):
        super().__init__(timeout=None)
        self.children[0].label = t(lang, "xp.levelup_btn")

    @discord.ui.button(label="📊 Mon rang", style=discord.ButtonStyle.secondary, custom_id="persistent_xp_show_rank")
    async def show_rank(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = interaction.guild_id
        if not guild_id:
            return

        lang     = await interaction.client.db.get_guild_lang(guild_id)
        data     = await interaction.client.db.get_xp(guild_id, interaction.user.id)
        if not data:
            return await interaction.response.send_message("❌ " + t(lang, "xp.no_xp_self"), ephemeral=True)

        rank_pos = await interaction.client.db.get_rank(guild_id, interaction.user.id)
        level    = data["level"]
        cur_xp   = data["xp"]
        xp_start = total_xp_for_level(level)
        xp_end   = total_xp_for_level(level + 1)
        progress = cur_xp - xp_start
        needed   = xp_end - xp_start
        filled   = int(16 * progress / needed) if needed > 0 else 0
        bar      = "█" * filled + "░" * (16 - filled)

        embed = discord.Embed(title=t(lang, "xp.rank_title", member=interaction.user.display_name), color=Colors.GOLD.value)
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.add_field(name=t(lang, "xp.rank_field"),  value=f"#{rank_pos}", inline=True)
        embed.add_field(name=t(lang, "xp.level_field"), value=str(level),     inline=True)
        embed.add_field(name=t(lang, "xp.xp_field"),    value=f"`{bar}` {progress}/{needed}", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class LeaderboardView(discord.ui.View):
    def __init__(self, rows: list, guild: discord.Guild, lang: str, own_rank: int = None, page: int = 0):
        super().__init__(timeout=120)
        self.all_rows = rows
        self.guild    = guild
        self.lang     = lang
        self.own_rank = own_rank
        self.page     = page
        remaining = max(0, len(rows) - 9)
        self.total = 1 + (remaining + 9) // 10
        self._update_buttons()

    def _update_buttons(self):
        self.children[0].disabled = self.page == 0
        self.children[1].disabled = self.page >= self.total - 1
        self.children[2].label = f"{self.page + 1}/{self.total}"

    def _build_embed(self) -> discord.Embed:
        lang  = self.lang
        start = self.page * LB_PAGE_SIZE
        slice_ = self.all_rows[start:start + LB_PAGE_SIZE]
        medals = ["🥇", "🥈", "🥉"]
        embed = discord.Embed(
            title=f"🏆 {t(lang, 'xp.lb_title', server=self.guild.name)}",
            color=Colors.GOLD.value
        )
        if self.guild.icon:
            embed.set_thumbnail(url=self.guild.icon.url)

        if self.page == 0:
            for i, row in enumerate(self.all_rows[:3]):
                member = self.guild.get_member(row["user_id"])
                name = member.display_name if member else f"Membre #{row['user_id']}"
                embed.add_field(
                    name=f"{medals[i]}  {'Top 1' if i == 0 else 'Top 2' if i == 1 else 'Top 3'}",
                    value=f"**{name}**\nNiv. {row['level']} • {row['xp']:,.0f} XP".replace(",", " "),
                    inline=True
                )
            if len(self.all_rows) > 3:
                embed.add_field(name="\u200b", value="\u200b", inline=False)

        lines = []
        for i, row in enumerate(slice_):
            pos    = start + i + 1
            member = self.guild.get_member(row["user_id"])
            name   = member.display_name if member else f"#{row['user_id']}"
            medal  = medals[pos - 1] if pos <= 3 else f"`#{pos}`"
            progress = discord.utils.escape_markdown(name[:24])
            lines.append(f"{medal}  **{progress}** — Niveau {row['level']}  •  `{row['xp']:,.0f} XP`".replace(",", " "))

        embed.description = "\n".join(lines) if lines else t(lang, "xp.lb_empty")
        if self.own_rank:
            embed.add_field(name="📍 Ta position", value=f"**#{self.own_rank}**", inline=True)
        embed.set_footer(text=t(lang, "xp.lb_page", page=self.page + 1, total=self.total))
        return embed

    async def _build_card(self):
        if self.page == 0:
            slice_rows = self.all_rows[:9]
        else:
            start = 9 + (self.page - 1) * 10
            slice_rows = self.all_rows[start:start + 10]

        entries = []
        for index, row in enumerate(slice_rows):
            rank = index + 1 if self.page == 0 else 9 + (self.page - 1) * 10 + index + 1
            member = self.guild.get_member(row["user_id"])
            entries.append({
                "rank": rank,
                "name": readable(member) if member else f"Membre #{row['user_id']}",
                "level": row["level"],
                "xp": row["xp"],
                "avatar": await avatar_bytes(member),
            })
        footer = f"Ta place #{self.own_rank}" if self.own_rank else "Classement XP"
        card = await leaderboard_card(
            self.guild.name,
            entries,
            self.page,
            self.total,
            self.own_rank or 0,
            footer,
        )
        return discord.File(card, filename="leaderboard.jpg")

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page -= 1
        self._update_buttons()
        await interaction.response.defer()
        try:
            file = await self._build_card()
            await interaction.edit_original_response(attachments=[file], embed=None, view=self)
        except Exception:
            await interaction.edit_original_response(embed=self._build_embed(), attachments=[], view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page += 1
        self._update_buttons()
        await interaction.response.defer()
        try:
            file = await self._build_card()
            await interaction.edit_original_response(attachments=[file], embed=None, view=self)
        except Exception:
            await interaction.edit_original_response(embed=self._build_embed(), attachments=[], view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.primary, disabled=True)
    async def page_label(self, interaction: discord.Interaction, button: discord.ui.Button):
        pass

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True


class XP(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author.bot:
            return
        content = message.content.strip()
        if len(content) < XP_MIN_LENGTH and not message.attachments:
            return
        if content.startswith("+"):
            return

        key = (message.guild.id, message.author.id)
        now = time.time()
        if now - XP_COOLDOWNS.get(key, 0) < XP_COOLDOWN_SECONDS:
            return
        XP_COOLDOWNS[key] = now

        length_bonus = min(10, max(0, len(content) // 50))
        xp_gain = random.randint(XP_MIN, XP_MAX) + length_bonus
        data    = await self.bot.db.add_xp(message.guild.id, message.author.id, xp_gain)
        new_level = level_for_xp(data["xp"])

        if new_level != data["level"]:
            await self.bot.db.set_xp(message.guild.id, message.author.id, data["xp"], new_level)
            guild_settings = await self.bot.db.get_guild_settings(message.guild.id)
            levelup_channel_id = guild_settings.get("levelup_channel_id")
            target_channel = message.guild.get_channel(levelup_channel_id) if levelup_channel_id else message.channel
            delete_after = None if (target_channel and target_channel.id == levelup_channel_id) else 30
            
            if not target_channel:
                target_channel = message.channel
                delete_after = 30
                
            lang = await self.bot.db.get_guild_lang(message.guild.id)

            embed = discord.Embed(
                title=t(lang, "xp.levelup_title"),
                description=t(lang, "xp.levelup_desc", member=message.author.mention, level=new_level),
                color=Colors.GOLD.value,
            )
            embed.set_thumbnail(url=message.author.display_avatar.url)
            
            file = None
            try:
                avatar_data = await avatar_bytes(message.author)
                card = await level_up_card(
                    readable(message.author),
                    new_level,
                    avatar_data,
                )
                file = discord.File(card, filename="levelup.jpg")
                embed.set_image(url="attachment://levelup.jpg")
            except Exception as e:
                pass

            view = LevelUpView(lang)
            if file:
                await target_channel.send(embed=embed, file=file, view=view, delete_after=delete_after)
            else:
                await target_channel.send(embed=embed, view=view, delete_after=delete_after)
            self.bot.dispatch("level_up", message.author, new_level)

    # ── /rank ─────────────────────────────────────────────────────────────────

    async def _send_rank(self, interaction: discord.Interaction, member: discord.Member, ephemeral: bool = False):
        await interaction.response.defer(ephemeral=ephemeral)
        lang   = await self.bot.db.get_guild_lang(interaction.guild_id)
        data   = await self.bot.db.get_xp(interaction.guild.id, member.id)
        rank_pos = await self.bot.db.get_rank(interaction.guild.id, member.id)

        level    = data["level"]
        cur_xp   = data["xp"]
        xp_start = total_xp_for_level(level)
        xp_end   = total_xp_for_level(level + 1)
        progress = cur_xp - xp_start
        needed   = xp_end - xp_start
        
        try:
            avatar_data = await avatar_bytes(member)
            card = await rank_card(
                readable(member),
                rank_pos,
                level,
                progress,
                needed,
                avatar_data,
            )
            file = discord.File(card, filename="rankcard.jpg")
            await interaction.followup.send(file=file)
        except Exception:
            # Fallback to text embed
            filled   = int(20 * progress / needed) if needed > 0 else 0
            bar      = "█" * filled + "░" * (20 - filled)
            color = member.color if member.color != discord.Color.default() else Colors.GOLD
            embed = discord.Embed(title=t(lang, "xp.rank_title", member=member.display_name), color=color)
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.add_field(name=t(lang, "xp.rank_field"),      value=f"#{rank_pos}",                      inline=True)
            embed.add_field(name=t(lang, "xp.level_field"),     value=str(level),                           inline=True)
            embed.add_field(name=t(lang, "xp.messages_label"),  value=str(data["messages"]),                inline=True)
            embed.add_field(name=t(lang, "xp.xp_field"),        value=f"`{bar}` {progress}/{needed} XP",   inline=False)
            await interaction.followup.send(embed=embed)

    @app_commands.command(name="rank", description="Affiche ton rang et ton XP")
    @app_commands.describe(membre="Le membre dont voir le rang (toi-même si vide)")
    async def rank(self, interaction: discord.Interaction, membre: discord.Member = None):
        member = membre or interaction.user
        await self._send_rank(interaction, member)

    # ── /leaderboard ──────────────────────────────────────────────────────────

    @app_commands.command(name="leaderboard", description="Classement XP du serveur (paginé)")
    async def leaderboard(self, interaction: discord.Interaction):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        rows = await self.bot.db.get_leaderboard(interaction.guild.id, 100)
        if not rows:
            return await interaction.response.send_message(embed=error_embed(t(lang, "xp.lb_empty")), ephemeral=True)

        await interaction.response.defer()
        own_rank = await self.bot.db.get_rank(interaction.guild.id, interaction.user.id)
        if not any(row["user_id"] == interaction.user.id for row in rows):
            own_rank = None
        view  = LeaderboardView(rows, interaction.guild, lang, own_rank=own_rank)
        try:
            file = await view._build_card()
            await interaction.followup.send(file=file, view=view)
        except Exception:
            embed = view._build_embed()
            await interaction.followup.send(embed=embed, view=view)

    # ── Admin XP commands ─────────────────────────────────────────────────────

    @app_commands.command(name="setxp", description="Définit l'XP d'un membre")
    @app_commands.describe(membre="Le membre", montant="Le montant d'XP")
    @app_commands.default_permissions(manage_guild=True)
    async def setxp(self, interaction: discord.Interaction, membre: discord.Member, montant: app_commands.Range[int, 0]):
        lang  = await self.bot.db.get_guild_lang(interaction.guild_id)
        level = level_for_xp(montant)
        await self.bot.db.set_xp(interaction.guild.id, membre.id, montant, level)
        await interaction.response.send_message(embed=success_embed(t(lang, "xp.set_success", member=membre.mention, xp=montant, level=level)))

    @app_commands.command(name="addxp", description="Ajoute de l'XP à un membre")
    @app_commands.describe(membre="Le membre", montant="Le montant d'XP à ajouter")
    @app_commands.default_permissions(manage_guild=True)
    async def addxp(self, interaction: discord.Interaction, membre: discord.Member, montant: app_commands.Range[int, 1]):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        data = await self.bot.db.add_xp(interaction.guild.id, membre.id, montant)
        level = level_for_xp(data["xp"])
        await self.bot.db.set_xp(interaction.guild.id, membre.id, data["xp"], level)
        await interaction.response.send_message(
            embed=success_embed(t(lang, "xp.set_success", member=membre.mention, xp=data["xp"], level=level))
        )

    @app_commands.command(name="resetxp", description="Réinitialise l'XP d'un membre")
    @app_commands.describe(membre="Le membre dont réinitialiser l'XP")
    @app_commands.default_permissions(manage_guild=True)
    async def resetxp(self, interaction: discord.Interaction, membre: discord.Member):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        await self.bot.db.reset_xp(interaction.guild.id, membre.id)
        await interaction.response.send_message(embed=success_embed(t(lang, "xp.reset_success", member=membre.mention)))


async def setup(bot: commands.Bot):
    bot.add_view(LevelUpView())
    cog = XP(bot)
    await bot.add_cog(cog)

    for row in await bot.db.get_all_xp():
        correct_level = level_for_xp(row["xp"])
        if row["level"] != correct_level:
            await bot.db.set_xp(row["guild_id"], row["user_id"], row["xp"], correct_level)

    @app_commands.context_menu(name="📊 Voir le profil (XP)")
    async def view_xp_profile_context(interaction: discord.Interaction, member: discord.Member):
        await cog._send_rank(interaction, member, ephemeral=True)
        
    bot.tree.add_command(view_xp_profile_context)
