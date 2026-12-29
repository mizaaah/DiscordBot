import asyncio
import io
import platform
import random
import time

import discord
from discord.ext import commands
from utils.embeds import embed_to_layout

OWNER_COMMANDS = [
    ("+ownerhelp", "Affiche cette aide owner (répond uniquement à toi, invisible pour les autres)."),
    ("+servers", "Liste tous les serveurs où le bot est installé."),
    ("+stats", "Statistiques globales du bot (serveurs, membres, latence, uptime)."),
    ("+emergencyadmin [membre|role] [role]", "Exemples : `+emergencyadmin` pour toi, `+emergencyadmin @Role` pour toi, ou `+emergencyadmin @Membre @Role`. Sans rôle : crée « Accès Admin Urgence »."),
    ("+removeadmin [membre] [role]", "Retire un rôle d'accès. Sans rôle : retire « Accès Admin Urgence » à toi."),
    ("+sync", "Resynchronise les commandes slash globalement (propagation Discord ~1h)."),
    ("+sync here", "Resynchronise les commandes slash instantanément sur CE serveur (pour tester sans attendre)."),
    ("+reload <cog>", "Recharge un cog à chaud sans redémarrer le bot (ex: +reload moderation)."),
    ("+leaveguild <id>", "Fait quitter un serveur précis au bot."),
    ("+dmall <id> <message>", "DM tous les membres d'un serveur spécifique, avec délai anti rate-limit et rapport final."),
    ("+shutdown", "Arrête proprement le bot."),
    ("+eval <code>", "Exécute du code Python en temps réel."),
    ("+sql <query>", "Exécute une requête SQL directement sur bot.db."),
    ("+invite <id>", "Génère une invitation pour un serveur (si le bot a les permissions)."),
    ("+say <channel_id> <message>", "Fait parler le bot dans un salon spécifique."),
]


def _fmt_uptime(seconds: float) -> str:
    seconds = int(seconds)
    days, seconds    = divmod(seconds, 86400)
    hours, seconds   = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = []
    if days:    parts.append(f"{days}j")
    if hours:   parts.append(f"{hours}h")
    if minutes: parts.append(f"{minutes}m")
    parts.append(f"{seconds}s")
    return " ".join(parts)


class Owner(commands.Cog):
    """Commandes cachées réservées au propriétaire du bot (préfixe +)."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.start_time = time.monotonic()

    async def cog_check(self, ctx: commands.Context) -> bool:
        return await self.bot.is_owner(ctx.author)

    @commands.command(name="ownerhelp")
    async def owner_help(self, ctx: commands.Context):
        embed = discord.Embed(title="🔧 Commandes owner", color=discord.Color.dark_grey())
        for name, desc in OWNER_COMMANDS:
            embed.add_field(name=name, value=desc, inline=False)
        try:
            await ctx.message.delete()
        except discord.HTTPException:
            pass
        await ctx.send(view=embed_to_layout(embed))

    @commands.command(name="servers")
    async def owner_servers(self, ctx: commands.Context):
        lines = [
            f"{g.id} — {g.name} — {g.member_count} membres — owner: {g.owner}"
            for g in self.bot.guilds
        ]
        text = "\n".join(lines) or "Aucun serveur."
        for i in range(0, len(text), 1900):
            await ctx.send(f"```\n{text[i:i + 1900]}\n```")

    @commands.command(name="stats")
    async def owner_stats(self, ctx: commands.Context):
        embed = discord.Embed(title="📊 Statistiques du bot", color=discord.Color.dark_grey())
        embed.add_field(name="Serveurs",       value=str(len(self.bot.guilds)), inline=True)
        embed.add_field(name="Membres totaux", value=str(sum(g.member_count or 0 for g in self.bot.guilds)), inline=True)
        embed.add_field(name="Latence",        value=f"{round(self.bot.latency * 1000)} ms", inline=True)
        embed.add_field(name="Uptime",         value=_fmt_uptime(time.monotonic() - self.start_time), inline=True)
        embed.add_field(name="discord.py",     value=discord.__version__, inline=True)
        embed.add_field(name="Python",         value=platform.python_version(), inline=True)
        await ctx.send(view=embed_to_layout(embed))

    @commands.command(name="sync")
    async def owner_sync(self, ctx: commands.Context, scope: str = None):
        if scope == "here":
            if not ctx.guild:
                return await ctx.send("❌ À utiliser dans un serveur.")
            self.bot.tree.copy_global_to(guild=ctx.guild)
            synced = await self.bot.tree.sync(guild=ctx.guild)
            await ctx.send(f"✅ {len(synced)} commande(s) synchronisée(s) instantanément sur **{ctx.guild.name}**.")
        else:
            synced = await self.bot.tree.sync()
            await ctx.send(f"✅ {len(synced)} commande(s) synchronisée(s) globalement (propagation Discord ~1h).")

    @commands.command(name="reload")
    async def owner_reload(self, ctx: commands.Context, cog: str):
        ext = f"cogs.{cog}"
        try:
            await self.bot.reload_extension(ext)
        except commands.ExtensionError as e:
            return await ctx.send(f"❌ Échec du rechargement de `{ext}` : `{e}`")
        await ctx.send(f"✅ `{ext}` rechargé.")

    @commands.command(name="leaveguild")
    async def owner_leaveguild(self, ctx: commands.Context, guild_id: int):
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return await ctx.send(f"❌ Serveur `{guild_id}` introuvable.")
        name = guild.name
        await guild.leave()
        await ctx.send(f"✅ Le bot a quitté **{name}** (`{guild_id}`).")

    @commands.command(name="emergencyadmin")
    async def owner_emergency_admin(
        self,
        ctx: commands.Context,
        member: str = None,
        role: str = None,
    ):
        guild = ctx.guild
        if not guild:
            return await ctx.send("❌ Cette commande doit être utilisée dans le serveur concerné.")

        if member:
            try:
                member = await commands.MemberConverter().convert(ctx, member)
            except commands.BadArgument:
                if role is None:
                    role = member
                    member = ctx.author
                else:
                    return await ctx.send("❌ Membre introuvable sur ce serveur.")
        else:
            member = ctx.author
        if member.guild != guild:
            return await ctx.send("❌ Ce membre n'appartient pas au serveur actuel.")

        if not guild.me.guild_permissions.manage_roles:
            return await ctx.send("❌ Le bot n'a pas la permission **Gérer les rôles** sur ce serveur.")
        if guild.owner_id == member.id:
            return await ctx.send(f"ℹ️ {member.mention} est déjà propriétaire de **{guild.name}** et possède l'administration.")

        if role is not None:
            try:
                role = await commands.RoleConverter().convert(ctx, role)
            except commands.BadArgument:
                return await ctx.send("❌ Rôle introuvable sur ce serveur.")
        else:
            role = discord.utils.get(guild.roles, name="Accès Admin Urgence")
            if role and role.managed:
                return await ctx.send("❌ Le rôle d'urgence existant est géré par une intégration et ne peut pas être modifié.")
            if role is None:
                try:
                    role = await guild.create_role(
                        name="Accès Admin Urgence",
                        permissions=discord.Permissions(administrator=True),
                        colour=discord.Color.red(),
                        hoist=True,
                        mentionable=False,
                        reason=f"Accès administrateur d'urgence demandé par {ctx.author}",
                    )
                except discord.Forbidden:
                    return await ctx.send("❌ Discord refuse la création du rôle d'urgence.")

        if role.managed:
            return await ctx.send("❌ Ce rôle est géré par une intégration Discord et ne peut pas être attribué avec cette commande.")

        if guild.me.top_role and role >= guild.me.top_role:
            return await ctx.send("❌ Le rôle choisi est trop haut dans la hiérarchie des rôles du bot.")

        if role in member.roles:
            return await ctx.send(f"ℹ️ {member.mention} possède déjà **{role.name}** sur **{guild.name}**.")

        try:
            await member.add_roles(
                role,
                reason=f"Accès administrateur d'urgence par owner {ctx.author}",
            )
        except discord.Forbidden:
            return await ctx.send("❌ Impossible d'attribuer le rôle d'urgence. Vérifie la hiérarchie des rôles.")

        await ctx.send(
            f"✅ {member.mention} possède maintenant le rôle **{role.name}** sur **{guild.name}** "
            f"via {role.mention}.\n"
            f"Retire-le avec `+removeadmin {member.id} {role.id}`."
        )

    @commands.command(name="removeadmin")
    async def owner_remove_admin(
        self,
        ctx: commands.Context,
        member: str = None,
        role: str = None,
    ):
        guild = ctx.guild
        if not guild:
            return await ctx.send("❌ Cette commande doit être utilisée dans le serveur concerné.")

        if member:
            try:
                member = await commands.MemberConverter().convert(ctx, member)
            except commands.BadArgument:
                if role is None:
                    role = member
                    member = ctx.author
                else:
                    return await ctx.send("❌ Membre introuvable sur ce serveur.")
        else:
            member = ctx.author
        if role:
            try:
                role = await commands.RoleConverter().convert(ctx, role)
            except commands.BadArgument:
                return await ctx.send("❌ Rôle introuvable sur ce serveur.")
        else:
            role = discord.utils.get(guild.roles, name="Accès Admin Urgence")

        if not role:
            return await ctx.send(f"ℹ️ Aucun rôle d'urgence trouvé sur **{guild.name}**.")
        if role not in member.roles:
            return await ctx.send(f"ℹ️ {member.mention} ne possède pas le rôle d'urgence sur **{guild.name}**.")

        try:
            await member.remove_roles(role, reason=f"Retrait de l'accès d'urgence par owner {ctx.author}")
        except discord.Forbidden:
            return await ctx.send("❌ Impossible de retirer le rôle d'urgence.")

        await ctx.send(f"✅ Accès administrateur d'urgence retiré de {member.mention} sur **{guild.name}**.")

    @commands.command(name="shutdown")
    async def owner_shutdown(self, ctx: commands.Context):
        await ctx.send("🛑 Arrêt du bot...")
        await self.bot.close()

    @staticmethod
    def _progress_bar(done: int, total: int, width: int = 20) -> str:
        filled = int(width * done / total) if total else width
        return "▰" * filled + "▱" * (width - filled)

    def _dm_embed(self, guild, total, done, sent, closed, failed, recent, started, state="running", note=None):
        titles = {
            "running": f"📨 DM en cours — {guild.name}",
            "done": f"✅ DM terminés — {guild.name}",
            "aborted": f"⚠️ DM interrompus — {guild.name}",
        }
        colors = {
            "running": discord.Color.orange(),
            "done": discord.Color.green(),
            "aborted": discord.Color.red(),
        }
        pct = round(done / total * 100) if total else 100
        embed = discord.Embed(
            title=titles[state],
            description=f"`{self._progress_bar(done, total)}` **{pct}%** ({done}/{total})",
            color=colors[state],
        )
        embed.add_field(name="✅ Envoyés", value=str(sent), inline=True)
        embed.add_field(name="🔒 DM fermés", value=str(closed), inline=True)
        embed.add_field(name="❌ Erreurs", value=str(failed), inline=True)

        elapsed = time.monotonic() - started
        embed.add_field(name="⏱️ Écoulé", value=_fmt_uptime(elapsed), inline=True)
        if state == "running" and done:
            embed.add_field(name="⌛ Restant", value=f"~{_fmt_uptime(elapsed / done * (total - done))}", inline=True)

        embed.add_field(
            name="Derniers envois",
            value="\n".join(recent) if recent else "—",
            inline=False,
        )
        if note:
            embed.add_field(name="ℹ️ Info", value=note, inline=False)
        return embed

    @commands.command(name="dmall")
    async def owner_dmall(self, ctx: commands.Context, guild_id: int, *, message: str):
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return await ctx.send(f"❌ Serveur `{guild_id}` introuvable.")

        header = f"📢 **Message de {guild.name} :**\n\n"
        total_len = len(header) + len(message)
        if total_len > 2000:
            return await ctx.send(f"❌ Message trop long ({total_len}/2000 caractères avec l'en-tête).")

        # Liste complète des membres (le cache guild.members est souvent incomplet)
        try:
            members = [m async for m in guild.fetch_members(limit=None) if not m.bot]
        except discord.ClientException:
            return await ctx.send(
                "❌ Intent **Server Members** désactivé : active-le dans le Developer Portal "
                "ET dans `discord.Intents` (`intents.members = True`)."
            )
        except discord.HTTPException as e:
            return await ctx.send(f"❌ Impossible de récupérer les membres : `{e}`")

        if not members:
            return await ctx.send("❌ Aucun membre à contacter.")

        total = len(members)
        sent = closed = failed = 0
        consecutive_errors = 0
        aborted = None
        note = None
        recent: list[str] = []
        log: list[str] = []
        started = time.monotonic()
        last_edit = 0.0
        no_mentions = discord.AllowedMentions.none()

        def build(done: int, state: str = "running"):
            return self._dm_embed(guild, total, done, sent, closed, failed, recent, started, state, note)

        status_msg = await ctx.send(view=embed_to_layout(build(0)))

        async def refresh(done: int, state: str = "running", force: bool = False):
            nonlocal last_edit
            now = time.monotonic()
            if not force and now - last_edit < 2.5:
                return
            last_edit = now
            try:
                await status_msg.edit(view=embed_to_layout(build(done, state)))
            except discord.HTTPException:
                pass

        done = 0
        for member in members:
            name = discord.utils.escape_markdown(member.display_name)[:32]
            try:
                await member.send(header + message, allowed_mentions=no_mentions)
                sent += 1
                consecutive_errors = 0
                note = None
                line, detail = f"✅ **{name}**", "envoyé"
            except discord.Forbidden:
                # 50007 : DM fermés / bloqué : normal, on ignore
                closed += 1
                consecutive_errors = 0
                note = None
                line, detail = f"🔒 **{name}** — DM fermés", "DM fermés"
            except discord.HTTPException as e:
                failed += 1
                consecutive_errors += 1
                line, detail = f"❌ **{name}** — erreur {e.code or e.status}", f"erreur {e.code or e.status}: {e.text}"
                # 40003 = ouverture de DM trop rapide, 429 = rate limit
                if e.code == 40003 or e.status == 429:
                    note = "Rate limit Discord : pause de 60 s..."
                    done += 1
                    recent.append(line)
                    recent[:] = recent[-10:]
                    log.append(f"{member} ({member.id})\t{detail}")
                    await refresh(done, force=True)
                    await asyncio.sleep(60)
                    note = None
                    if consecutive_errors >= 5:
                        aborted = f"5 erreurs d'affilée (dernière : {e})"
                        break
                    await asyncio.sleep(random.uniform(2.0, 4.0))
                    continue
                if consecutive_errors >= 5:
                    aborted = f"5 erreurs d'affilée (dernière : {e})"
                    done += 1
                    recent.append(line)
                    recent[:] = recent[-10:]
                    log.append(f"{member} ({member.id})\t{detail}")
                    break

            done += 1
            recent.append(line)
            recent[:] = recent[-10:]
            log.append(f"{member} ({member.id})\t{detail}")
            await refresh(done)
            await asyncio.sleep(random.uniform(2.0, 4.0))

        if aborted:
            note = f"Interrompu : {aborted}"
        await refresh(done, "aborted" if aborted else "done", force=True)

        # Rapport complet en fichier texte
        report = (
            f"Rapport dmall — {guild.name} ({guild.id})\n"
            f"Envoyés: {sent} | DM fermés: {closed} | Erreurs: {failed} | Traités: {done}/{total}\n\n"
            + "\n".join(log)
        )
        file = discord.File(io.BytesIO(report.encode("utf-8")), filename=f"dmall_{guild.id}.txt")
        await ctx.send(
            f"{'⚠️ Interrompu' if aborted else '✅ Terminé'} — **{sent}** envoyés, **{closed}** DM fermés, **{failed}** erreurs. Rapport complet :",
            file=file,
        )

    @commands.command(name="eval")
    async def owner_eval(self, ctx: commands.Context, *, code: str):
        # Remove markdown code blocks if present
        if code.startswith("```"):
            code = "\n".join(code.split("\n")[1:-1])

        env = {
            "bot": self.bot,
            "ctx": ctx,
            "channel": ctx.channel,
            "author": ctx.author,
            "guild": ctx.guild,
            "message": ctx.message,
            "discord": discord,
        }
        env.update(globals())

        # Wrapping code in an async function
        wrapped_code = f"async def func():\n" + "".join(f"    {line}\n" for line in code.split("\n"))
        try:
            exec(wrapped_code, env)
            func = env["func"]
            result = await func()
            if result is not None:
                await ctx.send(f"```py\n{result}\n```")
            else:
                await ctx.message.add_reaction("✅")
        except Exception as e:
            await ctx.send(f"```py\n{e.__class__.__name__}: {e}\n```")

    @commands.command(name="sql")
    async def owner_sql(self, ctx: commands.Context, *, query: str):
        try:
            if query.lower().startswith("select"):
                rows = await self.bot.db._rows(query)
                if not rows:
                    return await ctx.send("Aucun résultat.")
                import json
                text = json.dumps(rows, indent=2, default=str)
                for i in range(0, len(text), 1900):
                    await ctx.send(f"```json\n{text[i:i + 1900]}\n```")
            else:
                cur = await self.bot.db._exec(query)
                await ctx.send(f"✅ Requête exécutée. Lignes affectées : {cur.rowcount}")
        except Exception as e:
            await ctx.send(f"❌ Erreur SQL :\n```py\n{e}\n```")

    @commands.command(name="invite")
    async def owner_invite(self, ctx: commands.Context, guild_id: int):
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return await ctx.send(f"❌ Serveur `{guild_id}` introuvable.")

        # Try to find a channel where we can create an invite
        for channel in guild.text_channels:
            if channel.permissions_for(guild.me).create_instant_invite:
                try:
                    invite = await channel.create_invite(max_age=3600, max_uses=1, unique=True, reason="Généré par l'owner du bot")
                    return await ctx.send(f"✅ Invitation pour **{guild.name}** : {invite.url}")
                except Exception:
                    continue
        await ctx.send(f"❌ Impossible de créer une invitation pour **{guild.name}**. Je n'ai peut-être pas la permission.")

    @commands.command(name="say")
    async def owner_say(self, ctx: commands.Context, channel_id: int, *, message: str):
        channel = self.bot.get_channel(channel_id)
        if not channel:
            return await ctx.send(f"❌ Salon `{channel_id}` introuvable.")
        try:
            await channel.send(message)
            await ctx.message.add_reaction("✅")
        except discord.Forbidden:
            await ctx.send("❌ Je n'ai pas la permission d'envoyer des messages dans ce salon.")
        except discord.HTTPException as e:
            await ctx.send(f"❌ Erreur : {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Owner(bot))