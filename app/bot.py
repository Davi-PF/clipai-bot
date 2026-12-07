"""Discord bot client, extension loading, and slash command synchronization."""

import logging

import discord
from discord.ext import commands

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

DEFAULT_EXTENSIONS: tuple[str, ...] = (
    "app.cogs.tasks",
    "app.cogs.clips",
)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure structured console logging without exposing sensitive tokens."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )
    logging.getLogger("discord.http").setLevel(logging.WARNING)


class ClipaiBot(commands.Bot):
    """Official Discord bot client for the CLIPAÍ development team."""

    def __init__(self, settings: Settings) -> None:
        """Initialize the bot with required intents and validated settings."""
        self.settings = settings
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)

    async def setup_hook(self) -> None:
        """Load bot extensions and synchronize slash commands."""
        for extension in DEFAULT_EXTENSIONS:
            await self.load_extension(extension)
            logger.info("Loaded extension: %s", extension)

        await self._sync_commands()

    async def _sync_commands(self) -> None:
        """Sync application commands to the dev guild or globally as fallback."""
        if self.settings.guild_id is not None:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            logger.info("Synced %d slash command(s) to guild %s.", len(synced), guild.id)
            return

        synced = await self.tree.sync()
        logger.info("Synced %d slash command(s) globally.", len(synced))

    async def on_ready(self) -> None:
        """Log connection details once the gateway session is ready."""
        if self.user is not None:
            logger.info("Connected to Discord as %s (ID: %s).", self.user, self.user.id)


def run_bot(settings: Settings | None = None) -> None:
    """Configure logging, instantiate ClipaiBot, and connect to Discord."""
    configure_logging()
    resolved_settings = settings or get_settings()
    bot = ClipaiBot(resolved_settings)
    logger.info("Starting clipai-bot...")
    bot.run(resolved_settings.discord_token.get_secret_value(), log_handler=None)


if __name__ == "__main__":
    run_bot()
