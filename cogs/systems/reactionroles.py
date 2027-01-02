import logging
import os

import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import Colors
from utils.embeds import error_embed, info_embed, success_embed
from utils.i18n import t


STYLE_MAP = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}
BANNER_DIR = "data/banners"
IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "gif", "webp")


def find_banner(panel_id: int):
    for extension in IMAGE_EXTENSIONS:
        path = os.path.join(BANNER_DIR, f"{panel_id}.{extension}")
        if os.path.exists(path):
            return path
    return None


def delete_banner(panel_id: int):
    while path := find_banner(panel_id):
        os.remove(path)


def image_extension(attachment: discord.Attachment):
    if not attachment.filename or "." not in attachment.filename:
        return None
    extension = attachment.filename.rsplit(".", 1)[-1].lower()
    return extension if extension in IMAGE_EXTENSIONS else None


async def save_banner(panel_id: int, attachment: discord.Attachment):
    data = await attachment.read()
    os.makedirs(BANNER_DIR, exist_ok=True)
    delete_banner(panel_id)
    extension = image_extension(attachment)
    if not extension:
        raise ValueError("Format de bannière invalide.")
    with open(os.path.join(BANNER_DIR, f"{panel_id}.{extension}"), "wb") as file:
        file.write(data)


class RoleButton(discord.ui.Button):
    def __init__(self, data: dict, exclusive: bool = False):
        super().__init__(
            label=data["label"],
            emoji=data["emoji"] or None,
            style=STYLE_MAP.get(data["style"], discord.ButtonStyle.secondary),
            custom_id=f"rr_{data['id']}",
        )
        self.role_id = data["role_id"]
        self.panel_id = data["panel_id"]
        self.exclusive = exclusive

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        db = interaction.client.db
        lang = await db.get_guild_lang(interaction.guild_id)
        guild = interaction.guild
        member = interaction.user

        async def reply(embed):
            await interaction.followup.send(embed=embed, ephemeral=True)

        role = guild.get_role(self.role_id)
        if not role:
            return await reply(error_embed(t(lang, "rr.role_gone")))
        if role >= guild.me.top_role:
            return await reply(error_embed(t(lang, "rr.role_too_high")))

        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Rôle réactif : retrait")
                return await reply(info_embed(t(lang, "rr.role_removed", role=role.name)))

            old_roles = []
            if self.exclusive:
                ids = {
                    button["role_id"]
                    for button in await db.get_rr_buttons(self.panel_id)
                } - {self.role_id}
                old_roles = [
                    member_role
                    for member_role in member.roles
                    if member_role.id in ids
                ]

            await member.add_roles(role, reason="Rôle réactif : attribution")
            if old_roles:
                await member.remove_roles(*old_roles, reason="Rôle réactif exclusif")
        except discord.Forbidden:
            return await reply(error_embed("Je n'ai pas la permission de modifier ce rôle."))

        if old_roles:
            old = ", ".join(member_role.name for member_role in old_roles)
            await reply(success_embed(t(lang, "rr.role_added_exclusive", role=role.name, old=old)))
        else:
            await reply(success_embed(t(lang, "rr.role_added", role=role.name)))


def build_rr_layout(panel: dict, buttons: list, lang: str = None):
    layout = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container(accent_color=Colors.INFO)
    exclusive = bool(panel.get("exclusive"))

    banner = find_banner(panel["id"]) if panel.get("id") else None
    if banner:
        name = "banniere" + os.path.splitext(banner)[1]
        container.add_item(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(media=f"attachment://{name}")
            )
        )

    title = panel.get("title")
    header = f"## {title}" if title else ""
    if panel.get("description"):
        description = panel["description"].replace("\\n", "\n")
        header = f"{header}\n{description}" if header else description
    if header:
        container.add_item(discord.ui.TextDisplay(header))

    if buttons:
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))
        items = [RoleButton(dict(button), exclusive) for button in buttons]
        for start in range(0, len(items), 5):
            container.add_item(
                discord.ui.ActionRow(*items[start:start + 5])
            )

    if lang:
        key = "rr.panel_footer_exclusive" if exclusive else "rr.panel_footer"
        container.add_item(discord.ui.TextDisplay(f"-# {t(lang, key)}"))

    layout.add_item(container)
    return layout


class ReactionRoles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        for panel in await self.bot.db.get_all_rr_panels_global():
            buttons = await self.bot.db.get_rr_buttons(panel["id"])
            if buttons:
                layout = build_rr_layout(dict(panel), buttons)
                self.bot.add_view(layout, message_id=panel["message_id"])

    rr_group = app_commands.Group(
        name="rr",
        description="Gestion des rôles réactifs",
        guild_only=True,
        default_permissions=discord.Permissions(manage_roles=True),
    )

    async def _reply(self, interaction: discord.Interaction, embed: discord.Embed):
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _start(self, interaction: discord.Interaction, panel_id: int):
        await interaction.response.defer(ephemeral=True)
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        panel = await self.bot.db.get_rr_panel_by_id(panel_id, interaction.guild_id)
        if not panel:
            await self._reply(interaction, error_embed(t(lang, "rr.panel_not_found", panel_id=panel_id)))
            return lang, None
        return lang, dict(panel)

    async def _rebuild_panel(self, guild: discord.Guild, panel: dict, lang: str) -> bool:
        channel = guild.get_channel(panel["channel_id"])
        if not channel:
            return False
        buttons = await self.bot.db.get_rr_buttons(panel["id"])
        layout = build_rr_layout(panel, buttons, lang)
        banner = find_banner(panel["id"])
        files = []
        if banner:
            files.append(discord.File(banner, filename="banniere" + os.path.splitext(banner)[1]))
        try:
            message = await channel.fetch_message(panel["message_id"])
            await message.edit(content=None, embed=None, attachments=files, view=layout)
        except discord.HTTPException:
            logging.exception("Impossible de mettre a jour le panel %s", panel["id"])
            return False
        if buttons:
            self.bot.add_view(layout, message_id=message.id)
        return True

    async def _panel_autocomplete(self, interaction: discord.Interaction, current: str):
        choices = []
        for panel in await self.bot.db.get_all_rr_panels(interaction.guild_id):
            label = f"#{panel['id']} — {panel['title']}"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=panel["id"]))
        return choices[:25]

    async def _button_autocomplete(self, interaction: discord.Interaction, current: str):
        panel_id = interaction.namespace.panel_id
        if not panel_id or not await self.bot.db.get_rr_panel_by_id(panel_id, interaction.guild_id):
            return []
        choices = []
        for button in await self.bot.db.get_rr_buttons(panel_id):
            role = interaction.guild.get_role(button["role_id"])
            label = f"#{button['id']} — {button['label']} → {role.name if role else '???'}"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=button["id"]))
        return choices[:25]

    @rr_group.command(name="create", description="Crée un panel de rôles réactifs dans un salon")
    @app_commands.describe(
        salon="Le salon où envoyer le panel",
        titre="Le titre du panel (laisser vide pour aucun titre)",
        description="Description (optionnel, \\n pour aller à la ligne)",
        exclusif="Un seul rôle du panel à la fois",
        banniere="Image affichée en haut du panel (optionnel)",
    )
    async def rr_create(
        self,
        interaction: discord.Interaction,
        salon: discord.TextChannel,
        titre: app_commands.Range[str, 1, 200] = None,
        description: app_commands.Range[str, 1, 1500] = None,
        exclusif: bool = False,
        banniere: discord.Attachment = None,
    ):
        await interaction.response.defer(ephemeral=True)
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        if banniere and not image_extension(banniere):
            return await self._reply(interaction, error_embed("La bannière doit être une image."))

        panel = {"title": titre, "description": description, "exclusive": exclusif}
        try:
            message = await salon.send(view=build_rr_layout(panel, [], lang))
        except discord.Forbidden:
            return await self._reply(interaction, error_embed(f"Je ne peux pas écrire dans {salon.mention}."))

        panel_id = await self.bot.db.create_rr_panel(
            interaction.guild_id,
            salon.id,
            message.id,
            titre or "",
            description,
            exclusive=exclusif,
        )
        if banniere:
            await save_banner(panel_id, banniere)
            panel.update(id=panel_id, channel_id=salon.id, message_id=message.id)
            if not await self._rebuild_panel(interaction.guild, panel, lang):
                await self._reply(interaction, error_embed("Panel créé, mais la bannière n'a pas pu être affichée."))

        await self._reply(
            interaction,
            success_embed(t(lang, "rr.create_success", panel_id=panel_id, channel=salon.mention)),
        )

    @rr_group.command(name="banner", description="Ajoute ou retire la bannière d'un panel")
    @app_commands.describe(
        panel_id="L'ID du panel",
        banniere="Nouvelle image (laisser vide pour retirer)",
    )
    @app_commands.autocomplete(panel_id=_panel_autocomplete)
    async def rr_banner(
        self,
        interaction: discord.Interaction,
        panel_id: int,
        banniere: discord.Attachment = None,
    ):
        lang, panel = await self._start(interaction, panel_id)
        if not panel:
            return
        if banniere and not image_extension(banniere):
            return await self._reply(interaction, error_embed("La bannière doit être une image."))

        if banniere:
            await save_banner(panel_id, banniere)
        else:
            delete_banner(panel_id)

        if not await self._rebuild_panel(interaction.guild, panel, lang):
            return await self._reply(interaction, error_embed("Impossible de modifier le message du panel."))
        await self._reply(
            interaction,
            success_embed("Bannière mise à jour." if banniere else "Bannière retirée."),
        )

    @rr_group.command(name="modif", description="Modifie un panel de rôles réactifs")
    @app_commands.describe(
        panel_id="L'ID du panel à modifier",
        titre="Nouveau titre (laisser vide pour aucun titre)",
        description="Nouvelle description (laisser vide pour retirer)",
        exclusif="Activer ou désactiver le mode exclusif",
        salon="Déplacer le panel dans un autre salon",
        banniere="Nouvelle bannière (laisser vide pour ne pas changer)",
    )
    @app_commands.autocomplete(panel_id=_panel_autocomplete)
    async def rr_modif(
        self,
        interaction: discord.Interaction,
        panel_id: int,
        titre: str = None,
        description: str = None,
        exclusif: bool = None,
        salon: discord.TextChannel = None,
        banniere: discord.Attachment = None,
    ):
        lang, panel = await self._start(interaction, panel_id)
        if not panel:
            return
        source_channel_id = panel["channel_id"]
        current_title = panel.get("title") or "Aucun titre"
        current_description = panel.get("description") or "Aucune description"
        current_exclusive = "Oui" if panel.get("exclusive") else "Non"
        await interaction.followup.send(
            embed=info_embed(
                f"**Valeurs actuelles**\n"
                f"Titre : `{current_title}`\n"
                f"Description : `{current_description}`\n"
                f"Exclusif : `{current_exclusive}`"
            ),
            ephemeral=True,
        )
        if banniere and not image_extension(banniere):
            return await self._reply(
                interaction,
                error_embed("La bannière doit être une image."),
            )

        if titre is not None:
            panel["title"] = titre
        if description is not None:
            panel["description"] = description
        if exclusif is not None:
            panel["exclusive"] = int(exclusif)
        if salon is not None:
            panel["channel_id"] = salon.id

        await self.bot.db.update_rr_panel(
            panel_id,
            title=panel["title"],
            description=panel.get("description"),
            exclusive=bool(panel.get("exclusive")),
            channel_id=panel["channel_id"],
        )

        if banniere:
            await save_banner(panel_id, banniere)

        if salon is not None:
            source_channel = interaction.guild.get_channel(
                source_channel_id
            )
            if source_channel:
                try:
                    old_message = await source_channel.fetch_message(
                        panel["message_id"]
                    )
                    await old_message.delete()
                except discord.HTTPException:
                    pass
            try:
                buttons = await self.bot.db.get_rr_buttons(panel_id)
                layout = build_rr_layout(panel, buttons, lang)
                attachments = []
                banner = find_banner(panel_id)
                if banner:
                    attachments.append(
                        discord.File(
                            banner,
                            filename="banniere" + os.path.splitext(banner)[1],
                        )
                    )
                new_message = await salon.send(
                    view=layout,
                    files=attachments,
                )
                await self.bot.db.update_rr_panel_message(
                    panel_id,
                    new_message.id,
                )
            except discord.Forbidden:
                return await self._reply(
                    interaction,
                    error_embed(
                        f"Impossible d'envoyer le panel dans {salon.mention}."
                    ),
                )
        else:
            if not await self._rebuild_panel(
                interaction.guild,
                panel,
                lang,
            ):
                return await self._reply(
                    interaction,
                    error_embed("Impossible de modifier le panel."),
                )

        await self._reply(
            interaction,
            success_embed("Panel modifié."),
        )

    @rr_group.command(name="add", description="Ajoute un bouton de rôle à un panel")
    @app_commands.describe(
        panel_id="L'ID du panel (voir /rr list)",
        role="Le rôle à attribuer",
        etiquette="Le texte affiché sur le bouton",
        emoji="Un emoji pour le bouton (optionnel)",
        couleur="La couleur du bouton",
    )
    @app_commands.choices(couleur=[
        app_commands.Choice(name="Bleu", value="primary"),
        app_commands.Choice(name="Gris (défaut)", value="secondary"),
        app_commands.Choice(name="Vert", value="success"),
        app_commands.Choice(name="Rouge", value="danger"),
    ])
    @app_commands.autocomplete(panel_id=_panel_autocomplete)
    async def rr_add(
        self,
        interaction: discord.Interaction,
        panel_id: int,
        role: discord.Role,
        etiquette: app_commands.Range[str, 1, 80],
        emoji: str = None,
        couleur: str = "secondary",
    ):
        lang, panel = await self._start(interaction, panel_id)
        if not panel:
            return

        buttons = await self.bot.db.get_rr_buttons(panel_id)
        if len(buttons) >= 25:
            return await self._reply(interaction, error_embed(t(lang, "rr.max_buttons")))
        if any(button["role_id"] == role.id for button in buttons):
            return await self._reply(interaction, error_embed("Ce rôle est déjà sur ce panel."))
        if role.is_default() or role.managed:
            return await self._reply(interaction, error_embed("Ce rôle ne peut pas être attribué."))
        if role >= interaction.guild.me.top_role:
            return await self._reply(interaction, error_embed(t(lang, "rr.role_too_high")))
        if interaction.user.id != interaction.guild.owner_id and role >= interaction.user.top_role:
            return await self._reply(interaction, error_embed("Ce rôle est au-dessus ou égal au tien."))

        button_id = await self.bot.db.add_rr_button(panel_id, role.id, etiquette, emoji, couleur)
        if not await self._rebuild_panel(interaction.guild, panel, lang):
            await self.bot.db.remove_rr_button(button_id, panel_id)
            return await self._reply(interaction, error_embed(
                "Le bouton n'a pas été ajouté : vérifie l'emoji et le message du panel."
            ))
        await self._reply(interaction, success_embed(t(
            lang,
            "rr.add_success",
            btn_id=button_id,
            panel_id=panel_id,
            role=role.mention,
        )))

    @rr_group.command(name="remove", description="Retire un bouton d'un panel")
    @app_commands.describe(panel_id="L'ID du panel", bouton_id="L'ID du bouton à retirer")
    @app_commands.autocomplete(panel_id=_panel_autocomplete, bouton_id=_button_autocomplete)
    async def rr_remove(
        self,
        interaction: discord.Interaction,
        panel_id: int,
        bouton_id: int,
    ):
        lang, panel = await self._start(interaction, panel_id)
        if not panel:
            return
        await self.bot.db.remove_rr_button(bouton_id, panel_id)
        if not await self._rebuild_panel(interaction.guild, panel, lang):
            return await self._reply(interaction, error_embed(
                "Bouton retiré, mais le message n'a pas pu être mis à jour."
            ))
        await self._reply(interaction, success_embed(t(
            lang,
            "rr.remove_success",
            btn_id=bouton_id,
            panel_id=panel_id,
        )))

    @rr_group.command(name="delete", description="Supprime un panel de rôles réactifs")
    @app_commands.describe(panel_id="L'ID du panel à supprimer")
    @app_commands.autocomplete(panel_id=_panel_autocomplete)
    async def rr_delete(
        self,
        interaction: discord.Interaction,
        panel_id: int,
    ):
        lang, panel = await self._start(interaction, panel_id)
        if not panel:
            return
        channel = interaction.guild.get_channel(panel["channel_id"])
        if channel:
            try:
                message = await channel.fetch_message(panel["message_id"])
                await message.delete()
            except discord.HTTPException:
                pass
        await self.bot.db.delete_rr_panel(panel_id)
        delete_banner(panel_id)
        await self._reply(interaction, success_embed(t(
            lang,
            "rr.delete_success",
            panel_id=panel_id,
        )))

    @rr_group.command(name="list", description="Liste les panels de rôles réactifs du serveur")
    async def rr_list(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        lang = await self.bot.db.get_guild_lang(interaction.guild_id)
        panels = await self.bot.db.get_all_rr_panels(interaction.guild_id)
        if not panels:
            return await self._reply(interaction, info_embed(t(lang, "rr.list_empty")))

        embed = discord.Embed(title=t(lang, "rr.list_title"), color=Colors.INFO)
        for panel in panels[:25]:
            panel = dict(panel)
            channel = interaction.guild.get_channel(panel["channel_id"])
            buttons = await self.bot.db.get_rr_buttons(panel["id"])
            btn_info = "\n".join(
                f"`#{button['id']}` {button['emoji'] or ''} "
                f"**{button['label']}** → <@&{button['role_id']}>"
                for button in buttons
            ) or t(lang, "rr.no_buttons")
            title = f"#{panel['id']} — {panel.get('title') or 'Sans titre'}"
            if panel.get("exclusive"):
                title += f" {t(lang, 'rr.exclusive_tag')}"
            description = panel.get("description") or "Aucune description"
            value = t(
                lang,
                "rr.panel_entry",
                channel=channel.mention if channel else t(lang, "rr.channel_not_found"),
                buttons=btn_info,
            )
            name = title[:256]
            value = value[:1024]
            if len(embed) + len(name) + len(value) > 6000:
                break
            embed.add_field(name=name, value=value, inline=False)
        await self._reply(interaction, embed)


async def setup(bot):
    await bot.add_cog(ReactionRoles(bot))
