"""Rend toutes les slash commands utilisables avec le préfixe +."""

import enum
import inspect
import logging
import shlex
import unicodedata

import discord
from discord import app_commands
from discord.ext import commands

Opt = discord.AppCommandOptionType


def _layout(content, embed, embeds, view):
    """Convertit les embeds en LayoutView, comme l'ancien adaptateur."""
    if embeds:
        embed = embeds[0]
    kwargs = {}
    if embed is not None:
        from utils.embeds import embed_to_layout
        view = embed_to_layout(embed)
    if view is not None:
        kwargs["view"] = view
    if content is not None:
        if isinstance(view, discord.ui.LayoutView):
            view.add_item(discord.ui.TextDisplay(str(content)))
        else:
            kwargs["content"] = content
    return kwargs


async def _send(ctx, content=None, *, embed=None, embeds=None, view=None, **extra):
    for key in ("ephemeral", "wait", "thinking", "tts"):
        extra.pop(key, None)
    return await ctx.send(**_layout(content, embed, embeds, view), **extra)


class _Response:
    def __init__(self, ctx):
        self.ctx, self.done, self.message = ctx, False, None

    def is_done(self):
        return self.done

    async def send_message(self, content=None, **kwargs):
        self.done = True
        self.message = await _send(self.ctx, content, **kwargs)

    async def defer(self, **kwargs):
        self.done = True
        await self.ctx.typing()

    async def edit_message(self, *, content=None, embed=None, embeds=None, view=None, **extra):
        self.done = True
        if self.message:
            await self.message.edit(**_layout(content, embed, embeds, view), **extra)
        else:
            self.message = await _send(self.ctx, content, embed=embed, embeds=embeds, view=view)

    async def send_modal(self, modal):
        del modal
        self.done = True
        await self.ctx.send("⚠️ Cette commande ouvre un formulaire : utilise la version `/`.")


class _Followup:
    def __init__(self, ctx):
        self.ctx = ctx

    async def send(self, content=None, **kwargs):
        return await _send(self.ctx, content, **kwargs)


class PrefixInteraction:
    def __init__(self, ctx, command):
        self.client = self.bot = ctx.bot
        self.guild = ctx.guild
        self.guild_id = ctx.guild.id if ctx.guild else None
        self.channel = ctx.channel
        self.channel_id = ctx.channel.id
        self.user = self.author = ctx.author
        self.message = ctx.message
        self.created_at = ctx.message.created_at
        self.permissions = ctx.channel.permissions_for(ctx.author)
        self.app_permissions = ctx.channel.permissions_for(ctx.guild.me if ctx.guild else ctx.bot.user)
        self.guild_permissions = getattr(ctx.author, "guild_permissions", None)
        self.command = command
        self.type = None
        self.data, self.extras = {}, {}
        self.namespace = app_commands.Namespace.__new__(app_commands.Namespace)
        self.locale = discord.Locale.french
        self.response = _Response(ctx)
        self.followup = _Followup(ctx)

    async def original_response(self):
        return self.response.message

    async def edit_original_response(self, *, content=None, embed=None, embeds=None, view=None, **extra):
        if not self.response.message:
            self.response.message = await _send(self.channel, content, embed=embed, embeds=embeds, view=view)
        else:
            await self.response.message.edit(**_layout(content, embed, embeds, view), **extra)
        return self.response.message


async def _convert_one(ctx, param, annotation, raw):
    if param.choices:
        for choice in param.choices:
            if raw.lower() in (choice.name.lower(), str(choice.value).lower()):
                if "Choice" in str(annotation):
                    return choice
                if isinstance(annotation, enum.EnumMeta):
                    return annotation[choice.name]
                return choice.value
        raise ValueError(f"choix possibles : {', '.join(c.name for c in param.choices)}")

    kind = param.type
    if kind is Opt.string:
        return raw
    if kind is Opt.integer:
        value = int(raw)
    elif kind is Opt.number:
        value = float(raw.replace(",", "."))
    elif kind is Opt.boolean:
        if raw.lower() in ("oui", "true", "1", "on", "yes"):
            return True
        if raw.lower() in ("non", "false", "0", "off", "no"):
            return False
        raise ValueError("réponds par oui ou non")
    elif kind is Opt.user:
        if "Member" in str(annotation) and "User" not in str(annotation):
            return await commands.MemberConverter().convert(ctx, raw)
        try:
            return await commands.MemberConverter().convert(ctx, raw)
        except commands.BadArgument:
            return await commands.UserConverter().convert(ctx, raw)
    elif kind is Opt.role:
        query = unicodedata.normalize("NFKD", raw)
        query = "".join(
            char for char in query
            if unicodedata.category(char)[0] != "M"
        ).lower().replace("@", "").replace("#", "").strip()
        roles = [
            role for role in ctx.guild.roles
            if role != ctx.guild.default_role
        ]

        if raw.isdigit():
            role = ctx.guild.get_role(int(raw))
            if role:
                return role

        for role in roles:
            name = unicodedata.normalize("NFKD", role.name)
            name = "".join(
                char for char in name
                if unicodedata.category(char)[0] != "M"
            ).lower().replace("@", "").replace("#", "").strip()
            if name == query:
                return role

        matches = [
            role for role in roles
            if query and query in unicodedata.normalize("NFKD", role.name).lower()
        ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            return sorted(
                matches,
                key=lambda role: (
                    abs(len(role.name) - len(raw)),
                    role.name.lower(),
                ),
            )[0]

        raise ValueError(f"Rôle « {raw} » introuvable.")
    elif kind is Opt.channel:
        try:
            return await commands.GuildChannelConverter().convert(ctx, raw)
        except commands.BadArgument:
            return await commands.ThreadConverter().convert(ctx, raw)
    else:
        raise ValueError("ce type d'argument n'est disponible qu'avec `/`")

    if (param.min_value is not None and value < param.min_value) or (
        param.max_value is not None and value > param.max_value
    ):
        raise ValueError(f"valeur entre {param.min_value} et {param.max_value}")
    return value


async def _convert(ctx, command, text):
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.quotes = '"'
    lexer.escape = ""
    params = command.parameters
    signature = inspect.signature(command.callback, eval_str=True).parameters
    values = {}

    for index, param in enumerate(params):
        rest = lexer.instream.read() if index == len(params) - 1 and param.type is Opt.string else None
        if rest is not None:
            raw = rest.strip() or None
        elif param.type is Opt.attachment:
            raw = None
        else:
            raw = lexer.get_token()

        if param.type is Opt.attachment and ctx.message.attachments:
            values[param.name] = ctx.message.attachments[0]
        elif raw is None:
            if param.required:
                raise ValueError(f"argument manquant : `{param.display_name}`")
        else:
            values[param.name] = await _convert_one(ctx, param, signature[param.name].annotation, raw)
    return values


async def _run(ctx, command, text):
    interaction = PrefixInteraction(ctx, command)
    bot = ctx.bot

    if not await bot.tree.interaction_check(interaction):
        return
    groups, parent = [], command.parent
    while parent:
        groups.append(parent)
        parent = parent.parent
    root = groups[-1] if groups else command

    if root.guild_only and not ctx.guild:
        raise app_commands.NoPrivateMessage()
    if root.default_permissions:
        if not ctx.guild or not interaction.permissions.is_superset(root.default_permissions):
            raise app_commands.MissingPermissions(["permissions du serveur"])

    binding = command.binding
    if isinstance(binding, commands.Cog):
        if not await discord.utils.maybe_coroutine(binding.interaction_check, interaction):
            return
    for group in reversed(groups):
        if not await discord.utils.maybe_coroutine(group.interaction_check, interaction):
            return
    for check in command.checks:
        if not await discord.utils.maybe_coroutine(check, interaction):
            raise app_commands.CheckFailure("tu ne peux pas utiliser cette commande ici")

    values = await _convert(ctx, command, text)
    interaction.namespace.__dict__.update(values)
    args = (binding, interaction) if binding else (interaction,)
    await command.callback(*args, **values)


def register_slash_prefixes(bot: commands.Bot):
    """À appeler dans setup_hook, après le chargement des cogs."""

    def make_prefix(root):
        async def callback(ctx, *, text: str = ""):
            command = root
            while isinstance(command, app_commands.Group):
                word, _, text = text.strip().partition(" ")
                child = command.get_command(word.lower())
                if child is None:
                    names = ", ".join(c.name for c in command.commands)
                    await ctx.send(f"❌ Sous-commandes de `+{command.qualified_name}` : {names}")
                    return
                command = child
            try:
                await _run(ctx, command, text.strip())
            except Exception as error:
                if isinstance(error, app_commands.CommandInvokeError):
                    error = error.original
                logging.error("[PREFIX] +%s : %s", command.qualified_name, error, exc_info=True)
                await ctx.send(
                    f"❌ `+{command.qualified_name}` : {error}",
                    allowed_mentions=discord.AllowedMentions.none(),
                )

        return commands.Command(callback, name=root.name)

    count = 0
    for root in bot.tree.get_commands(type=discord.AppCommandType.chat_input):
        if bot.get_command(root.name):
            logging.warning("+%s existe déjà, alias ignoré", root.name)
            continue
        bot.add_command(make_prefix(root))
        count += 1
    logging.info("✅ %s alias préfixés enregistrés.", count)
