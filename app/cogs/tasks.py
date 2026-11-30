"""Discord Cog for /task creation and automatic Kanban forum migration."""

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.core.task_id import TaskIdGenerator, format_task_code, format_task_title
from app.services.forum_migration import (
    attachments_to_files,
    filter_tag_choices,
    find_matching_tag,
    format_failed_attachments_note,
    format_migrated_starter_content,
    format_task_post_content,
    get_or_create_migrator_webhook,
    is_replayable_message,
    map_equivalent_tags,
    resolve_target_forum_id,
    split_message_content,
    truncate_title,
)

if TYPE_CHECKING:
    from app.bot import ClipaiBot

logger = logging.getLogger(__name__)


class TasksCog(commands.Cog):
    """Manage /task creation in #todos and automatic forum migrations."""

    def __init__(self, bot: "ClipaiBot") -> None:
        """Initialize the Cog with bot settings and an in-memory migration lock."""
        self.bot = bot
        self.settings = bot.settings
        self._moving_threads: set[int] = set()
        self._task_id_generator = TaskIdGenerator(
            (
                self.settings.forum_todos_id,
                self.settings.forum_review_id,
                self.settings.forum_done_id,
            )
        )

    async def _resolve_forum_channel(self, channel_id: int) -> discord.ForumChannel | None:
        """Fetch a forum channel from cache or Discord API, returning None if invalid."""
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except discord.HTTPException:
                logger.warning("Could not fetch forum channel %s.", channel_id, exc_info=True)
                return None

        if isinstance(channel, discord.ForumChannel):
            return channel

        logger.warning("Configured channel %s is not a ForumChannel.", channel_id)
        return None

    async def _resolve_task_tag(
        self,
        forum: discord.ForumChannel,
        tag_name: str | None,
    ) -> tuple[list[discord.ForumTag], bool]:
        """Resolve an optional tag name against #todos available tags."""
        if not tag_name or not tag_name.strip():
            return [], True
        matched = find_matching_tag(forum.available_tags, tag_name)
        if matched is None:
            return [], False
        return [matched], True

    async def _convert_optional_attachment(
        self,
        attachment: discord.Attachment | None,
    ) -> tuple[list[discord.File], bool]:
        """Convert an optional slash-command attachment into a discord.File list."""
        if attachment is None:
            return [], True
        try:
            file_obj = await attachment.to_file(spoiler=attachment.is_spoiler())
        except (discord.HTTPException, OSError):
            logger.warning("Failed to process /task attachment %s.", attachment.filename)
            return [], False
        return [file_obj], True

    async def _create_numbered_task_thread(
        self,
        todos_forum: discord.ForumChannel,
        clean_title: str,
        content: str,
        applied_tags: list[discord.ForumTag],
        files: list[discord.File],
    ) -> tuple[str, discord.Thread]:
        """Reserve the next sequential ID and create the numbered thread in #todos."""
        async with self._task_id_generator.reserve_id(self._resolve_forum_channel) as task_id:
            task_code = format_task_code(task_id)
            thread_name = format_task_title(task_id, clean_title)
            created = await todos_forum.create_thread(
                name=thread_name,
                content=content,
                applied_tags=applied_tags,
                files=files,
            )
            return task_code, created.thread

    @app_commands.command(name="task", description="Cria uma nova tarefa no fórum #todos.")
    @app_commands.describe(
        titulo="Título da tarefa (máx. 91 caracteres)",
        descricao="Descrição detalhada da tarefa",
        tag="Tag da tarefa no fórum #todos (opcional)",
        anexo="Anexo ou print opcional da tarefa",
    )
    async def create_task(
        self,
        interaction: discord.Interaction,
        titulo: str,
        descricao: str,
        tag: str | None = None,
        anexo: discord.Attachment | None = None,
    ) -> None:
        """Create a new task post in the configured #todos forum channel."""
        await interaction.response.defer(ephemeral=True)

        todos_forum = await self._resolve_forum_channel(self.settings.forum_todos_id)
        if todos_forum is None:
            await interaction.followup.send(
                "❌ Não foi possível encontrar o fórum `#todos` configurado.",
                ephemeral=True,
            )
            return

        clean_title = titulo.strip()
        if not clean_title:
            await interaction.followup.send(
                "❌ O título da tarefa não pode ficar vazio.",
                ephemeral=True,
            )
            return

        applied_tags, tag_valid = await self._resolve_task_tag(todos_forum, tag)
        if not tag_valid:
            await interaction.followup.send(
                f"❌ Tag `{tag}` não encontrada no fórum `#todos`.",
                ephemeral=True,
            )
            return

        files, file_ok = await self._convert_optional_attachment(anexo)
        if not file_ok:
            await interaction.followup.send(
                "❌ Não foi possível baixar o anexo enviado. Tente novamente.",
                ephemeral=True,
            )
            return

        content = format_task_post_content(descricao, interaction.user.mention)
        try:
            task_code, created_thread = await self._create_numbered_task_thread(
                todos_forum,
                clean_title,
                content,
                applied_tags,
                files,
            )
        except discord.HTTPException:
            logger.exception("Failed to create task thread in #todos.")
            await interaction.followup.send(
                "❌ Não foi possível criar a tarefa no fórum `#todos`. Tente novamente.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"✅ Task **{task_code}** criada em {todos_forum.mention}: {created_thread.mention} "
            f"({created_thread.jump_url})",
            ephemeral=True,
        )

    @create_task.autocomplete("tag")
    async def tag_autocomplete(
        self,
        _interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Suggest matching tags configured on the #todos forum channel."""
        todos_forum = await self._resolve_forum_channel(self.settings.forum_todos_id)
        if todos_forum is None:
            return []
        return filter_tag_choices(todos_forum.available_tags, current)

    @commands.Cog.listener()
    async def on_thread_update(
        self,
        before: discord.Thread,
        after: discord.Thread,
    ) -> None:
        """Migrate a task thread when a review or done tag is newly added."""
        if after.archived or after.locked:
            return
        if before.applied_tags == after.applied_tags:
            return
        if after.id in self._moving_threads:
            return

        target_forum_id = resolve_target_forum_id(
            before.applied_tags,
            after.applied_tags,
            after.parent_id,
            self.settings,
        )
        if target_forum_id is None:
            return

        self._moving_threads.add(after.id)
        try:
            await self._migrate_thread(after, target_forum_id)
        finally:
            self._moving_threads.discard(after.id)

    async def _migrate_thread(
        self,
        source_thread: discord.Thread,
        target_forum_id: int,
    ) -> None:
        """Clone starter post, attachments, tags, and comments to the destination forum."""
        target_forum = await self._resolve_forum_channel(target_forum_id)
        if target_forum is None:
            logger.error(
                "Target forum %s unavailable for thread %s.", target_forum_id, source_thread.id
            )
            return

        mapped_tags = map_equivalent_tags(source_thread.applied_tags, target_forum.available_tags)
        messages = [msg async for msg in source_thread.history(limit=None, oldest_first=True)]
        starter, comments = self._split_starter_and_comments(source_thread, messages)

        new_thread = await self._create_migrated_thread(
            source_thread,
            target_forum,
            starter,
            mapped_tags,
        )
        await self._replay_comments_via_webhook(target_forum, new_thread, comments)
        await self._close_source_thread(source_thread, target_forum, new_thread)

    def _split_starter_and_comments(
        self,
        source_thread: discord.Thread,
        messages: list[discord.Message],
    ) -> tuple[discord.Message | None, list[discord.Message]]:
        """Separate the starter post from replayable follow-up comments."""
        if not messages:
            return None, []

        starter = next((msg for msg in messages if msg.id == source_thread.id), messages[0])
        comments = [msg for msg in messages if msg is not starter and is_replayable_message(msg)]
        return starter, comments

    async def _create_migrated_thread(
        self,
        source_thread: discord.Thread,
        target_forum: discord.ForumChannel,
        starter: discord.Message | None,
        mapped_tags: list[discord.ForumTag],
    ) -> discord.Thread:
        """Create the migrated post in the destination forum with starter files and tags."""
        starter_attachments = starter.attachments if starter is not None else []
        files, failed = await attachments_to_files(starter_attachments)
        content = format_migrated_starter_content(starter, failed)

        created = await target_forum.create_thread(
            name=truncate_title(source_thread.name),
            content=content,
            files=files,
            applied_tags=mapped_tags,
        )
        return created.thread

    async def _replay_comments_via_webhook(
        self,
        target_forum: discord.ForumChannel,
        new_thread: discord.Thread,
        comments: list[discord.Message],
    ) -> None:
        """Replay chronological comments into the migrated thread via Webhook."""
        if not comments:
            return

        webhook = await get_or_create_migrator_webhook(target_forum, self.bot.user)
        for comment in comments:
            await self._send_comment_via_webhook(webhook, new_thread, comment)

    async def _send_comment_via_webhook(
        self,
        webhook: discord.Webhook,
        new_thread: discord.Thread,
        comment: discord.Message,
    ) -> None:
        """Send a single replayed comment preserving author name, avatar, and attachments."""
        files, failed = await attachments_to_files(comment.attachments)
        note = format_failed_attachments_note(failed)
        full_content = f"{comment.content}{note}".strip()
        chunks = split_message_content(full_content) if full_content else [""]

        for index, chunk in enumerate(chunks):
            chunk_files = files if index == 0 else []
            await webhook.send(
                content=chunk,
                username=comment.author.display_name,
                avatar_url=comment.author.display_avatar.url,
                files=chunk_files,
                thread=new_thread,
                allowed_mentions=discord.AllowedMentions.none(),
                wait=True,
            )

    async def _close_source_thread(
        self,
        source_thread: discord.Thread,
        target_forum: discord.ForumChannel,
        new_thread: discord.Thread,
    ) -> None:
        """Post a PT-BR redirect notice on the source thread, then archive and lock it."""
        await source_thread.send(
            f"📦 Task movida para {target_forum.mention}: {new_thread.mention}"
        )
        await source_thread.edit(archived=True, locked=True)


async def setup(bot: "ClipaiBot") -> None:
    """Register TasksCog on the bot instance."""
    await bot.add_cog(TasksCog(bot))
