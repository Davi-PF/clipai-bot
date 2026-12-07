"""Discord embed builders and formatting helpers for CLIPAÍ community clips."""

from typing import Any

import discord

CLIPAI_BRAND_COLOR = 0x2EB886
MAX_EMBED_TITLE_LENGTH = 256
MAX_RECENT_HISTORY = 10
RANK_LABELS: tuple[str, ...] = ("🥇 1.", "🥈 2.", "🥉 3.")


def build_clip_url(web_url: str, slug: str) -> str:
    """Build the public clip URL on CLIPAÍ Web."""
    clean_base = web_url.strip().rstrip("/")
    clean_slug = slug.strip().lstrip("/")
    return f"{clean_base}/c/{clean_slug}"


def extract_clip_title(clip: dict[str, Any]) -> str:
    """Extract and cap a clip title for Discord embed limits."""
    raw_title = clip.get("title")
    title = raw_title.strip() if isinstance(raw_title, str) else ""
    if not title:
        return "Clipe sem título"
    if len(title) <= MAX_EMBED_TITLE_LENGTH:
        return title
    return title[: MAX_EMBED_TITLE_LENGTH - 3].rstrip() + "..."


def extract_clip_author(clip: dict[str, Any]) -> str:
    """Extract author display name or username from a clip payload."""
    author = clip.get("author")
    if isinstance(author, dict):
        display_name = author.get("display_name")
        if isinstance(display_name, str) and display_name.strip():
            return display_name.strip()
        username = author.get("username")
        if isinstance(username, str) and username.strip():
            return username.strip()
    elif isinstance(author, str) and author.strip():
        return author.strip()
    return "Criador CLIPAÍ"


def extract_clip_game(clip: dict[str, Any]) -> str:
    """Extract game name from a clip payload."""
    game = clip.get("game")
    if isinstance(game, dict):
        name = game.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    elif isinstance(game, str) and game.strip():
        return game.strip()
    return "Sem jogo"


def format_ptbr_number(value: object) -> str:
    """Format non-negative integers with PT-BR dot thousands separators."""
    if isinstance(value, bool):
        return "0"
    if isinstance(value, int):
        return f"{max(value, 0):,}".replace(",", ".")
    return "0"


def format_rank_label(position: int) -> str:
    """Return medal-prefixed ranking labels for top 3 and numeric labels after."""
    if 1 <= position <= len(RANK_LABELS):
        return RANK_LABELS[position - 1]
    return f"{position}."


def _resolve_clip_url(clip: dict[str, Any], web_url: str) -> str:
    """Resolve clickable clip URL from slug or fallback to clipaitv.com.br."""
    raw_slug = clip.get("slug")
    slug = raw_slug.strip() if isinstance(raw_slug, str) else ""
    if slug:
        return build_clip_url(web_url, slug)
    return web_url.strip().rstrip("/")


def _format_clip_list_line(
    label: str,
    clip: dict[str, Any],
    web_url: str,
) -> str:
    """Format a single numbered clip line for ranking and history embeds."""
    title = extract_clip_title(clip)
    clip_url = _resolve_clip_url(clip, web_url)
    game_name = extract_clip_game(clip)
    author_name = extract_clip_author(clip)
    views = format_ptbr_number(clip.get("views_count"))
    likes = format_ptbr_number(clip.get("likes_count"))
    return (
        f"{label} **[{title}]({clip_url})**\n"
        f"🎮 {game_name} • 👤 {author_name} • 👁️ {views} • ❤️ {likes}"
    )


def build_random_clip_embed(clip: dict[str, Any], web_url: str) -> discord.Embed:
    """Build the styled embed for /clipe-aleatorio and 'Outro clipe' updates."""
    clip_url = _resolve_clip_url(clip, web_url)
    title = extract_clip_title(clip)
    game_name = extract_clip_game(clip)
    author_name = extract_clip_author(clip)
    views = format_ptbr_number(clip.get("views_count"))
    likes = format_ptbr_number(clip.get("likes_count"))

    embed = discord.Embed(
        title=title,
        url=clip_url,
        description=f"[▶️ Assistir no CLIPAÍ]({clip_url})",
        color=CLIPAI_BRAND_COLOR,
    )
    embed.add_field(name="🎮 Jogo", value=game_name, inline=True)
    embed.add_field(name="👤 Autor", value=author_name, inline=True)
    embed.add_field(
        name="📊 Estatísticas",
        value=f"👁️ {views} views • ❤️ {likes} curtidas",
        inline=True,
    )

    thumbnail_url = clip.get("thumbnail_url")
    if isinstance(thumbnail_url, str) and thumbnail_url.strip().startswith(("http://", "https://")):
        embed.set_image(url=thumbnail_url.strip())

    embed.set_footer(text="CLIPAÍ • Use o botão abaixo para sortear outro clipe")
    return embed


def build_top_clips_embed(
    clips: list[dict[str, Any]],
    web_url: str,
    game: str | None = None,
) -> discord.Embed:
    """Build the numbered weekly Top 5 clips embed."""
    clean_game = game.strip() if isinstance(game, str) else ""
    title = (
        f"🏆 Top 5 Clipes da Semana — {clean_game}" if clean_game else "🏆 Top 5 Clipes da Semana"
    )
    lines = [
        _format_clip_list_line(format_rank_label(index), clip, web_url)
        for index, clip in enumerate(clips, start=1)
    ]
    embed = discord.Embed(
        title=title,
        description="\n\n".join(lines),
        color=CLIPAI_BRAND_COLOR,
    )
    embed.set_footer(text="CLIPAÍ • Ranking dos últimos 7 dias")
    return embed


def build_recent_clips_embed(
    clips: list[dict[str, Any]],
    web_url: str,
    *,
    from_api: bool,
) -> discord.Embed:
    """Build the ephemeral /recentes embed from synced API or local bot history."""
    lines = [
        _format_clip_list_line(f"{index}.", clip, web_url)
        for index, clip in enumerate(clips, start=1)
    ]
    description = "\n\n".join(lines)
    if not from_api:
        clean_web = web_url.strip().rstrip("/")
        description = (
            f"{description}\n\n"
            f"💡 *Exibindo os clipes puxados por aqui. Vincule seu Discord em "
            f"[{clean_web}]({clean_web}) para sincronizar tudo.*"
        )

    embed = discord.Embed(
        title="🕒 Seus Clipes Recentes",
        description=description,
        color=CLIPAI_BRAND_COLOR,
    )
    footer_text = (
        "CLIPAÍ • Histórico sincronizado com sua conta"
        if from_api
        else "CLIPAÍ • Histórico recente do bot (vincule em clipaitv.com.br)"
    )
    embed.set_footer(text=footer_text)
    return embed


def build_desktop_link_embed(desktop_download_url: str, web_url: str) -> discord.Embed:
    """Build the CLIPAÍ Desktop download showcase embed for /link."""
    clean_web = web_url.strip().rstrip("/")
    description = (
        "Grave suas melhores jogadas sem pesar no PC com o **CLIPAÍ Desktop** "
        "para Windows:\n\n"
        "• ⚡ **Replay Buffer leve** em segundo plano para salvar os últimos segundos\n"
        "• 🚀 **Upload instantâneo** direto para sua conta no CLIPAÍ\n"
        "• 🔗 **Link pronto para compartilhar** aqui no Discord em segundos\n\n"
        f"📥 **[⬇️ Baixar CLIPAÍ Desktop]({desktop_download_url})**\n"
        f"🌐 **Plataforma Web:** {clean_web}"
    )
    embed = discord.Embed(
        title="🎬 CLIPAÍ Desktop",
        description=description,
        color=CLIPAI_BRAND_COLOR,
    )
    embed.set_footer(text="CLIPAÍ • Grave, salve e compartilhe suas melhores jogadas")
    return embed
