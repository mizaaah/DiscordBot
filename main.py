import asyncio
import os
import sys
import traceback
import logging
import logging.handlers
import inspect
import types
from types import SimpleNamespace
from typing import get_args, get_origin
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

from database.db import Database
from utils.i18n import t

load_dotenv()

try:
    from cogs.systems.tickets import _open_ticket
except ImportError:
    _open_ticket = None

class ErrorHelpView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @discord.ui.button(label="🆘 Demander de l'aide", style=discord.ButtonStyle.danger, custom_id="error_help_ticket")
    async def help_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if _open_ticket:
            await _open_ticket(interaction.client, interaction, category="Support")
        else:
            await interaction.response.send_message("Le système de tickets n'est pas disponible pour le moment.", ephemeral=True)


class PrefixInteractionResponse:
    def __init__(self, ctx: commands.Context):
        self.ctx = ctx
        self.done = False
        self.message = None

    def is_done(self):
        return self.done

    async def send_message(self, content=None, *, embed=None, embeds=None, view=None,
                           ephemeral=False, tts=False, **kwargs):
        del ephemeral, tts
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        self.done = True
        self.message = await self.ctx.send(content=content, embed=embed, view=view, **kwargs)
        return self.message

    async def defer(self, *, ephemeral=False, thinking=False):
        del ephemeral, thinking
        if getattr(self.ctx, "typing", None):
            async with self.ctx.typing():
                pass
        self.done = True

    async def edit_message(self, *, content=None, embed=None, embeds=None, view=None, **kwargs):
        del kwargs
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        self.done = True
        if self.message:
            return await self.message.edit(content=content, embed=embed, view=view)
        self.message = await self.ctx.send(content=content, embed=embed, view=view)
        return self.message

    async def send_modal(self, modal):
        del modal
        self.done = True
        self.message = await self.ctx.send(
            "⚠️ Cette commande utilise une fenêtre interactive. "
            "Utilise sa commande `/` associée pour ouvrir le formulaire."
        )
        return self.message


class PrefixInteractionFollowup:
    def __init__(self, ctx: commands.Context):
        self.ctx = ctx

    async def send(self, content=None, *, embed=None, embeds=None, view=None, ephemeral=False, **kwargs):
        del ephemeral
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        return await self.ctx.send(content=content, embed=embed, view=view, **kwargs)


class PrefixInteraction:
    """Minimal Interaction adapter that lets slash callbacks run from +commands."""

    def __init__(self, ctx: commands.Context):
        self.client = ctx.bot
        self.bot = ctx.bot
        self.guild = ctx.guild
        self.guild_id = ctx.guild.id if ctx.guild else None
        self.channel = ctx.channel
        self.channel_id = ctx.channel.id if ctx.channel else None
        self.user = ctx.author
        self.author = ctx.author
        self.message = ctx.message
        self.created_at = ctx.message.created_at
        self.guild_permissions = getattr(ctx.author, "guild_permissions", None)
        self.permissions = self.guild_permissions
        self.app_permissions = getattr(ctx.guild, "me", None)
        # Discord 2.7+ exposes application-command interactions under different
        # enum names. Prefix interactions have no real Discord InteractionType.
        self.type = None
        self.data = {}
        self.namespace = SimpleNamespace()
        self.locale = getattr(ctx, "locale", "fr")
        self.response = PrefixInteractionResponse(ctx)
        self.followup = PrefixInteractionFollowup(ctx)
        self.command = None

    async def original_response(self):
        if self.response.message:
            return self.response.message
        return None

    async def edit_original_response(self, *, content=None, embed=None, embeds=None, view=None, **kwargs):
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        if self.response.message:
            return await self.response.message.edit(content=content, embed=embed, view=view, **kwargs)
        return await self.channel.send(content=content, embed=embed, view=view, **kwargs)


class Bot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        owner_id = os.getenv("OWNER_ID")
        super().__init__(
            command_prefix=commands.when_mentioned_or("+"),
            intents=intents,
            help_command=None,
            owner_id=int(owner_id) if owner_id else None,
        )
        self.db = Database()
        self._presence_index = 0

    async def setup_hook(self):
        await self.db.connect()
        logging.info("✅ Base de données connectée.")

        async def check_blacklist(interaction: discord.Interaction):
            if interaction.guild_id and interaction.guild and interaction.user.id != interaction.guild.owner_id:
                if await self.db.is_blacklisted(interaction.guild_id, interaction.user.id):
                    try:
                        await interaction.response.send_message("❌ Tu es sur la Blacklist de ce serveur, tu ne peux pas utiliser le bot.", ephemeral=True)
                    except discord.HTTPException:
                        pass
                    return False
            return True

        self.tree.interaction_check = check_blacklist

        cogs_dir = Path("cogs")
        for file in cogs_dir.rglob("*.py"):
            if file.name.startswith("_"):
                continue
            cog_path = ".".join(file.parts).replace(".py", "")
            try:
                await self.load_extension(cog_path)
                logging.info(f"✅ Cog chargé : {cog_path}")
            except Exception as e:
                logging.error(f"❌ Erreur lors du chargement de {cog_path} : {e}", exc_info=True)

        await self.tree.sync()
        logging.info("✅ Slash commands synchronisées.")
        self._register_slash_prefixes()

    def _register_slash_prefixes(self):
        """Expose every registered slash command under the + prefix."""
        top_level = {}
        prefix_count = 0

        for command in self.tree.walk_commands():
            if isinstance(command, app_commands.Command):
                root_name = command.qualified_name.split()[0]
                top_level.setdefault(root_name, []).append(command)

        for name, commands_found in top_level.items():
            if self.get_command(name):
                continue

            async def prefix_callback(ctx, *args, _commands=commands_found, _name=name, **kwargs):
                command = _commands[0]

                if len(_commands) > 1 or len(command.qualified_name.split()) > 1:
                    if not args:
                        await ctx.send(
                            f"❌ Sous-commande manquante pour `+{_name}`.",
                        )
                        return
                    sub_name = str(args[0]).lower()
                    command = next(
                        (item for item in _commands
                         if item.qualified_name.split()[-1].lower() == sub_name),
                        None,
                    )
                    if command is None:
                        await ctx.send(f"❌ Sous-commande `{sub_name}` inconnue.")
                        return
                    args = args[1:]

                interaction = PrefixInteraction(ctx)
                interaction.command = command
                try:
                    default_permissions = getattr(command, "default_permissions", None)
                    if (
                        ctx.guild
                        and default_permissions
                        and not ctx.author.guild_permissions.is_superset(default_permissions)
                    ):
                        await ctx.send("❌ Tu n’as pas les permissions requises pour cette commande.")
                        return

                    for check in getattr(command, "checks", ()) or ():
                        if not await check(interaction):
                            await ctx.send("❌ Cette commande est restreinte sur ce serveur.")
                            return

                    values = await self._convert_prefix_arguments(command, interaction, args)
                    callback = command.callback
                    binding = getattr(command, "binding", None)
                    signature = inspect.signature(callback)
                    parameters = list(signature.parameters.values())
                    if binding is not None and parameters and parameters[0].name in ("self", "cls"):
                        callback = types.MethodType(callback, binding)
                    await callback(interaction, *values)
                except Exception as error:
                    logging.error(
                        "[PREFIX] Erreur dans +%s : %s",
                        _name,
                        error,
                        exc_info=True,
                    )
                    if isinstance(error, discord.Forbidden):
                        await ctx.send(
                            f"❌ Le bot n’a pas la permission Discord requise pour `+{_name}` "
                            "(50013). Vérifiez les permissions du rôle du bot."
                        )
                    elif isinstance(error, discord.HTTPException):
                        await ctx.send(f"❌ Discord a refusé `+{_name}` : `{error.text}`")
                    else:
                        await ctx.send(f"❌ Impossible d’exécuter `+{_name}` : `{error}`")

            prefix_command = commands.command(name=name)(prefix_callback)
            self.add_command(prefix_command)
            prefix_count += 1
            logging.info(f"✅ Alias préfixé enregistré : +{name}")
        logging.info(f"✅ {prefix_count} alias préfixés enregistrés.")

    @staticmethod
    async def _resolve_member(bot: commands.Bot, guild: discord.Guild, raw: str):
        if not guild:
            return None
        raw = raw.strip()
        if raw.startswith("<@") and raw.endswith(">"):
            raw = raw[2:-1].lstrip("!&")
        if raw.isdigit():
            member = guild.get_member(int(raw))
            if member:
                return member
            try:
                return await guild.fetch_member(int(raw))
            except (discord.NotFound, discord.HTTPException):
                return None
        raw_lower = raw.lower()
        return discord.utils.find(
            lambda member:
            member.name.lower() == raw_lower
            or member.display_name.lower() == raw_lower
            or (member.nick and member.nick.lower() == raw_lower),
            guild.members,
        )

    async def _resolve_user(bot: commands.Bot, raw: str):
        raw = raw.strip()
        if raw.startswith("<@") and raw.endswith(">"):
            raw = raw[2:-1].lstrip("!&")
        if raw.isdigit():
            try:
                return await bot.fetch_user(int(raw))
            except (discord.NotFound, discord.HTTPException):
                return None
        if hasattr(bot, "users"):
            raw_lower = raw.lower()
            return discord.utils.find(
                lambda user:
                user.name.lower() == raw_lower
                or (getattr(user, "global_name", None) or "").lower() == raw_lower,
                bot.users,
            )
        return None

    async def _convert_prefix_arguments(self, command, interaction, args):
        signature = inspect.signature(command.callback)
        parameters = list(signature.parameters.values())
        while parameters and parameters[0].name in ("self", "cls", "interaction", "ctx"):
            parameters.pop(0)

        values = []
        remaining = list(args)
        for index, parameter in enumerate(parameters):
            if not remaining:
                if parameter.default is not inspect.Parameter.empty:
                    values.append(parameter.default)
                elif parameter.annotation is str:
                    raise ValueError(f"argument requis manquant : `{parameter.name}`")
                elif parameter.annotation is inspect.Parameter.empty:
                    values.append("")
                else:
                    raise ValueError(f"argument requis manquant : `{parameter.name}`")
                continue

            annotation = parameter.annotation
            annotation_text = str(annotation)
            annotation_origin = get_origin(annotation)
            annotation_args = get_args(annotation)
            if annotation_origin is not None and (
                "Range" in str(annotation_origin)
                or "Range" in annotation_text
            ):
                for range_arg in annotation_args:
                    if range_arg in (int, float):
                        annotation = range_arg
                        break
                    elif isinstance(range_arg, type) and range_arg.__name__ in ("int", "float"):
                        annotation = range_arg
                        break
            if "Range" in annotation_text and "int" in annotation_text:
                annotation = int
            elif "Range" in annotation_text and "float" in annotation_text:
                annotation = float
            annotation_origin = get_origin(annotation)
            if annotation_origin is not None:
                annotation_args = get_args(annotation)
                if annotation_args:
                    annotation = annotation_args[0]
            raw = " ".join(remaining) if parameter.annotation is str and index == len(parameters) - 1 else remaining.pop(0)

            if annotation is discord.Member:
                value = await self._resolve_member(interaction.bot, interaction.guild, str(raw))
            elif annotation is discord.User:
                value = await self._resolve_user(interaction.bot, str(raw))
            elif annotation is discord.Role:
                value = discord.utils.find(
                    lambda role: role.name.lower() == str(raw).lower()
                    or str(role.id) == str(raw).strip("<@&>"),
                    interaction.guild.roles if interaction.guild else [],
                )
            elif annotation is discord.TextChannel:
                value = discord.utils.find(
                    lambda channel: channel.name.lower() == str(raw).lower()
                    or str(channel.id) == str(raw).strip("<#>"),
                    interaction.guild.channels if interaction.guild else [],
                )
            elif annotation in (
                discord.VoiceChannel,
                discord.StageChannel,
                discord.ForumChannel,
                discord.CategoryChannel,
                discord.Thread,
            ):
                value = discord.utils.find(
                    lambda channel:
                    getattr(channel, "name", "").lower() == str(raw).lower()
                    or str(getattr(channel, "id", "")) == str(raw).strip("<#>"),
                    interaction.guild.channels if interaction.guild else [],
                )
            elif annotation in (discord.abc.GuildChannel, discord.CategoryChannel, discord.Thread):
                value = discord.utils.find(
                    lambda channel: getattr(channel, "name", "").lower() == str(raw).lower()
                    or str(getattr(channel, "id", "")) == str(raw).strip("<#>"),
                    interaction.guild.channels if interaction.guild else [],
                )
            elif annotation is bool:
                value = str(raw).lower() in ("1", "true", "oui", "on", "yes", "y")
            elif annotation is int:
                try:
                    value = int(str(raw).strip().replace(" ", ""))
                except (TypeError, ValueError):
                    value = 0
            elif annotation is float:
                try:
                    value = float(str(raw).replace(",", "."))
                except (TypeError, ValueError):
                    value = 0.0
            else:
                value = raw
            values.append(value)
        for parameter, value in zip(parameters, values):
            setattr(interaction.namespace, parameter.name, value)
        return values

    async def on_ready(self):
        logging.info(f"🤖 Bot connecté : {self.user} (ID: {self.user.id})")
        logging.info(f"📡 Sur {len(self.guilds)} serveur(s)")
        await self.change_presence(
            status=discord.Status.dnd,
            activity=discord.CustomActivity(name="17th")
        )

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        # Prefix commands (+...) are owner-only utilities. Stay silent for anyone
        # else so the "+" prefix doesn't reveal that hidden commands even exist.
        if isinstance(error, (commands.CommandNotFound, commands.CheckFailure)):
            return
        if await self.is_owner(ctx.author):
            await ctx.send(f"❌ `{error}`")
        logging.error(f"[ERREUR prefix] {error}", exc_info=True)

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if interaction.response.is_done():
            send = interaction.followup.send
        else:
            send = interaction.response.send_message

        lang = await self.db.get_guild_lang(interaction.guild_id) if interaction.guild_id else "fr"

        if isinstance(error, app_commands.MissingPermissions):
            await send(t(lang, "err.missing_permissions"), view=ErrorHelpView(), ephemeral=True)
        elif isinstance(error, app_commands.BotMissingPermissions):
            missing = ", ".join(error.missing_permissions)
            await send(t(lang, "err.bot_missing_permissions", missing=missing), ephemeral=True)
        elif isinstance(error, app_commands.CommandOnCooldown):
            await send(t(lang, "err.on_cooldown", seconds=f"{error.retry_after:.1f}"), ephemeral=True)
        elif isinstance(error, app_commands.NoPrivateMessage):
            await send(t(lang, "err.no_private_message"), ephemeral=True)
        else:
            logging.error(f"[ERREUR] {error}", exc_info=True)
            await send(t(lang, "err.unexpected", error=error), ephemeral=True)

    async def close(self):
        await self.db.close()
        await super().close()


async def main():
    logger = logging.getLogger('discord')
    logger.setLevel(logging.INFO)
    handler = logging.handlers.RotatingFileHandler(
        filename='discord.log',
        encoding='utf-8',
        maxBytes=32 * 1024 * 1024,  # 32 MiB
        backupCount=5,
    )
    dt_fmt = '%Y-%m-%d %H:%M:%S'
    formatter = logging.Formatter('[{asctime}] [{levelname:<8}] {name}: {message}', dt_fmt, style='{')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    token = os.getenv("DISCORD_TOKEN")
    if not token:
        logging.error("❌ DISCORD_TOKEN manquant dans le fichier .env")
        sys.exit(1)

    bot = Bot()
    async with bot:
        await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
