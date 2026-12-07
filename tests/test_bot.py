"""Unit tests for ClipaiBot initialization, Cog loading, and command syncing."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.bot import DEFAULT_EXTENSIONS, ClipaiBot, configure_logging, run_bot
from app.core.config import Settings


def _make_settings(*, guild_id: int | None = 100000000000000001) -> Settings:
    """Create a validated Settings instance for offline tests."""
    return Settings(
        _env_file=None,
        discord_token="super-secret-test-token",
        guild_id=guild_id,
        forum_todos_id=100000000000000002,
        forum_review_id=100000000000000003,
        forum_done_id=100000000000000004,
    )


def test_clipai_bot_enables_message_content_intent() -> None:
    """ClipaiBot must enable the privileged Message Content Intent."""
    settings = _make_settings()

    bot = ClipaiBot(settings)

    assert bot.settings is settings
    assert bot.intents.message_content is True


async def test_setup_hook_loads_extensions_and_syncs_to_guild() -> None:
    """setup_hook should load default Cogs and sync commands to configured guild."""
    settings = _make_settings(guild_id=123456789)
    bot = ClipaiBot(settings)
    bot.load_extension = AsyncMock()
    bot.tree.copy_global_to = MagicMock()
    bot.tree.sync = AsyncMock(return_value=[MagicMock()])

    await bot.setup_hook()

    for extension in DEFAULT_EXTENSIONS:
        bot.load_extension.assert_any_await(extension)
    assert "app.cogs.tasks" in DEFAULT_EXTENSIONS
    assert "app.cogs.clips" in DEFAULT_EXTENSIONS
    bot.tree.copy_global_to.assert_called_once()
    sync_kwargs = bot.tree.sync.call_args.kwargs
    assert sync_kwargs["guild"].id == 123456789


async def test_setup_hook_falls_back_to_global_sync_without_guild_id() -> None:
    """setup_hook should sync commands globally when guild_id is None."""
    settings = _make_settings(guild_id=None)
    bot = ClipaiBot(settings)
    bot.load_extension = AsyncMock()
    bot.tree.copy_global_to = MagicMock()
    bot.tree.sync = AsyncMock(return_value=[MagicMock()])

    await bot.setup_hook()

    bot.tree.copy_global_to.assert_not_called()
    bot.tree.sync.assert_awaited_once_with()


async def test_on_ready_logs_connected_user_safely(caplog: pytest.LogCaptureFixture) -> None:
    """on_ready should log bot identity without exposing any token."""
    settings = _make_settings()
    bot = ClipaiBot(settings)
    fake_user = SimpleNamespace(id=999888777, __str__=lambda self: "ClipaiBot#0001")

    with caplog.at_level(logging.INFO), patch.object(type(bot), "user", new=fake_user):
        await bot.on_ready()

    assert "999888777" in caplog.text
    assert "super-secret-test-token" not in caplog.text


async def test_on_ready_handles_missing_user(caplog: pytest.LogCaptureFixture) -> None:
    """on_ready should do nothing when bot.user is None."""
    bot = ClipaiBot(_make_settings())

    with caplog.at_level(logging.INFO), patch.object(type(bot), "user", new=None):
        await bot.on_ready()

    assert "Connected to Discord" not in caplog.text


def test_configure_logging_sets_discord_http_level() -> None:
    """configure_logging should suppress verbose discord.http INFO logs."""
    configure_logging(logging.INFO)

    assert logging.getLogger("discord.http").level == logging.WARNING


def test_run_bot_passes_secret_token_to_discord_run() -> None:
    """run_bot should start ClipaiBot using the SecretStr token value."""
    settings = _make_settings()

    with patch.object(ClipaiBot, "run") as mock_run:
        run_bot(settings=settings)

    mock_run.assert_called_once_with("super-secret-test-token", log_handler=None)
