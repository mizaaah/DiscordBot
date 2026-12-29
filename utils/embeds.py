import discord
from utils.colors import Colors


def error_embed(description: str, title: str = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=Colors.ERROR)


def success_embed(description: str, title: str = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=Colors.SUCCESS)


def warning_embed(description: str, title: str = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=Colors.WARNING)


def info_embed(description: str, title: str = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=Colors.INFO)


def embed_to_layout(embed: discord.Embed) -> discord.ui.LayoutView:
    """Convertit un ancien embed en vue Discord Components V2."""
    view = discord.ui.LayoutView()
    color = embed.color.value if embed.color else Colors.PRIMARY.value
    container = discord.ui.Container(accent_color=color)

    header = []
    if embed.title:
        header.append(f"# {embed.title}")
    if embed.description:
        header.append(embed.description)
    if header:
        container.add_item(discord.ui.TextDisplay("\n".join(header)))

    for field in embed.fields:
        name = f"### {field.name}" if field.name else ""
        value = field.value or "-"
        container.add_item(discord.ui.TextDisplay(f"{name}\n{value}".strip()))

    if embed.footer and embed.footer.text:
        container.add_item(discord.ui.Separator())
        container.add_item(discord.ui.TextDisplay(f"-# {embed.footer.text}"))

    if embed.image and embed.image.url:
        container.add_item(discord.ui.Separator())
        container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media=embed.image.url)))

    view.add_item(container)
    return view
