"""Stateless sequential task ID generation backed by Discord forum thread scanning."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager

import discord

logger = logging.getLogger(__name__)

TASK_ID_PATTERN = re.compile(r"^\[(\d+)\]")
TASK_ID_WIDTH = 6
MAX_THREAD_NAME_LENGTH = 100

ForumResolver = Callable[[int], Awaitable[discord.ForumChannel | None]]


def extract_task_id(thread_name: str) -> int | None:
    """Extract a leading numeric task ID from a thread title, or return None."""
    match = TASK_ID_PATTERN.match(thread_name)
    if match is None:
        return None
    return int(match.group(1))


def extract_max_task_id(thread_names: Iterable[str]) -> int:
    """Return the highest numeric task ID found across thread titles, or 0 if none."""
    highest = 0
    for name in thread_names:
        task_id = extract_task_id(name)
        if task_id is not None and task_id > highest:
            highest = task_id
    return highest


def format_task_code(task_id: int) -> str:
    """Format a task ID as a zero-padded 6-digit bracketed code."""
    return f"[{task_id:0{TASK_ID_WIDTH}d}]"


def format_task_title(
    task_id: int,
    raw_title: str,
    *,
    max_length: int = MAX_THREAD_NAME_LENGTH,
) -> str:
    """Build a Discord-safe thread title prefixed with the sequential task code."""
    prefix = f"{format_task_code(task_id)} "
    max_title_length = max_length - len(prefix)
    if max_title_length <= 0:
        return prefix[:max_length]
    truncated = raw_title.strip()[:max_title_length].rstrip()
    return f"{prefix}{truncated}"


class TaskIdGenerator:
    """Generate unique sequential task IDs without an external database."""

    def __init__(self, forum_ids: Sequence[int]) -> None:
        """Configure the forum IDs scanned during lazy initialization."""
        self._forum_ids: tuple[int, ...] = tuple(forum_ids)
        self._lock = asyncio.Lock()
        self._last_id: int = 0
        self._initialized: bool = False

    @property
    def last_id(self) -> int:
        """Return the last committed task ID (0 if none assigned yet)."""
        return self._last_id

    @property
    def initialized(self) -> bool:
        """Return whether the initial scan across configured forums has run."""
        return self._initialized

    async def _scan_forum_highest_id(self, forum: discord.ForumChannel) -> int:
        """Scan active and archived threads in a single forum for the highest task ID."""
        highest = extract_max_task_id(thread.name for thread in forum.threads)
        try:
            async for thread in forum.archived_threads(limit=None):
                task_id = extract_task_id(thread.name)
                if task_id is not None and task_id > highest:
                    highest = task_id
        except discord.HTTPException:
            logger.warning(
                "Could not scan archived threads for forum %s; using active/partial scan.",
                forum.id,
                exc_info=True,
            )
        return highest

    async def _scan_highest_id(self, resolve_forum: ForumResolver) -> int:
        """Scan all configured forums and return the highest existing task ID."""
        highest = 0
        for forum_id in self._forum_ids:
            forum = await resolve_forum(forum_id)
            if forum is None:
                continue
            forum_max = await self._scan_forum_highest_id(forum)
            highest = max(highest, forum_max)
        return highest

    @asynccontextmanager
    async def reserve_id(self, resolve_forum: ForumResolver) -> AsyncIterator[int]:
        """Reserve the next sequential ID under a lock and commit only on success."""
        async with self._lock:
            if not self._initialized:
                self._last_id = await self._scan_highest_id(resolve_forum)
                self._initialized = True
            candidate_id = self._last_id + 1
            yield candidate_id
            self._last_id = candidate_id
