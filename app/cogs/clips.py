"""Discord Cog for CLIPAÍ community clip discovery and desktop download commands."""

import logging
from collections import deque
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from app.services.clip_embeds import (
    MAX_RECENT_HISTORY,
    build_desktop_link_embed,
    build_random_clip_embed,
    build_recent_clips_embed,
    build_top_clips_embed,
)
from app.services.clipai_client import (
    ClipaiApiClient,
    ClipaiApiError,
    ClipaiApiTimeoutError,
)

if TYPE_CHECKING:
    from app.bot import ClipaiBot

logger = logging.getLogger(__name__)


def _format_api_error_message(error: ClipaiApiError) -> str:
    """Translate clipai-api exceptions into safe PT-BR user feedback."""
    if isinstance(error, ClipaiApiTimeoutError):
        return "⏳ A consulta aos clipes demorou mais que o esperado. Tente novamente em instantes."
    return "❌ Não foi possível consultar os clipes no momento. Tente novamente em instantes."


def _clip_history_key(clip: dict[str, Any]) -> str | None:
    """Extract a stable deduplication key from a clip payload."""
    for field in ("id", "slug"):
        value = clip.get(field)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


class RandomClipView(discord.ui.View):
    """Interactive view with a button to draw another random clip without repeating."""

    def __init__(
        self,
        cog: "ClipsCog",
        *,
        game: str | None = None,
        current_clip_id: str | None = None,
        timeout: float | None = 300.0,
    ) -> None:
        """Initialize the random clip view with optional game filter and current clip ID."""
        super().__init__(timeout=timeout)
        self.cog = cog
        self.game = game
        self.current_clip_id = current_clip_id

    @discord.ui.button(label="🎲 Outro clipe", style=discord.ButtonStyle.primary)
    async def another_clip(
        self,
        interaction: discord.Interaction,
        _button: discord.ui.Button["RandomClipView"],
    ) -> None:
        """Fetch a different random clip and update the existing message embed."""
        await interaction.response.defer()

        try:
            clip = await self.cog.client.get_random_clip(
                game=self.game,
                exclude_id=self.current_clip_id,
            )
        except ClipaiApiError as exc:
            await interaction.followup.send(_format_api_error_message(exc), ephemeral=True)
            return

        if clip is None:
            empty_msg = (
                f"😕 Não encontrei outro clipe disponível para **{self.game.strip()}** agora."
                if self.game and self.game.strip()
                else "😕 Não encontrei outro clipe disponível para sortear agora."
            )
            await interaction.followup.send(empty_msg, ephemeral=True)
            return

        clip_id = clip.get("id")
        self.current_clip_id = str(clip_id) if clip_id is not None else self.current_clip_id
        self.cog.record_recent_clip(interaction.user.id, clip)
        embed = build_random_clip_embed(clip, self.cog.settings.clipai_web_url)
        await interaction.edit_original_response(embed=embed, view=self)


class DesktopDownloadView(discord.ui.View):
    """Link buttons view for downloading CLIPAÍ Desktop and opening the web app."""

    def __init__(self, *, desktop_download_url: str, web_url: str) -> None:
        """Attach direct link buttons for desktop download and CLIPAÍ Web."""
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="⬇️ Baixar CLIPAÍ Desktop",
                style=discord.ButtonStyle.link,
                url=desktop_download_url,
            )
        )
        self.add_item(
            discord.ui.Button(
                label="🌐 Acessar clipaitv.com.br",
                style=discord.ButtonStyle.link,
                url=web_url,
            )
        )


class ClipsCog(commands.Cog):
    """Community Discord commands for discovering and sharing CLIPAÍ clips."""

    def __init__(
        self,
        bot: "ClipaiBot",
        client: ClipaiApiClient | None = None,
    ) -> None:
        """Initialize ClipsCog with API client and per-user in-memory history."""
        self.bot = bot
        self.settings = bot.settings
        self.client = client or ClipaiApiClient(
            self.settings.clipai_api_url,
            bot_api_key=self.settings.clipai_bot_api_key.get_secret_value(),
        )
        self._recent_history: dict[int, deque[dict[str, Any]]] = {}

    async def cog_unload(self) -> None:
        """Close the underlying HTTP client when the Cog is unloaded."""
        await self.client.aclose()

    def record_recent_clip(self, user_id: int, clip: dict[str, Any]) -> None:
        """Store a clip at the top of the user's bounded in-memory history."""
        history = self._recent_history.get(user_id)
        if history is None:
            history = deque(maxlen=MAX_RECENT_HISTORY)
            self._recent_history[user_id] = history

        new_key = _clip_history_key(clip)
        if new_key is not None:
            remaining = [item for item in history if _clip_history_key(item) != new_key]
            history.clear()
            history.extend(remaining)

        history.appendleft(clip)

    def get_local_recent_clips(self, user_id: int, limit: int = 5) -> list[dict[str, Any]]:
        """Return up to `limit` clips recently opened by the user through the bot."""
        history = self._recent_history.get(user_id)
        if not history:
            return []
        return list(history)[:limit]

    async def _fetch_recent_clips(
        self,
        user_id: int,
        limit: int = 5,
    ) -> tuple[list[dict[str, Any]], bool, bool]:
        """Fetch recent clips from clipai-api when configured, falling back to local history."""
        api_failed = False
        if self.client.has_bot_api_key:
            try:
                api_clips = await self.client.get_user_recent_views(str(user_id), limit=limit)
            except ClipaiApiError:
                logger.warning("Failed to fetch recent views for Discord user %s.", user_id)
                api_failed = True
            else:
                if api_clips:
                    return api_clips, True, False

        return self.get_local_recent_clips(user_id, limit=limit), False, api_failed

    @app_commands.command(
        name="clipe-aleatorio",
        description="Sorteia um clipe público aleatório da comunidade no CLIPAÍ.",
    )
    @app_commands.describe(jogo="Filtrar por nome ou slug do jogo (opcional)")
    async def random_clip(
        self,
        interaction: discord.Interaction,
        jogo: str | None = None,
    ) -> None:
        """Fetch and display a random public clip with an interactive redraw button."""
        await interaction.response.defer()

        try:
            clip = await self.client.get_random_clip(game=jogo)
        except ClipaiApiError as exc:
            await interaction.followup.send(_format_api_error_message(exc), ephemeral=True)
            return

        if clip is None:
            clean_game = jogo.strip() if jogo else ""
            empty_msg = (
                f"😕 Nenhum clipe público encontrado para **{clean_game}**."
                if clean_game
                else "😕 Nenhum clipe público disponível foi encontrado no momento."
            )
            await interaction.followup.send(empty_msg, ephemeral=True)
            return

        self.record_recent_clip(interaction.user.id, clip)
        clip_id = clip.get("id")
        view = RandomClipView(
            self,
            game=jogo,
            current_clip_id=str(clip_id) if clip_id is not None else None,
        )
        embed = build_random_clip_embed(clip, self.settings.clipai_web_url)
        await interaction.followup.send(embed=embed, view=view)

    @app_commands.command(
        name="top",
        description="Mostra o Top 5 clipes mais populares dos últimos 7 dias.",
    )
    @app_commands.describe(jogo="Filtrar o ranking por jogo (opcional)")
    async def top_clips(
        self,
        interaction: discord.Interaction,
        jogo: str | None = None,
    ) -> None:
        """Fetch and display the Top 5 weekly popular clips."""
        await interaction.response.defer()

        try:
            clips = await self.client.get_top_weekly_clips(game=jogo, limit=5)
        except ClipaiApiError as exc:
            await interaction.followup.send(_format_api_error_message(exc), ephemeral=True)
            return

        if not clips:
            clean_game = jogo.strip() if jogo else ""
            empty_msg = (
                f"😕 Ainda não há clipes populares esta semana para **{clean_game}**."
                if clean_game
                else "😕 Ainda não há clipes populares registrados nos últimos 7 dias."
            )
            await interaction.followup.send(empty_msg, ephemeral=True)
            return

        embed = build_top_clips_embed(clips, self.settings.clipai_web_url, game=jogo)
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="recentes",
        description="Lista seus últimos clipes assistidos ou puxados pelo bot.",
    )
    async def recent_clips(self, interaction: discord.Interaction) -> None:
        """Reply ephemerally with the user's recent clips from API or local fallback."""
        await interaction.response.defer(ephemeral=True)

        clips, from_api, api_failed = await self._fetch_recent_clips(interaction.user.id, limit=5)
        if not clips:
            clean_web = self.settings.clipai_web_url.rstrip("/")
            if api_failed:
                await interaction.followup.send(
                    "❌ Não foi possível consultar seu histórico no momento e você ainda não "
                    "puxou clipes por aqui nesta sessão.",
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                "🕒 Você ainda não tem clipes recentes por aqui.\n"
                f"Use `/clipe-aleatorio` para descobrir clipes ou vincule seu Discord em "
                f"{clean_web} para sincronizar seu histórico!",
                ephemeral=True,
            )
            return

        embed = build_recent_clips_embed(clips, self.settings.clipai_web_url, from_api=from_api)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(
        name="link",
        description="Envia o link oficial para baixar o CLIPAÍ Desktop.",
    )
    async def desktop_link(self, interaction: discord.Interaction) -> None:
        """Send the styled CLIPAÍ Desktop download embed with direct link buttons."""
        embed = build_desktop_link_embed(
            self.settings.clipai_desktop_download_url,
            self.settings.clipai_web_url,
        )
        view = DesktopDownloadView(
            desktop_download_url=self.settings.clipai_desktop_download_url,
            web_url=self.settings.clipai_web_url,
        )
        await interaction.response.send_message(embed=embed, view=view)


async def setup(bot: "ClipaiBot") -> None:
    """Register ClipsCog on the bot instance."""
    await bot.add_cog(ClipsCog(bot))
