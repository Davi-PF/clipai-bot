"""Unit tests for ClipsCog (/clipe-aleatorio, /top, /recentes, /link) and Views."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from app.bot import ClipaiBot
from app.cogs.clips import ClipsCog, DesktopDownloadView, RandomClipView, setup
from app.core.config import Settings
from app.services.clip_embeds import (
    CLIPAI_BRAND_COLOR,
    MAX_EMBED_TITLE_LENGTH,
    MAX_RECENT_HISTORY,
    build_random_clip_embed,
)
from app.services.clipai_client import (
    ClipaiApiClient,
    ClipaiApiTimeoutError,
    ClipaiApiUnavailableError,
)


def _make_settings(
    *,
    bot_api_key: str = "",
    api_url: str = "https://api.clipaitv.com.br",
    web_url: str = "https://clipaitv.com.br",
    desktop_url: str = "https://github.com/Davi-PF/clipai-desktop/releases/latest",
) -> Settings:
    """Create validated Settings for offline ClipsCog tests."""
    return Settings(
        _env_file=None,
        discord_token="test-token",
        guild_id=100000000000000001,
        forum_todos_id=100000000000000002,
        forum_review_id=100000000000000003,
        forum_done_id=100000000000000004,
        clipai_api_url=api_url,
        clipai_web_url=web_url,
        clipai_desktop_download_url=desktop_url,
        clipai_bot_api_key=bot_api_key,
    )


def _make_clip(
    clip_id: str = "clip-1",
    slug: str = "clutch-1v4",
    title: str = "Clutch 1v4 na Mirage",
    *,
    game_name: str | None = "Counter-Strike 2",
    author_name: str = "DaviPF",
    views: int = 1250,
    likes: int = 84,
    thumbnail_url: str | None = "https://cdn.clipaitv.com.br/thumb.jpg",
) -> dict[str, object]:
    """Build a sample clip payload matching clipai-api schemas."""
    return {
        "id": clip_id,
        "slug": slug,
        "title": title,
        "views_count": views,
        "likes_count": likes,
        "thumbnail_url": thumbnail_url,
        "author": {"username": "davipf", "display_name": author_name},
        "game": {"name": game_name, "slug": "cs2"} if game_name else None,
    }


def _make_mock_client(*, has_bot_api_key: bool = False) -> MagicMock:
    """Build an async-mocked ClipaiApiClient."""
    client = MagicMock(spec=ClipaiApiClient)
    client.has_bot_api_key = has_bot_api_key
    client.get_random_clip = AsyncMock()
    client.get_top_weekly_clips = AsyncMock()
    client.get_user_recent_views = AsyncMock()
    client.aclose = AsyncMock()
    return client


def _make_interaction(user_id: int = 42) -> MagicMock:
    """Build a mock discord.Interaction for slash commands and UI buttons."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = SimpleNamespace(id=user_id, mention=f"<@{user_id}>")
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


async def test_random_clip_command_sends_styled_embed_view_and_records_history() -> None:
    """/clipe-aleatorio should render the #2EB886 embed, attach button, and store history."""
    clip = _make_clip()
    client = _make_mock_client()
    client.get_random_clip.return_value = clip

    bot = ClipaiBot(_make_settings())
    cog = ClipsCog(bot, client=client)
    interaction = _make_interaction(user_id=777)

    await cog.random_clip.callback(cog, interaction, jogo="cs2")

    interaction.response.defer.assert_awaited_once_with()
    client.get_random_clip.assert_awaited_once_with(game="cs2")

    send_kwargs = interaction.followup.send.call_args.kwargs
    embed: discord.Embed = send_kwargs["embed"]
    view: RandomClipView = send_kwargs["view"]

    assert embed.color is not None
    assert embed.color.value == CLIPAI_BRAND_COLOR
    assert embed.title == "Clutch 1v4 na Mirage"
    assert embed.url == "https://clipaitv.com.br/c/clutch-1v4"
    assert embed.image.url == "https://cdn.clipaitv.com.br/thumb.jpg"
    fields_text = " ".join(f"{f.name}: {f.value}" for f in embed.fields)
    assert "Counter-Strike 2" in fields_text
    assert "DaviPF" in fields_text
    assert "1.250 views" in fields_text
    assert "84 curtidas" in fields_text

    assert isinstance(view, RandomClipView)
    assert view.current_clip_id == "clip-1"
    buttons = [item for item in view.children if isinstance(item, discord.ui.Button)]
    assert len(buttons) == 1
    assert buttons[0].label == "🎲 Outro clipe"

    assert cog.get_local_recent_clips(777) == [clip]


async def test_random_clip_button_redraws_with_exclude_id_and_updates_history() -> None:
    """Clicking '🎲 Outro clipe' should pass exclude_id, update message, and record clicker."""
    first_clip = _make_clip(clip_id="clip-1", slug="primeiro", title="Primeiro clipe")
    second_clip = _make_clip(clip_id="clip-2", slug="segundo", title="Segundo clipe")
    client = _make_mock_client()
    client.get_random_clip.side_effect = [first_clip, second_clip]

    cog = ClipsCog(ClipaiBot(_make_settings()), client=client)
    starter_interaction = _make_interaction(user_id=10)
    await cog.random_clip.callback(cog, starter_interaction, jogo="valorant")

    view: RandomClipView = starter_interaction.followup.send.call_args.kwargs["view"]
    clicker_interaction = _make_interaction(user_id=20)

    await view.another_clip.callback(clicker_interaction)

    clicker_interaction.response.defer.assert_awaited_once_with()
    assert client.get_random_clip.await_args_list[1].kwargs == {
        "game": "valorant",
        "exclude_id": "clip-1",
    }
    edit_kwargs = clicker_interaction.edit_original_response.call_args.kwargs
    assert edit_kwargs["embed"].title == "Segundo clipe"
    assert edit_kwargs["embed"].url == "https://clipaitv.com.br/c/segundo"
    assert edit_kwargs["view"] is view
    assert view.current_clip_id == "clip-2"
    assert cog.get_local_recent_clips(20) == [second_clip]


async def test_random_clip_handles_empty_and_api_errors_cleanly() -> None:
    """/clipe-aleatorio and button should reply with friendly PT-BR errors without URLs."""
    client = _make_mock_client()
    client.get_random_clip.side_effect = [
        None,
        ClipaiApiTimeoutError("timeout"),
        ClipaiApiUnavailableError("down"),
    ]
    settings = _make_settings(api_url="https://internal-secret-api.local")
    cog = ClipsCog(ClipaiBot(settings), client=client)

    empty_interaction = _make_interaction()
    await cog.random_clip.callback(cog, empty_interaction, jogo="tetris")
    assert "tetris" in empty_interaction.followup.send.call_args.args[0].casefold()
    assert empty_interaction.followup.send.call_args.kwargs["ephemeral"] is True

    timeout_interaction = _make_interaction()
    await cog.random_clip.callback(cog, timeout_interaction, jogo=None)
    timeout_msg = timeout_interaction.followup.send.call_args.args[0]
    assert "demorou" in timeout_msg.casefold()
    assert "internal-secret-api" not in timeout_msg

    view = RandomClipView(cog, game="cs2", current_clip_id="clip-1")
    btn_interaction = _make_interaction()
    await view.another_clip.callback(btn_interaction)
    btn_msg = btn_interaction.followup.send.call_args.args[0]
    assert "não foi possível" in btn_msg.casefold()
    assert btn_interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_random_clip_button_handles_none_result() -> None:
    """Clicking '🎲 Outro clipe' when no other clip exists should send PT-BR ephemeral notice."""
    client = _make_mock_client()
    client.get_random_clip.return_value = None
    cog = ClipsCog(ClipaiBot(_make_settings()), client=client)
    view = RandomClipView(cog, game=None, current_clip_id="clip-1")
    btn_interaction = _make_interaction()

    await view.another_clip.callback(btn_interaction)

    btn_interaction.edit_original_response.assert_not_awaited()
    assert "não encontrei outro clipe" in btn_interaction.followup.send.call_args.args[0].casefold()
    assert btn_interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_top_command_formats_weekly_ranking_and_handles_empty_or_error() -> None:
    """/top should format 5 ranked items with medals, clickable links, and handle errors."""
    clips = [
        _make_clip(clip_id=f"c-{i}", slug=f"clip-{i}", title=f"Jogada {i}", views=100 * i, likes=i)
        for i in range(1, 6)
    ]
    client = _make_mock_client()
    client.get_top_weekly_clips.side_effect = [
        clips,
        [],
        ClipaiApiUnavailableError("error"),
    ]

    cog = ClipsCog(ClipaiBot(_make_settings()), client=client)

    ok_interaction = _make_interaction()
    await cog.top_clips.callback(cog, ok_interaction, jogo="Valorant")

    ok_interaction.response.defer.assert_awaited_once_with()
    client.get_top_weekly_clips.assert_any_await(game="Valorant", limit=5)
    embed: discord.Embed = ok_interaction.followup.send.call_args.kwargs["embed"]
    assert embed.title == "🏆 Top 5 Clipes da Semana — Valorant"
    assert embed.color is not None and embed.color.value == CLIPAI_BRAND_COLOR
    desc = embed.description or ""
    assert "🥇 1. **[Jogada 1](https://clipaitv.com.br/c/clip-1)**" in desc
    assert "🥈 2. **[Jogada 2](https://clipaitv.com.br/c/clip-2)**" in desc
    assert "🥉 3. **[Jogada 3](https://clipaitv.com.br/c/clip-3)**" in desc
    assert "4. **[Jogada 4](https://clipaitv.com.br/c/clip-4)**" in desc
    assert "5. **[Jogada 5](https://clipaitv.com.br/c/clip-5)**" in desc

    empty_interaction = _make_interaction()
    await cog.top_clips.callback(cog, empty_interaction, jogo=None)
    assert "não há clipes populares" in empty_interaction.followup.send.call_args.args[0].casefold()
    assert empty_interaction.followup.send.call_args.kwargs["ephemeral"] is True

    error_interaction = _make_interaction()
    await cog.top_clips.callback(cog, error_interaction, jogo=None)
    assert "não foi possível" in error_interaction.followup.send.call_args.args[0].casefold()
    assert error_interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_recentes_uses_linked_api_history_when_available() -> None:
    """/recentes should return ephemeral synced history when clipai-api returns items."""
    client = _make_mock_client(has_bot_api_key=True)
    client.get_user_recent_views.return_value = [
        _make_clip(clip_id="api-1", slug="synced-clip", title="Clipe Sincronizado")
    ]
    cog = ClipsCog(ClipaiBot(_make_settings(bot_api_key="bot-key")), client=client)
    interaction = _make_interaction(user_id=999)

    await cog.recent_clips.callback(cog, interaction)

    interaction.response.defer.assert_awaited_once_with(ephemeral=True)
    client.get_user_recent_views.assert_awaited_once_with("999", limit=5)
    kwargs = interaction.followup.send.call_args.kwargs
    assert kwargs["ephemeral"] is True
    embed: discord.Embed = kwargs["embed"]
    assert embed.title == "🕒 Seus Clipes Recentes"
    assert "Clipe Sincronizado" in (embed.description or "")
    assert "sincronizado com sua conta" in (embed.footer.text or "").casefold()


@pytest.mark.parametrize("api_result", [None, [], ClipaiApiUnavailableError("down")])
async def test_recentes_falls_back_to_local_history_when_unlinked_or_unavailable(
    api_result: object,
) -> None:
    """/recentes should fall back to local deque history with clipaitv.com.br link tip."""
    client = _make_mock_client(has_bot_api_key=True)
    if isinstance(api_result, Exception):
        client.get_user_recent_views.side_effect = api_result
    else:
        client.get_user_recent_views.return_value = api_result

    cog = ClipsCog(ClipaiBot(_make_settings(bot_api_key="bot-key")), client=client)
    local_clip = _make_clip(clip_id="local-1", slug="local-slug", title="Clipe Local")
    cog.record_recent_clip(555, local_clip)
    interaction = _make_interaction(user_id=555)

    await cog.recent_clips.callback(cog, interaction)

    kwargs = interaction.followup.send.call_args.kwargs
    assert kwargs["ephemeral"] is True
    embed: discord.Embed = kwargs["embed"]
    desc = embed.description or ""
    assert "Clipe Local" in desc
    assert "https://clipaitv.com.br" in desc
    assert "vincule seu discord" in desc.casefold()


async def test_recentes_handles_empty_history_and_api_failure_without_local_items() -> None:
    """/recentes should show a friendly ephemeral message when no clips exist locally or in API."""
    client_no_key = _make_mock_client(has_bot_api_key=False)
    cog_no_key = ClipsCog(ClipaiBot(_make_settings()), client=client_no_key)
    empty_interaction = _make_interaction(user_id=111)

    await cog_no_key.recent_clips.callback(cog_no_key, empty_interaction)
    empty_msg = empty_interaction.followup.send.call_args.args[0]
    assert "ainda não tem clipes recentes" in empty_msg.casefold()
    assert "https://clipaitv.com.br" in empty_msg
    assert empty_interaction.followup.send.call_args.kwargs["ephemeral"] is True

    client_err = _make_mock_client(has_bot_api_key=True)
    client_err.get_user_recent_views.side_effect = ClipaiApiUnavailableError("err")
    cog_err = ClipsCog(ClipaiBot(_make_settings(bot_api_key="key")), client=client_err)
    err_interaction = _make_interaction(user_id=222)

    await cog_err.recent_clips.callback(cog_err, err_interaction)
    err_msg = err_interaction.followup.send.call_args.args[0]
    assert "não foi possível consultar seu histórico" in err_msg.casefold()
    assert err_interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_local_recent_history_deduplicates_and_caps_at_ten_items() -> None:
    """In-memory recent history should deduplicate by ID and cap at MAX_RECENT_HISTORY."""
    cog = ClipsCog(ClipaiBot(_make_settings()), client=_make_mock_client())

    for idx in range(12):
        cog.record_recent_clip(42, _make_clip(clip_id=f"c-{idx}", slug=f"s-{idx}"))
    # Re-opening c-5 should move it to the most-recent position without duplicating
    cog.record_recent_clip(42, _make_clip(clip_id="c-5", slug="s-5"))

    assert len(cog._recent_history[42]) == MAX_RECENT_HISTORY
    top_five = cog.get_local_recent_clips(42, limit=5)
    assert [item["id"] for item in top_five] == ["c-5", "c-11", "c-10", "c-9", "c-8"]


async def test_link_command_sends_desktop_embed_and_link_buttons() -> None:
    """/link should send a #2EB886 embed and DesktopDownloadView with both link buttons."""
    settings = _make_settings(
        web_url="https://clipaitv.com.br",
        desktop_url="https://github.com/Davi-PF/clipai-desktop/releases/latest",
    )
    cog = ClipsCog(ClipaiBot(settings), client=_make_mock_client())
    interaction = _make_interaction()

    await cog.desktop_link.callback(cog, interaction)

    kwargs = interaction.response.send_message.call_args.kwargs
    embed: discord.Embed = kwargs["embed"]
    view: DesktopDownloadView = kwargs["view"]

    assert embed.color is not None and embed.color.value == CLIPAI_BRAND_COLOR
    assert embed.title == "🎬 CLIPAÍ Desktop"
    desc = embed.description or ""
    assert "Replay Buffer" in desc
    assert "https://github.com/Davi-PF/clipai-desktop/releases/latest" in desc
    assert "https://clipaitv.com.br" in desc

    assert isinstance(view, DesktopDownloadView)
    buttons = [item for item in view.children if isinstance(item, discord.ui.Button)]
    assert len(buttons) == 2
    assert buttons[0].label == "⬇️ Baixar CLIPAÍ Desktop"
    assert buttons[0].style == discord.ButtonStyle.link
    assert buttons[0].url == "https://github.com/Davi-PF/clipai-desktop/releases/latest"
    assert buttons[1].label == "🌐 Acessar clipaitv.com.br"
    assert buttons[1].style == discord.ButtonStyle.link
    assert buttons[1].url == "https://clipaitv.com.br"


async def test_clips_cog_setup_and_unload_lifecycle() -> None:
    """setup() should register ClipsCog and cog_unload() should close the API client."""
    bot = ClipaiBot(_make_settings())
    bot.add_cog = AsyncMock()

    await setup(bot)

    bot.add_cog.assert_awaited_once()
    registered = bot.add_cog.call_args.args[0]
    assert isinstance(registered, ClipsCog)

    await registered.cog_unload()
    assert registered.client._client.is_closed is True


def test_clip_embeds_handle_missing_and_long_fields() -> None:
    """Embed helpers should safely handle fallbacks, long titles, and non-int counters."""
    long_clip = {
        "title": "X" * 300,
        "slug": "",
        "author": {"username": "only_user"},
        "game": "Indie Game",
        "views_count": True,
        "likes_count": "invalid",
        "thumbnail_url": "not-a-url",
    }
    embed = build_random_clip_embed(long_clip, "https://clipaitv.com.br/")
    assert embed.title is not None and len(embed.title) == MAX_EMBED_TITLE_LENGTH
    assert embed.title.endswith("...")
    assert embed.url == "https://clipaitv.com.br"
    assert embed.image.url is None
    fields_text = " ".join(f"{f.name}: {f.value}" for f in embed.fields)
    assert "only_user" in fields_text
    assert "Indie Game" in fields_text
    assert "0 views • ❤️ 0 curtidas" in fields_text

    minimal_embed = build_random_clip_embed(
        {"title": "   ", "author": "AutorTexto", "game": None},
        "https://clipaitv.com.br",
    )
    assert minimal_embed.title == "Clipe sem título"
    min_fields = " ".join(f"{f.name}: {f.value}" for f in minimal_embed.fields)
    assert "AutorTexto" in min_fields
    assert "Sem jogo" in min_fields

    fallback_author_embed = build_random_clip_embed({}, "https://clipaitv.com.br")
    fallback_fields = " ".join(f"{f.name}: {f.value}" for f in fallback_author_embed.fields)
    assert "Criador CLIPAÍ" in fallback_fields
