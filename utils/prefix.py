import inspect
import logging
import shlex
import types
from types import SimpleNamespace
from typing import get_args, get_origin

import discord
from discord import app_commands
from discord.ext import commands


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
        if embed is not None and view is None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        self.done = True
        self.message = await self.ctx.send(content=content, embed=embed, view=view, **kwargs)
        return self.message

    async def defer(self, *, ephemeral=False, thinking=False):
        del ephemeral, thinking
        self.done = True
        async with self.ctx.typing():
            pass

    async def edit_message(self, *, content=None, embed=None, embeds=None, view=None, **kwargs):
        del kwargs
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None and view is None:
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
            "Cette commande utilise un formulaire Discord; utilise sa commande `/`."
        )
        return self.message


class PrefixInteractionFollowup:
    def __init__(self, ctx: commands.Context):
        self.ctx = ctx

    async def send(self, content=None, *, embed=None, embeds=None, view=None,
                   ephemeral=False, wait=False, **kwargs):
        del ephemeral, wait
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None and view is None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        return await self.ctx.send(content=content, embed=embed, view=view, **kwargs)


class PrefixInteraction:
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
        self.type = None
        self.data = {}
        self.namespace = SimpleNamespace()
        self.locale = "fr"
        self.response = PrefixInteractionResponse(ctx)
        self.followup = PrefixInteractionFollowup(ctx)
        self.command = None

    async def original_response(self):
        return self.response.message

    async def edit_original_response(self, *, content=None, embed=None, embeds=None,
                                     view=None, **kwargs):
        if embeds is not None:
            embed = embeds[0] if embeds else embed
        if embed is not None and view is None:
            from utils.embeds import embed_to_layout
            view = embed_to_layout(embed)
            embed = None
        if self.response.message:
            return await self.response.message.edit(content=content, embed=embed, view=view)
        return await self.channel.send(content=content, embed=embed, view=view, **kwargs)


def _parse_args(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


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
    raw_lower = raw.lower()
    return discord.utils.find(
        lambda user:
        user.name.lower() == raw_lower
        or (getattr(user, "global_name", None) or "").lower() == raw_lower,
        bot.users,
    )


def _choice_value(parameter, raw: str):
    choices = getattr(parameter, "choices", None)
    if not choices:
        return raw
    raw_lower = raw.lower()
    for choice in choices:
        name = getattr(choice, "name", "")
        value = getattr(choice, "value", choice)
        if raw_lower in (str(name).lower(), str(value).lower()):
            return value
    return raw


async def _convert_arguments(command: app_commands.Command, interaction: PrefixInteraction,
                             args: list[str]):
    callback = command.callback
    signature = inspect.signature(callback)
    parameters = list(signature.parameters.values())
    while parameters and parameters[0].name in ("self", "cls", "interaction", "ctx"):
        parameters.pop(0)

    app_parameters = {parameter.name: parameter for parameter in getattr(command, "parameters", ())}
    remaining = list(args)
    values = []

    for index, parameter in enumerate(parameters):
        if not remaining:
            if parameter.default is not inspect.Parameter.empty:
                values.append(parameter.default)
            elif parameter.annotation is inspect.Parameter.empty:
                values.append("")
            else:
                raise ValueError(f"argument requis manquant : `{parameter.name}`")
            continue

        raw = " ".join(remaining) if index == len(parameters) - 1 and parameter.annotation is str else remaining.pop(0)
        app_parameter = app_parameters.get(parameter.name)
        if app_parameter:
            choice_value = _choice_value(app_parameter, raw)
            if choice_value != raw:
                value = choice_value
                values.append(value)
                continue

        annotation = parameter.annotation
        annotation_text = str(annotation)
        annotation_origin = get_origin(annotation)
        annotation_args = get_args(annotation)
        if annotation_origin is not None and ("Range" in str(annotation_origin) or "Range" in annotation_text):
            for range_arg in annotation_args:
                if range_arg in (int, float):
                    annotation = range_arg
                    break
        if "Range" in annotation_text and "int" in annotation_text:
            annotation = int
        elif "Range" in annotation_text and "float" in annotation_text:
            annotation = float

        if annotation is discord.Member:
            value = await _resolve_member(interaction.bot, interaction.guild, raw)
        elif annotation is discord.User:
            value = await _resolve_user(interaction.bot, raw)
        elif annotation is discord.Role:
            value = discord.utils.find(
                lambda role: role.name.lower() == raw.lower()
                or str(role.id) == raw.strip("<@&>"),
                interaction.guild.roles if interaction.guild else [],
            )
        elif annotation is discord.TextChannel:
            value = discord.utils.find(
                lambda channel: channel.name.lower() == raw.lower()
                or str(channel.id) == raw.strip("<#>"),
                interaction.guild.channels if interaction.guild else [],
            )
        elif annotation in (
            discord.VoiceChannel,
            discord.StageChannel,
            discord.ForumChannel,
            discord.CategoryChannel,
            discord.Thread,
            discord.abc.GuildChannel,
        ):
            value = discord.utils.find(
                lambda channel:
                getattr(channel, "name", "").lower() == raw.lower()
                or str(getattr(channel, "id", "")) == raw.strip("<#>"),
                interaction.guild.channels if interaction.guild else [],
            )
        elif annotation is bool:
            value = raw.lower() in ("1", "true", "oui", "on", "yes", "y")
        elif annotation is int:
            try:
                value = int(raw.strip().replace(" ", ""))
            except (TypeError, ValueError):
                raise ValueError(f"`{parameter.name}` doit être un nombre entier.")
        elif annotation is float:
            try:
                value = float(raw.replace(",", "."))
            except (TypeError, ValueError):
                raise ValueError(f"`{parameter.name}` doit être un nombre.")
        else:
            value = raw
        values.append(value)

    for parameter, value in zip(parameters, values):
        setattr(interaction.namespace, parameter.name, value)
    return values


def _get_parent_permissions(command: app_commands.Command):
    parent = getattr(command, "parent", None)
    permissions = []
    while parent is not None:
        parent_permissions = getattr(parent, "default_permissions", None)
        if parent_permissions:
            permissions.append(parent_permissions)
        parent = getattr(parent, "parent", None)
    return permissions


def register_slash_prefixes(bot: commands.Bot, prefix: str = "+"):
    top_level = {}
    for command in bot.tree.walk_commands():
        if isinstance(command, app_commands.Command):
            root_name = command.qualified_name.split()[0]
            top_level.setdefault(root_name, []).append(command)

    prefix_count = 0
    for name, commands_found in top_level.items():
        if bot.get_command(name):
            continue

        async def prefix_callback(ctx, *args, _commands=commands_found, _name=name, **kwargs):
            del kwargs
            command = _commands[0]

            if len(_commands) > 1 or len(command.qualified_name.split()) > 1:
                if not args:
                    await ctx.send(f"❌ Sous-commande manquante pour `{prefix}{_name}`.")
                    return
                sub_name = str(args[0]).lower()
                command = next(
                    (
                        item for item in _commands
                        if item.qualified_name.split()[-1].lower() == sub_name
                    ),
                    None,
                )
                if command is None:
                    await ctx.send(f"❌ Sous-commande `{sub_name}` inconnue.")
                    return
                args = args[1:]

            interaction = PrefixInteraction(ctx)
            interaction.command = command

            if ctx.guild:
                try:
                    if await bot.db.is_blacklisted(ctx.guild.id, ctx.author.id):
                        await ctx.send("❌ Tu es blacklisté sur ce serveur.")
                        return
                except Exception:
                    logging.exception("Unable to check prefix blacklist")

            interaction_check = getattr(bot.tree, "interaction_check", None)
            if interaction_check:
                try:
                    allowed = await interaction_check(interaction)
                    if allowed is False:
                        return
                except Exception as error:
                    await ctx.send(f"❌ Vérification de commande refusée : `{error}`")
                    return

            required_permissions = list(_get_parent_permissions(command))
            command_permissions = getattr(command, "default_permissions", None)
            if command_permissions:
                required_permissions.append(command_permissions)
            if ctx.guild:
                user_permissions = getattr(ctx.author, "guild_permissions", None)
                if user_permissions:
                    for required in required_permissions:
                        if not user_permissions.is_superset(required):
                            await ctx.send("❌ Tu n’as pas les permissions requises pour cette commande.")
                            return

            for check in list(getattr(command, "checks", ()) or ()) + list(
                getattr(getattr(command, "parent", None), "checks", ()) or ()
            ):
                try:
                    allowed = await check(interaction)
                    if allowed is False:
                        await ctx.send("❌ Cette commande est restreinte.")
                        return
                except app_commands.CommandError as error:
                    await ctx.send(f"❌ `{error}`")
                    return
                except Exception as error:
                    await ctx.send(f"❌ Vérification refusée : `{error}`")
                    return

            try:
                values = await _convert_arguments(command, interaction, list(args))
                callback = command.callback
                binding = getattr(command, "binding", None)
                signature = inspect.signature(callback)
                first_parameter = next(iter(signature.parameters.values()), None)
                if binding is not None and first_parameter and first_parameter.name in ("self", "cls"):
                    callback = types.MethodType(callback, binding)
                await callback(interaction, *values)
            except discord.Forbidden:
                await ctx.send(
                    f"❌ Le bot n’a pas la permission Discord requise pour `{prefix}{_name}`."
                )
            except discord.HTTPException as error:
                await ctx.send(f"❌ Discord a refusé `{prefix}{_name}` : `{error.text}`")
            except Exception as error:
                logging.error("[PREFIX] Erreur dans %s%s : %s", prefix, _name, error, exc_info=True)
                await ctx.send(f"❌ Impossible d’exécuter `{prefix}{_name}` : `{error}`")

        bot.add_command(commands.command(name=name)(prefix_callback))
        prefix_count += 1

    logging.info("✅ %s alias préfixés enregistrés.", prefix_count)
