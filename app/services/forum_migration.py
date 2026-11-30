"""Pure helpers and Discord payload builders for task creation and forum migration."""

import logging
from collections.abc import Sequence

import discord
from discord import app_commands

from app.core.config import Settings

logger = logging.getLogger(__name__)

MAX_THREAD_NAME_LENGTH = 100
MAX_FORUM_TAGS = 5
MAX_AUTOCOMPLETE_CHOICES = 25
MAX_MESSAGE_LENGTH = 2000
WEBHOOK_NAME = "CLIPAÍ Migrator"

TRIGGER_TAG_REVIEW = "review"
TRIGGER_TAG_DONE = "done"
TRIGGER_TAGS = frozenset({TRIGGER_TAG_REVIEW, TRIGGER_TAG_DONE})

EMPTY_STARTER_FALLBACK = "_(Sem descrição inicial)_"

_REPLAYABLE_MESSAGE_TYPES = frozenset(
    {
        discord.MessageType.default,
        discord.MessageType.reply,
    }
)


def normalize_tag_name(name: str) -> str:
    """Return a stripped, case-folded tag name for case-insensitive comparisons."""
    return name.strip().casefold()


def truncate_title(title: str, limit: int = MAX_THREAD_NAME_LENGTH) -> str:
    """Trim whitespace and enforce Discord's thread title character limit."""
    return title.strip()[:limit]


def find_matching_tag(
    tags: Sequence[discord.ForumTag],
    tag_name: str,
) -> discord.ForumTag | None:
    """Find the first forum tag matching tag_name case-insensitively."""
    normalized = normalize_tag_name(tag_name)
    for tag in tags:
        if normalize_tag_name(tag.name) == normalized:
            return tag
    return None


def filter_tag_choices(
    tags: Sequence[discord.ForumTag],
    current: str,
) -> list[app_commands.Choice[str]]:
    """Build autocomplete choices filtered by typed substring up to Discord's cap."""
    query = normalize_tag_name(current)
    choices = [
        app_commands.Choice(name=tag.name, value=tag.name)
        for tag in tags
        if not query or query in normalize_tag_name(tag.name)
    ]
    return choices[:MAX_AUTOCOMPLETE_CHOICES]


def resolve_target_forum_id(
    before_tags: Sequence[discord.ForumTag],
    after_tags: Sequence[discord.ForumTag],
    current_parent_id: int | None,
    settings: Settings,
) -> int | None:
    """Determine destination forum ID from newly added Kanban trigger tags."""
    eligible_sources = {settings.forum_todos_id, settings.forum_review_id}
    if current_parent_id not in eligible_sources:
        return None

    before_names = {normalize_tag_name(tag.name) for tag in before_tags}
    after_names = {normalize_tag_name(tag.name) for tag in after_tags}
    added_names = after_names - before_names

    target_id: int | None = None
    if TRIGGER_TAG_DONE in added_names:
        target_id = settings.forum_done_id
    elif TRIGGER_TAG_REVIEW in added_names:
        target_id = settings.forum_review_id

    if target_id is None or target_id == current_parent_id:
        return None
    return target_id


def map_equivalent_tags(
    source_tags: Sequence[discord.ForumTag],
    target_available_tags: Sequence[discord.ForumTag],
    *,
    exclude_triggers: bool = True,
) -> list[discord.ForumTag]:
    """Map source thread tags to equivalent target forum tags by lowercase name."""
    target_by_name = {normalize_tag_name(tag.name): tag for tag in target_available_tags}
    mapped: list[discord.ForumTag] = []
    seen_ids: set[int] = set()

    for source_tag in source_tags:
        name = normalize_tag_name(source_tag.name)
        if exclude_triggers and name in TRIGGER_TAGS:
            continue
        target_tag = target_by_name.get(name)
        if target_tag is None or target_tag.id in seen_ids:
            continue
        seen_ids.add(target_tag.id)
        mapped.append(target_tag)
        if len(mapped) >= MAX_FORUM_TAGS:
            break

    return mapped


async def attachments_to_files(
    attachments: Sequence[discord.Attachment],
) -> tuple[list[discord.File], list[str]]:
    """Download Discord attachments into memory as fresh discord.File objects."""
    files: list[discord.File] = []
    failed_filenames: list[str] = []

    for attachment in attachments:
        try:
            file_obj = await attachment.to_file(spoiler=attachment.is_spoiler())
            files.append(file_obj)
        except (discord.HTTPException, OSError):
            logger.warning("Failed to download attachment %s", attachment.filename, exc_info=True)
            failed_filenames.append(attachment.filename)

    return files, failed_filenames


def split_message_content(content: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split message content into chunks respecting Discord's character limit."""
    if not content:
        return [""]
    if len(content) <= limit:
        return [content]
    return [content[i : i + limit] for i in range(0, len(content), limit)]


def is_replayable_message(message: discord.Message) -> bool:
    """Return True if a thread message should be replayed to the migrated thread."""
    if message.type not in _REPLAYABLE_MESSAGE_TYPES:
        return False
    return bool(message.content.strip() or message.attachments)


def _join_with_limit(body: str, suffix: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    """Combine body and suffix without exceeding Discord's message length limit."""
    if len(body) + len(suffix) <= limit:
        return f"{body}{suffix}"
    available = limit - len(suffix)
    if available <= 3:
        return f"{body}{suffix}"[:limit]
    return f"{body[: available - 3]}...{suffix}"


def format_task_post_content(description: str, author_mention: str) -> str:
    """Format the initial /task post body with PT-BR author attribution."""
    body = description.strip()
    footer = f"\n\nCriado por {author_mention}"
    return _join_with_limit(body, footer)


def format_failed_attachments_note(failed_filenames: Sequence[str]) -> str:
    """Build a PT-BR warning note listing attachments that could not be re-uploaded."""
    if not failed_filenames:
        return ""
    joined = ", ".join(failed_filenames)
    return f"\n\n⚠️ Não foi possível reenviar os anexos: {joined}"


def format_migrated_starter_content(
    starter: discord.Message | None,
    failed_attachments: Sequence[str],
) -> str:
    """Format the starter message content for a migrated forum post in PT-BR."""
    raw_content = starter.content.strip() if starter is not None else ""
    body = raw_content or EMPTY_STARTER_FALLBACK

    suffix_parts: list[str] = []
    if starter is not None and "Criado por " not in body:
        suffix_parts.append(f"\n\nCriado por {starter.author.mention}")

    failed_note = format_failed_attachments_note(failed_attachments)
    if failed_note:
        suffix_parts.append(failed_note)

    return _join_with_limit(body, "".join(suffix_parts))


async def get_or_create_migrator_webhook(
    forum: discord.ForumChannel,
    bot_user: discord.abc.User | None,
) -> discord.Webhook:
    """Reuse an existing CLIPAÍ Migrator webhook or create one in the target forum."""
    webhooks = await forum.webhooks()
    for webhook in webhooks:
        if webhook.name != WEBHOOK_NAME:
            continue
        if bot_user is not None and webhook.user is not None and webhook.user.id != bot_user.id:
            continue
        return webhook

    return await forum.create_webhook(name=WEBHOOK_NAME)
