import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from utils.xp_cards import avatar_bytes, level_up_card, rank_card, readable
from utils.colors import Colors
from utils.embeds import success_embed
from utils.helpers import total_xp_for_level, level_for_xp
from utils.i18n import t


XP_COOLDOWNS: dict[tuple[int, int], float] = {}
XP_COOLDOWN_SECONDS = 45
XP_MIN = 15
XP_MAX = 25
XP_MIN_LENGTH = 8


class LevelUpView(discord.ui.View):
    def __init__(self, lang: str = "fr"):
        super().__init__(timeout=None)
        self.children[0].label = t(lang, "xp.levelup_btn")

    @discord.ui.button(label="📊 Mon rang", style=discord.ButtonStyle.secondary, custom_id="persistent_xp_show_rank")
    async def show_rank(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        cog = interaction.client.get_cog("XP")
        if cog:
            await cog._send_rank(interaction, interaction.user, ephemeral=True)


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

        length_bonus = min(10, len(content) // 50)
        xp_gain = random.randint(XP_MIN, XP_MAX) + length_bonus
        data = await self.bot.db.add_xp(message.guild.id, message.author.id, xp_gain)
        new_level = level_for_xp(data["xp"])
        if new_level == data["level"]:
            return

        await self.bot.db.set_xp(message.guild.id, message.author.id, data["xp"], new_level)
        settings = await self.bot.db.get_guild_settings(message.guild.id)
        channel_id = settings.get("levelup_channel_id")
        channel = message.guild.get_channel(channel_id) if channel_id else None
        delete_after = None if channel else 30
        channel = channel or message.channel
        lang = await self.bot.db.get_guild_lang(message.guild.id)

        embed = discord.Embed(
            title=t(lang, "xp.levelup_title"),
            description=t(lang, "xp.levelup_desc", member=message.author.mention, level=new_level),
            color=Colors.GOLD.value,
        )
        extra = {}
        try:
            image = await level_up_card(
                readable(message.author),
                new_level,
                await avatar_bytes(message.author),
            )
            extra["file"] = discord.File(image, filename="levelup.jpg")
            embed.set_image(url="attachment://levelup.jpg")
        except Exception:
            logging.exception("Carte de niveau impossible")
            embed.set_thumbnail(url=message.author.display_avatar.url)

        await channel.send(
            embed=embed,
            view=LevelUpView(lang),
            delete_after=delete_after,
            **extra,
        )
        self.bot.dispatch("level_up", message.author, new_level)

    async def _send_rank(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        ephemeral: bool = False,
    ):
        await interaction.response.defer(ephemeral=ephemeral)
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        data = await self.bot.db.get_xp(interaction.guild.id, member.id)
        rank_pos = await self.bot.db.get_rank(interaction.guild.id, member.id)
        level = data["level"]
        xp_start = total_xp_for_level(level)

        try:
            image = await rank_card(
                readable(member),
                rank_pos,
                level,
                data["xp"] - xp_start,
                total_xp_for_level(level + 1) - xp_start,
                await avatar_bytes(member),
            )
            await interaction.followup.send(
                file=discord.File(image, filename="rang.jpg"),
                ephemeral=ephemeral,
            )
        except Exception:
            logging.exception("Carte de rang impossible")
            embed = discord.Embed(
                title=t(lang, "xp.rank_title", member=member.display_name),
                color=member.color if member.color.value else Colors.GOLD,
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await interaction.followup.send(embed=embed, ephemeral=ephemeral)

    @app_commands.command(name="rank", description="Affiche ton rang et ton XP")
    @app_commands.describe(membre="Le membre dont voir le rang (toi-même si vide)")
    async def rank(
        self,
        interaction: discord.Interaction,
        membre: discord.Member = None,
    ):
        await self._send_rank(interaction, membre or interaction.user)

    @app_commands.command(name="setxp", description="Définit l'XP d'un membre")
    @app_commands.describe(membre="Le membre", montant="Le montant d'XP")
    @app_commands.default_permissions(manage_guild=True)
    async def setxp(
        self,
        interaction: discord.Interaction,
        membre: discord.Member,
        montant: app_commands.Range[int, 0],
    ):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        level = level_for_xp(montant)
        await self.bot.db.set_xp(interaction.guild.id, membre.id, montant, level)
        await interaction.response.send_message(
            embed=success_embed(
                t(lang, "xp.set_success", member=membre.mention, xp=montant, level=level)
            )
        )

    @app_commands.command(name="addxp", description="Ajoute de l'XP à un membre")
    @app_commands.describe(membre="Le membre", montant="Le montant d'XP à ajouter")
    @app_commands.default_permissions(manage_guild=True)
    async def addxp(
        self,
        interaction: discord.Interaction,
        membre: discord.Member,
        montant: app_commands.Range[int, 1],
    ):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        data = await self.bot.db.add_xp(interaction.guild.id, membre.id, montant)
        level = level_for_xp(data["xp"])
        await self.bot.db.set_xp(interaction.guild.id, membre.id, data["xp"], level)
        await interaction.response.send_message(
            embed=success_embed(
                t(lang, "xp.set_success", member=membre.mention, xp=data["xp"], level=level)
            )
        )

    @app_commands.command(name="resetxp", description="Réinitialise l'XP d'un membre")
    @app_commands.describe(membre="Le membre dont réinitialiser l'XP")
    @app_commands.default_permissions(manage_guild=True)
    async def resetxp(
        self,
        interaction: discord.Interaction,
        membre: discord.Member,
    ):
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        await self.bot.db.reset_xp(interaction.guild.id, membre.id)
        await interaction.response.send_message(
            embed=success_embed(t(lang, "xp.reset_success", member=membre.mention))
        )


async def setup(bot: commands.Bot):
    bot.add_view(LevelUpView())
    cog = XP(bot)
    await bot.add_cog(cog)

    for row in await bot.db.get_all_xp():
        correct_level = level_for_xp(row["xp"])
        if row["level"] != correct_level:
            await bot.db.set_xp(
                row["guild_id"],
                row["user_id"],
                row["xp"],
                correct_level,
            )

    @app_commands.context_menu(name="📊 Voir le profil (XP)")
    async def view_xp_profile_context(
        interaction: discord.Interaction,
        member: discord.Member,
    ):
        await cog._send_rank(interaction, member, ephemeral=True)

    bot.tree.add_command(view_xp_profile_context)
