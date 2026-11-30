"""Unit tests for TasksCog, /task command, autocomplete, and forum migration."""

import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from app.bot import ClipaiBot
from app.cogs.tasks import TasksCog, setup
from app.core.config import Settings
from app.services.forum_migration import (
    EMPTY_STARTER_FALLBACK,
    MAX_AUTOCOMPLETE_CHOICES,
    MAX_FORUM_TAGS,
    MAX_MESSAGE_LENGTH,
    WEBHOOK_NAME,
    format_task_post_content,
    map_equivalent_tags,
    split_message_content,
)

FORUM_TODOS_ID = 100000000000000002
FORUM_REVIEW_ID = 100000000000000003
FORUM_DONE_ID = 100000000000000004


def _make_settings() -> Settings:
    """Create validated Settings for offline Cog tests."""
    return Settings(
        _env_file=None,
        discord_token="test-token",
        guild_id=100000000000000001,
        forum_todos_id=FORUM_TODOS_ID,
        forum_review_id=FORUM_REVIEW_ID,
        forum_done_id=FORUM_DONE_ID,
    )


def _make_tag(tag_id: int, name: str) -> MagicMock:
    """Build a mock discord.ForumTag."""
    tag = MagicMock(spec=discord.ForumTag)
    tag.id = tag_id
    tag.name = name
    return tag


def _make_forum(
    forum_id: int,
    name: str,
    tags: list[MagicMock] | None = None,
    *,
    threads: list[MagicMock] | None = None,
    archived_threads: list[MagicMock] | None = None,
) -> MagicMock:
    """Build a mock discord.ForumChannel."""
    forum = MagicMock(spec=discord.ForumChannel)
    forum.id = forum_id
    forum.name = name
    forum.mention = f"<#{forum_id}>"
    forum.available_tags = tags or []
    forum.threads = threads or []
    forum.archived_threads = _make_async_iter(archived_threads or [])
    forum.create_thread = AsyncMock()
    forum.webhooks = AsyncMock(return_value=[])
    forum.create_webhook = AsyncMock()
    return forum


def _make_attachment(
    filename: str = "print.png",
    *,
    spoiler: bool = False,
    fail: bool = False,
) -> MagicMock:
    """Build a mock discord.Attachment convertible to discord.File."""
    attachment = MagicMock(spec=discord.Attachment)
    attachment.filename = filename
    attachment.is_spoiler.return_value = spoiler
    if fail:
        response = MagicMock()
        response.status = 413
        response.reason = "Payload Too Large"
        attachment.to_file = AsyncMock(
            side_effect=discord.HTTPException(response, "Entity too large")
        )
    else:
        attachment.to_file = AsyncMock(
            side_effect=lambda **kwargs: discord.File(
                BytesIO(b"fake-bytes"),
                filename=filename,
                spoiler=kwargs.get("spoiler", False),
            )
        )
    return attachment


def _make_author(user_id: int = 555, display_name: str = "Davi") -> MagicMock:
    """Build a mock Discord user/member."""
    author = MagicMock(spec=discord.Member)
    author.id = user_id
    author.display_name = display_name
    author.mention = f"<@{user_id}>"
    author.display_avatar = SimpleNamespace(url=f"https://cdn.example.com/avatars/{user_id}.png")
    return author


def _make_message(
    msg_id: int,
    content: str,
    author: MagicMock,
    *,
    msg_type: discord.MessageType = discord.MessageType.default,
    attachments: list[MagicMock] | None = None,
) -> MagicMock:
    """Build a mock discord.Message."""
    message = MagicMock(spec=discord.Message)
    message.id = msg_id
    message.content = content
    message.author = author
    message.type = msg_type
    message.attachments = attachments or []
    return message


def _make_thread(
    thread_id: int,
    parent_id: int,
    *,
    name: str = "Corrigir bug no player",
    applied_tags: list[MagicMock] | None = None,
    archived: bool = False,
    locked: bool = False,
) -> MagicMock:
    """Build a mock discord.Thread."""
    thread = MagicMock(spec=discord.Thread)
    thread.id = thread_id
    thread.parent_id = parent_id
    thread.name = name
    thread.applied_tags = applied_tags or []
    thread.archived = archived
    thread.locked = locked
    thread.mention = f"<#{thread_id}>"
    thread.jump_url = f"https://discord.com/channels/1/{thread_id}"
    thread.send = AsyncMock()
    thread.edit = AsyncMock()
    return thread


def _make_async_iter(items: list[MagicMock]) -> MagicMock:
    """Create a callable mock returning an async iterator over items."""

    def _iter(*_args: object, **_kwargs: object):
        async def _generator():
            for item in items:
                yield item

        return _generator()

    return MagicMock(side_effect=_iter)


def _make_history(messages: list[MagicMock]) -> MagicMock:
    """Create a thread.history mock returning an async iterator over messages."""
    return _make_async_iter(messages)


def _make_bot(channels: dict[int, object] | None = None) -> ClipaiBot:
    """Build a ClipaiBot wired with mocked channel lookups and bot user."""
    bot = ClipaiBot(_make_settings())
    channel_map = channels or {}
    bot.get_channel = MagicMock(side_effect=lambda cid: channel_map.get(cid))
    bot.fetch_channel = AsyncMock(side_effect=lambda cid: channel_map.get(cid))
    return bot


def _make_interaction(user: MagicMock | None = None) -> MagicMock:
    """Build a mock discord.Interaction with async response/followup."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = user or _make_author()
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


async def test_tag_autocomplete_filters_by_typed_text() -> None:
    """Autocomplete should filter #todos tags case-insensitively."""
    tags = [_make_tag(1, "Backend"), _make_tag(2, "Frontend"), _make_tag(3, "Bugfix")]
    todos_forum = _make_forum(FORUM_TODOS_ID, "todos", tags)
    cog = TasksCog(_make_bot({FORUM_TODOS_ID: todos_forum}))

    choices = await cog.tag_autocomplete(_make_interaction(), "END")

    assert [(c.name, c.value) for c in choices] == [
        ("Backend", "Backend"),
        ("Frontend", "Frontend"),
    ]


async def test_tag_autocomplete_caps_at_25_and_handles_missing_forum() -> None:
    """Autocomplete should cap at 25 items and return [] if #todos is missing."""
    many_tags = [_make_tag(i, f"Tag-{i}") for i in range(30)]
    todos_forum = _make_forum(FORUM_TODOS_ID, "todos", many_tags)
    cog = TasksCog(_make_bot({FORUM_TODOS_ID: todos_forum}))

    choices = await cog.tag_autocomplete(_make_interaction(), "")
    assert len(choices) == MAX_AUTOCOMPLETE_CHOICES

    missing_bot = _make_bot({})
    response = MagicMock(status=404, reason="Not Found")
    missing_bot.fetch_channel = AsyncMock(
        side_effect=discord.HTTPException(response, "Unknown Channel")
    )
    cog_missing = TasksCog(missing_bot)
    assert await cog_missing.tag_autocomplete(_make_interaction(), "bug") == []


async def test_create_task_with_tag_and_attachment() -> None:
    """/task should defer ephemerally, truncate title, attach file, and credit author."""
    backend_tag = _make_tag(10, "Backend")
    todos_forum = _make_forum(FORUM_TODOS_ID, "todos", [backend_tag])
    created_thread = _make_thread(777, FORUM_TODOS_ID)
    todos_forum.create_thread.return_value = SimpleNamespace(thread=created_thread)

    cog = TasksCog(_make_bot({FORUM_TODOS_ID: todos_forum}))
    author = _make_author(42, "Davi")
    interaction = _make_interaction(author)
    attachment = _make_attachment("erro.png", spoiler=True)
    long_title = "  " + ("A" * 120) + "  "

    await cog.create_task.callback(
        cog,
        interaction,
        titulo=long_title,
        descricao="Ajustar endpoint de login",
        tag="backend",
        anexo=attachment,
    )

    interaction.response.defer.assert_awaited_once_with(ephemeral=True)
    attachment.to_file.assert_awaited_once_with(spoiler=True)
    kwargs = todos_forum.create_thread.call_args.kwargs
    assert kwargs["name"] == "[000001] " + ("A" * 91)
    assert len(kwargs["name"]) == 100
    assert kwargs["content"] == "Ajustar endpoint de login\n\nCriado por <@42>"
    assert kwargs["applied_tags"] == [backend_tag]
    assert len(kwargs["files"]) == 1
    assert kwargs["files"][0].filename == "SPOILER_erro.png"
    assert kwargs["files"][0].spoiler is True

    followup_msg = interaction.followup.send.call_args.args[0]
    assert "**[000001]**" in followup_msg
    assert created_thread.mention in followup_msg
    assert created_thread.jump_url in followup_msg
    assert interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_create_task_without_tag_or_attachment() -> None:
    """/task should create a post when optional tag and attachment are omitted."""
    todos_forum = _make_forum(FORUM_TODOS_ID, "todos", [_make_tag(10, "Backend")])
    created_thread = _make_thread(778, FORUM_TODOS_ID)
    todos_forum.create_thread.return_value = SimpleNamespace(thread=created_thread)

    cog = TasksCog(_make_bot({FORUM_TODOS_ID: todos_forum}))
    interaction = _make_interaction(_make_author(77, "Ana"))

    await cog.create_task.callback(
        cog,
        interaction,
        titulo="Criar documentação",
        descricao="Detalhar endpoints públicos",
        tag=None,
        anexo=None,
    )

    kwargs = todos_forum.create_thread.call_args.kwargs
    assert kwargs["name"] == "[000001] Criar documentação"
    assert kwargs["applied_tags"] == []
    assert kwargs["files"] == []
    assert "Criado por <@77>" in kwargs["content"]
    followup_msg = interaction.followup.send.call_args.args[0]
    assert "**[000001]**" in followup_msg


@pytest.mark.parametrize(
    ("setup_mode", "expected_fragment"),
    [
        ("missing_forum", "não foi possível encontrar"),
        ("empty_title", "não pode ficar vazio"),
        ("invalid_tag", "Tag `inexistente` não encontrada"),
        ("bad_attachment", "Não foi possível baixar o anexo"),
    ],
)
async def test_create_task_validation_errors_reply_in_ptbr(
    setup_mode: str,
    expected_fragment: str,
) -> None:
    """/task should return clear PT-BR ephemeral errors for invalid inputs."""
    if setup_mode == "missing_forum":
        bot = _make_bot({FORUM_TODOS_ID: MagicMock(spec=discord.TextChannel)})
    else:
        todos_forum = _make_forum(FORUM_TODOS_ID, "todos", [_make_tag(1, "Backend")])
        bot = _make_bot({FORUM_TODOS_ID: todos_forum})

    cog = TasksCog(bot)
    interaction = _make_interaction()

    titulo = "   " if setup_mode == "empty_title" else "Título válido"
    tag = "inexistente" if setup_mode == "invalid_tag" else None
    anexo = _make_attachment("big.zip", fail=True) if setup_mode == "bad_attachment" else None

    await cog.create_task.callback(
        cog,
        interaction,
        titulo=titulo,
        descricao="Descrição",
        tag=tag,
        anexo=anexo,
    )

    sent_text = interaction.followup.send.call_args.args[0].casefold()
    assert expected_fragment.casefold() in sent_text
    assert interaction.followup.send.call_args.kwargs["ephemeral"] is True


async def test_on_thread_update_ignores_ineligible_updates() -> None:
    """Listener should ignore archived, locked, unchanged, non-trigger, and same-forum updates."""
    cog = TasksCog(_make_bot())
    cog._migrate_thread = AsyncMock()

    tag_bug = _make_tag(1, "Bug")
    tag_review = _make_tag(2, "Review")
    tag_done = _make_tag(3, "Done")

    # 1. Archived thread
    await cog.on_thread_update(
        _make_thread(10, FORUM_TODOS_ID, applied_tags=[tag_bug]),
        _make_thread(10, FORUM_TODOS_ID, applied_tags=[tag_bug, tag_review], archived=True),
    )
    # 2. Locked thread
    await cog.on_thread_update(
        _make_thread(11, FORUM_TODOS_ID, applied_tags=[tag_bug]),
        _make_thread(11, FORUM_TODOS_ID, applied_tags=[tag_bug, tag_review], locked=True),
    )
    # 3. No tag change
    await cog.on_thread_update(
        _make_thread(12, FORUM_TODOS_ID, applied_tags=[tag_bug]),
        _make_thread(12, FORUM_TODOS_ID, applied_tags=[tag_bug]),
    )
    # 4. Trigger tag was already present before update
    await cog.on_thread_update(
        _make_thread(13, FORUM_TODOS_ID, applied_tags=[tag_review]),
        _make_thread(13, FORUM_TODOS_ID, applied_tags=[tag_review, tag_bug]),
    )
    # 5. Already in target forum (#review + review, or #done + done)
    await cog.on_thread_update(
        _make_thread(14, FORUM_REVIEW_ID, applied_tags=[tag_bug]),
        _make_thread(14, FORUM_REVIEW_ID, applied_tags=[tag_bug, tag_review]),
    )
    await cog.on_thread_update(
        _make_thread(15, FORUM_DONE_ID, applied_tags=[tag_bug]),
        _make_thread(15, FORUM_DONE_ID, applied_tags=[tag_bug, tag_done]),
    )

    cog._migrate_thread.assert_not_awaited()


@pytest.mark.parametrize(
    ("source_forum_id", "added_tag_names", "expected_target_id"),
    [
        (FORUM_TODOS_ID, ["Review"], FORUM_REVIEW_ID),
        (FORUM_TODOS_ID, ["done"], FORUM_DONE_ID),
        (FORUM_REVIEW_ID, ["DONE"], FORUM_DONE_ID),
        (FORUM_TODOS_ID, ["review", "done"], FORUM_DONE_ID),
    ],
)
async def test_on_thread_update_triggers_expected_target_forum(
    source_forum_id: int,
    added_tag_names: list[str],
    expected_target_id: int,
) -> None:
    """Listener should route newly added review/done tags to the right target forum."""
    cog = TasksCog(_make_bot())
    cog._migrate_thread = AsyncMock()

    before = _make_thread(20, source_forum_id, applied_tags=[_make_tag(1, "Backend")])
    after_tags = [_make_tag(1, "Backend")] + [
        _make_tag(10 + idx, name) for idx, name in enumerate(added_tag_names)
    ]
    after = _make_thread(20, source_forum_id, applied_tags=after_tags)

    await cog.on_thread_update(before, after)

    cog._migrate_thread.assert_awaited_once_with(after, expected_target_id)


async def test_on_thread_update_anti_loop_prevents_concurrent_migration() -> None:
    """Anti-loop lock must prevent duplicate concurrent migrations and always release."""
    cog = TasksCog(_make_bot())
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def _slow_migration(_thread: discord.Thread, _target_id: int) -> None:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()

    cog._migrate_thread = _slow_migration  # type: ignore[method-assign]

    before = _make_thread(99, FORUM_TODOS_ID, applied_tags=[])
    after = _make_thread(99, FORUM_TODOS_ID, applied_tags=[_make_tag(2, "review")])

    first_task = asyncio.create_task(cog.on_thread_update(before, after))
    await started.wait()

    # Concurrent update while thread 99 is locked must return immediately
    await cog.on_thread_update(before, after)
    assert calls == 1

    release.set()
    await first_task
    assert 99 not in cog._moving_threads


async def test_on_thread_update_releases_lock_on_exception() -> None:
    """Anti-loop lock must still be released in finally if migration raises."""
    cog = TasksCog(_make_bot())
    cog._migrate_thread = AsyncMock(side_effect=RuntimeError("boom"))

    before = _make_thread(88, FORUM_TODOS_ID, applied_tags=[])
    after = _make_thread(88, FORUM_TODOS_ID, applied_tags=[_make_tag(2, "review")])

    with pytest.raises(RuntimeError, match="boom"):
        await cog.on_thread_update(before, after)

    assert 88 not in cog._moving_threads


async def test_full_thread_migration_reuses_webhook_and_closes_source() -> None:
    """Full migration maps tags, reuploads files, replays comments, and locks source."""
    src_backend = _make_tag(1, "Backend")
    src_ui = _make_tag(2, "UI")
    src_review = _make_tag(3, "Review")

    dst_backend = _make_tag(101, "backend")
    dst_ui = _make_tag(102, "UI")
    dst_review = _make_tag(103, "review")
    review_forum = _make_forum(
        FORUM_REVIEW_ID,
        "review",
        tags=[dst_backend, dst_ui, dst_review],
    )

    bot_user = SimpleNamespace(id=999)
    unrelated_webhook = MagicMock(spec=discord.Webhook)
    unrelated_webhook.name = "GitHub"
    unrelated_webhook.user = bot_user

    other_webhook = MagicMock(spec=discord.Webhook)
    other_webhook.name = WEBHOOK_NAME
    other_webhook.user = SimpleNamespace(id=111)

    migrator_webhook = MagicMock(spec=discord.Webhook)
    migrator_webhook.name = WEBHOOK_NAME
    migrator_webhook.user = bot_user
    migrator_webhook.send = AsyncMock()
    review_forum.webhooks.return_value = [unrelated_webhook, other_webhook, migrator_webhook]

    migrated_thread = _make_thread(500, FORUM_REVIEW_ID, name="Implementar OAuth")
    review_forum.create_thread.return_value = SimpleNamespace(thread=migrated_thread)

    bot = _make_bot({FORUM_REVIEW_ID: review_forum})
    cog = TasksCog(bot)

    source_thread = _make_thread(
        300,
        FORUM_TODOS_ID,
        name="Implementar OAuth",
        applied_tags=[src_backend, src_ui, src_review],
    )
    author_one = _make_author(10, "Davi")
    author_two = _make_author(20, "Maria")

    starter_msg = _make_message(
        300,
        "Integrar login Google\n\nCriado por <@10>",
        author_one,
        attachments=[_make_attachment("spec.pdf")],
    )
    system_msg = _make_message(
        301,
        "Fixou uma mensagem",
        author_one,
        msg_type=discord.MessageType.pins_add,
    )
    comment_msg = _make_message(
        302,
        "Subi o PR inicial!",
        author_two,
        msg_type=discord.MessageType.reply,
        attachments=[_make_attachment("evidence.png")],
    )
    source_thread.history = _make_history([starter_msg, system_msg, comment_msg])

    call_order: list[str] = []
    source_thread.send.side_effect = lambda *a, **kw: call_order.append("send")
    source_thread.edit.side_effect = lambda *a, **kw: call_order.append("edit")

    with patch.object(type(bot), "user", new=bot_user):
        await cog.on_thread_update(
            _make_thread(300, FORUM_TODOS_ID, applied_tags=[src_backend, src_ui]),
            source_thread,
        )

    # Starter post created with mapped non-trigger tags & re-uploaded file
    create_kwargs = review_forum.create_thread.call_args.kwargs
    assert create_kwargs["name"] == "Implementar OAuth"
    assert create_kwargs["applied_tags"] == [dst_backend, dst_ui]
    assert len(create_kwargs["files"]) == 1
    assert create_kwargs["files"][0].filename == "spec.pdf"
    assert "Integrar login Google" in create_kwargs["content"]

    # Reused existing bot-owned webhook (did not create a new one)
    review_forum.create_webhook.assert_not_awaited()
    migrator_webhook.send.assert_awaited_once()
    wh_kwargs = migrator_webhook.send.call_args.kwargs
    assert wh_kwargs["content"] == "Subi o PR inicial!"
    assert wh_kwargs["username"] == "Maria"
    assert wh_kwargs["avatar_url"] == "https://cdn.example.com/avatars/20.png"
    assert wh_kwargs["thread"] is migrated_thread
    assert wh_kwargs["files"][0].filename == "evidence.png"
    assert wh_kwargs["allowed_mentions"].to_dict() == discord.AllowedMentions.none().to_dict()

    # Notice sent BEFORE archive + lock
    assert call_order == ["send", "edit"]
    notice_text = source_thread.send.call_args.args[0]
    assert f"📦 Task movida para {review_forum.mention}: {migrated_thread.mention}" == notice_text
    source_thread.edit.assert_awaited_once_with(archived=True, locked=True)


async def test_migration_creates_webhook_handles_empty_starter_and_long_comment() -> None:
    """Migration creates webhook if absent, handles empty starter, chunking, and failed files."""
    done_forum = _make_forum(FORUM_DONE_ID, "done", tags=[])
    created_wh = MagicMock(spec=discord.Webhook)
    created_wh.send = AsyncMock()
    done_forum.webhooks.return_value = []
    done_forum.create_webhook.return_value = created_wh

    migrated_thread = _make_thread(600, FORUM_DONE_ID)
    done_forum.create_thread.return_value = SimpleNamespace(thread=migrated_thread)

    cog = TasksCog(_make_bot({FORUM_DONE_ID: done_forum}))
    author = _make_author(55, "João")
    source_thread = _make_thread(400, FORUM_REVIEW_ID, name="Print somente")

    starter = _make_message(
        400,
        "   ",
        author,
        attachments=[_make_attachment("huge.mp4", fail=True)],
    )
    long_comment = _make_message(
        401,
        "X" * (MAX_MESSAGE_LENGTH + 250),
        author,
        attachments=[_make_attachment("ok.png")],
    )
    source_thread.history = _make_history([starter, long_comment])

    await cog._migrate_thread(source_thread, FORUM_DONE_ID)

    done_forum.create_webhook.assert_awaited_once_with(name=WEBHOOK_NAME)
    starter_content = done_forum.create_thread.call_args.kwargs["content"]
    assert EMPTY_STARTER_FALLBACK in starter_content
    assert "Criado por <@55>" in starter_content
    assert "huge.mp4" in starter_content

    assert created_wh.send.await_count == 2
    first_chunk_kwargs = created_wh.send.call_args_list[0].kwargs
    second_chunk_kwargs = created_wh.send.call_args_list[1].kwargs
    assert len(first_chunk_kwargs["files"]) == 1
    assert second_chunk_kwargs["files"] == []


async def test_migration_handles_missing_target_forum_and_empty_history() -> None:
    """Missing target forum logs error safely; empty history still creates migrated thread."""
    cog_missing = TasksCog(_make_bot({}))
    await cog_missing._migrate_thread(_make_thread(1, FORUM_TODOS_ID), FORUM_REVIEW_ID)

    review_forum = _make_forum(FORUM_REVIEW_ID, "review")
    review_forum.create_thread.return_value = SimpleNamespace(
        thread=_make_thread(2, FORUM_REVIEW_ID)
    )
    cog = TasksCog(_make_bot({FORUM_REVIEW_ID: review_forum}))
    source = _make_thread(1, FORUM_TODOS_ID)
    source.history = _make_history([])

    await cog._migrate_thread(source, FORUM_REVIEW_ID)

    assert EMPTY_STARTER_FALLBACK in review_forum.create_thread.call_args.kwargs["content"]
    source.edit.assert_awaited_once_with(archived=True, locked=True)


def test_tag_mapping_and_content_helpers_respect_discord_limits() -> None:
    """Helpers should enforce Discord's 5-tag and 2000-character limits."""
    src_tags = (
        [_make_tag(50, "UnmappedTag")]
        + [_make_tag(i, f"Tag{i}") for i in range(1, 8)]
        + [_make_tag(99, "review")]
    )
    dst_tags = [_make_tag(100 + i, f"tag{i}") for i in range(1, 8)] + [_make_tag(199, "review")]

    mapped = map_equivalent_tags(src_tags, dst_tags)
    assert len(mapped) == MAX_FORUM_TAGS
    assert all(tag.name != "review" for tag in mapped)

    long_post = format_task_post_content("Z" * 2500, "<@1>")
    assert len(long_post) <= MAX_MESSAGE_LENGTH
    assert "Criado por <@1>" in long_post

    huge_mention_post = format_task_post_content("Body", "<@" + ("1" * 2000) + ">")
    assert len(huge_mention_post) == MAX_MESSAGE_LENGTH
    assert split_message_content("") == [""]


async def test_cog_setup_registers_tasks_cog() -> None:
    """Extension setup() should register TasksCog on the bot."""
    bot = _make_bot()
    bot.add_cog = AsyncMock()

    await setup(bot)

    bot.add_cog.assert_awaited_once()
    registered = bot.add_cog.call_args.args[0]
    assert isinstance(registered, TasksCog)


async def test_create_task_recovers_counter_from_forums_and_handles_concurrency() -> None:
    """Concurrent /task calls must recover max ID across all 3 forums and avoid duplicates."""
    todos_forum = _make_forum(
        FORUM_TODOS_ID,
        "todos",
        threads=[_make_thread(10, FORUM_TODOS_ID, name="[000003] Task ativa")],
    )
    review_forum = _make_forum(
        FORUM_REVIEW_ID,
        "review",
        archived_threads=[_make_thread(11, FORUM_REVIEW_ID, name="[000011] Task arquivada")],
    )
    done_forum = _make_forum(
        FORUM_DONE_ID,
        "done",
        archived_threads=[
            _make_thread(12, FORUM_DONE_ID, name="[000008] Concluída"),
            _make_thread(13, FORUM_DONE_ID, name="Sem prefixo"),
        ],
    )

    created_names: list[str] = []

    async def _create_thread(**kwargs: object) -> SimpleNamespace:
        await asyncio.sleep(0)
        name = str(kwargs["name"])
        created_names.append(name)
        thread_id = 800 + len(created_names)
        return SimpleNamespace(thread=_make_thread(thread_id, FORUM_TODOS_ID, name=name))

    todos_forum.create_thread.side_effect = _create_thread

    cog = TasksCog(
        _make_bot(
            {
                FORUM_TODOS_ID: todos_forum,
                FORUM_REVIEW_ID: review_forum,
                FORUM_DONE_ID: done_forum,
            }
        )
    )

    await asyncio.gather(
        cog.create_task.callback(
            cog,
            _make_interaction(_make_author(1, "Davi")),
            titulo="Primeira concorrente",
            descricao="Desc 1",
        ),
        cog.create_task.callback(
            cog,
            _make_interaction(_make_author(2, "Ana")),
            titulo="Segunda concorrente",
            descricao="Desc 2",
        ),
    )

    assert created_names == [
        "[000012] Primeira concorrente",
        "[000013] Segunda concorrente",
    ]


async def test_create_task_does_not_advance_counter_when_create_thread_fails() -> None:
    """A Discord API error during thread creation must not advance the sequential counter."""
    todos_forum = _make_forum(FORUM_TODOS_ID, "todos")
    response = MagicMock(status=500, reason="Internal Server Error")
    created_thread = _make_thread(901, FORUM_TODOS_ID, name="[000001] Retry task")
    todos_forum.create_thread.side_effect = [
        discord.HTTPException(response, "Failed to create thread"),
        SimpleNamespace(thread=created_thread),
    ]

    cog = TasksCog(_make_bot({FORUM_TODOS_ID: todos_forum}))

    failed_interaction = _make_interaction()
    await cog.create_task.callback(
        cog,
        failed_interaction,
        titulo="Falha inicial",
        descricao="Descrição",
    )

    error_msg = failed_interaction.followup.send.call_args.args[0].casefold()
    assert "não foi possível criar a tarefa" in error_msg
    assert failed_interaction.followup.send.call_args.kwargs["ephemeral"] is True
    assert cog._task_id_generator.last_id == 0

    retry_interaction = _make_interaction()
    await cog.create_task.callback(
        cog,
        retry_interaction,
        titulo="Retry task",
        descricao="Descrição",
    )

    assert todos_forum.create_thread.call_args_list[1].kwargs["name"] == "[000001] Retry task"
    assert cog._task_id_generator.last_id == 1


async def test_migration_preserves_sequential_id_prefix_without_duplicating() -> None:
    """Migrating a numbered thread must keep its [000042] prefix intact without duplication."""
    review_forum = _make_forum(FORUM_REVIEW_ID, "review")
    migrated_thread = _make_thread(555, FORUM_REVIEW_ID, name="[000042] Implementar OAuth")
    review_forum.create_thread.return_value = SimpleNamespace(thread=migrated_thread)

    cog = TasksCog(_make_bot({FORUM_REVIEW_ID: review_forum}))
    source_thread = _make_thread(
        333,
        FORUM_TODOS_ID,
        name="[000042] Implementar OAuth",
        applied_tags=[_make_tag(2, "review")],
    )
    source_thread.history = _make_history(
        [_make_message(333, "Detalhes da task\n\nCriado por <@10>", _make_author(10, "Davi"))]
    )

    await cog._migrate_thread(source_thread, FORUM_REVIEW_ID)

    assert review_forum.create_thread.call_args.kwargs["name"] == "[000042] Implementar OAuth"
    assert cog._task_id_generator.initialized is False
