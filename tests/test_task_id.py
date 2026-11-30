"""Unit tests for stateless sequential task ID parsing, formatting, and locking."""

import asyncio
from unittest.mock import MagicMock

import discord
import pytest

from app.core.task_id import (
    MAX_THREAD_NAME_LENGTH,
    TaskIdGenerator,
    extract_max_task_id,
    extract_task_id,
    format_task_code,
    format_task_title,
)


def _make_async_iter(items: list[MagicMock]) -> MagicMock:
    """Create a callable mock returning an async iterator over items."""

    def _iter(*_args: object, **_kwargs: object):
        async def _generator():
            for item in items:
                yield item

        return _generator()

    return MagicMock(side_effect=_iter)


def _make_thread(name: str) -> MagicMock:
    """Build a minimal mock thread carrying a title."""
    thread = MagicMock(spec=discord.Thread)
    thread.name = name
    return thread


def _make_forum(
    forum_id: int,
    *,
    active_names: list[str] | None = None,
    archived_names: list[str] | None = None,
    fail_archived: bool = False,
) -> MagicMock:
    """Build a mock discord.ForumChannel with active and archived threads."""
    forum = MagicMock(spec=discord.ForumChannel)
    forum.id = forum_id
    forum.threads = [_make_thread(name) for name in (active_names or [])]
    if fail_archived:
        response = MagicMock()
        response.status = 500
        response.reason = "Internal Server Error"

        def _failing_iter(*_args: object, **_kwargs: object):
            async def _generator():
                if False:
                    yield  # pragma: no cover
                raise discord.HTTPException(response, "Archived fetch failed")

            return _generator()

        forum.archived_threads = MagicMock(side_effect=_failing_iter)
    else:
        forum.archived_threads = _make_async_iter(
            [_make_thread(name) for name in (archived_names or [])]
        )
    return forum


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("[000001] Fix player", 1),
        ("[42] Short prefix", 42),
        ("[1000000] Seven digits", 1_000_000),
        ("[0] Zero", 0),
        ("Legacy title without prefix", None),
        ("Middle [000005] id", None),
        ("[abc] Non-numeric", None),
        ("", None),
        (" [000001] Leading space", None),
    ],
)
def test_extract_task_id_parses_leading_bracket_numbers(title: str, expected: int | None) -> None:
    """extract_task_id should match only a leading [digits] prefix."""
    assert extract_task_id(title) == expected


@pytest.mark.parametrize(
    ("titles", "expected"),
    [
        ([], 0),
        (["Legacy task", "Another unnumbered task"], 0),
        (["[000003] Third", "Legacy", "[000010] Tenth", "[000002] Second"], 10),
    ],
)
def test_extract_max_task_id_finds_highest_or_zero(titles: list[str], expected: int) -> None:
    """extract_max_task_id should return the highest numeric prefix or 0."""
    assert extract_max_task_id(titles) == expected


@pytest.mark.parametrize(
    ("task_id", "expected"),
    [
        (1, "[000001]"),
        (42, "[000042]"),
        (1_000_000, "[1000000]"),
    ],
)
def test_format_task_code_zero_pads_to_six_digits(task_id: int, expected: str) -> None:
    """format_task_code should zero-pad task IDs up to at least 6 digits."""
    assert format_task_code(task_id) == expected


def test_format_task_title_formats_and_truncates_safely() -> None:
    """format_task_title should enforce Discord's 100-char limit and clean whitespace."""
    assert format_task_title(1, "  Corrigir login  ") == "[000001] Corrigir login"

    long_title = ("A" * 89) + "   " + ("B" * 20)
    formatted = format_task_title(7, long_title)
    assert formatted == "[000007] " + ("A" * 89)
    assert len(formatted) <= MAX_THREAD_NAME_LENGTH

    exact_limit = format_task_title(12, "X" * 120)
    assert len(exact_limit) == MAX_THREAD_NAME_LENGTH
    assert exact_limit == "[000012] " + ("X" * 91)

    assert format_task_title(1, "Title", max_length=5) == "[0000"


async def test_generator_scans_active_and_archived_threads_across_all_forums() -> None:
    """Lazy init should scan active and archived threads across all configured forums once."""
    forums = {
        1: _make_forum(1, active_names=["Legacy", "[000004] Active todos"]),
        2: _make_forum(2, archived_names=["[000015] Highest archived", "[000002] Older"]),
        3: _make_forum(3, active_names=["[000009] Active done"], archived_names=["Sem prefixo"]),
    }
    resolve_calls: list[int] = []

    async def _resolve(forum_id: int) -> discord.ForumChannel | None:
        resolve_calls.append(forum_id)
        return forums.get(forum_id)

    generator = TaskIdGenerator((1, 2, 3))
    assert generator.initialized is False
    assert generator.last_id == 0

    async with generator.reserve_id(_resolve) as first_id:
        assert first_id == 16

    assert generator.initialized is True
    assert generator.last_id == 16
    assert resolve_calls == [1, 2, 3]

    async with generator.reserve_id(_resolve) as second_id:
        assert second_id == 17

    assert generator.last_id == 17
    assert resolve_calls == [1, 2, 3]


async def test_generator_handles_empty_missing_and_archived_error_forums() -> None:
    """Empty forums start at 1; missing forums and archived HTTP errors do not crash."""
    empty_forums = {
        1: _make_forum(1, active_names=["Old task"]),
        2: _make_forum(2),
    }

    async def _resolve_empty(forum_id: int) -> discord.ForumChannel | None:
        return empty_forums.get(forum_id)

    empty_gen = TaskIdGenerator((1, 2, 3))
    async with empty_gen.reserve_id(_resolve_empty) as first_id:
        assert first_id == 1

    partial_forums = {
        1: _make_forum(1, active_names=["[000005] Active"], fail_archived=True),
    }

    async def _resolve_partial(forum_id: int) -> discord.ForumChannel | None:
        return partial_forums.get(forum_id)

    partial_gen = TaskIdGenerator((1, 999))
    async with partial_gen.reserve_id(_resolve_partial) as next_id:
        assert next_id == 6


async def test_generator_serializes_concurrent_reservations() -> None:
    """Concurrent reserve_id calls must scan once and return strictly unique IDs."""
    forums = {1: _make_forum(1), 2: _make_forum(2), 3: _make_forum(3)}
    scan_count = 0

    async def _resolve(forum_id: int) -> discord.ForumChannel | None:
        nonlocal scan_count
        scan_count += 1
        await asyncio.sleep(0)
        return forums.get(forum_id)

    generator = TaskIdGenerator((1, 2, 3))

    async def _worker() -> int:
        async with generator.reserve_id(_resolve) as task_id:
            await asyncio.sleep(0)
            return task_id

    results = await asyncio.gather(*(_worker() for _ in range(5)))

    assert results == [1, 2, 3, 4, 5]
    assert scan_count == 3
    assert generator.last_id == 5


async def test_generator_does_not_commit_id_when_caller_raises() -> None:
    """A failure inside reserve_id must leave last_id unchanged for the next attempt."""
    forums = {1: _make_forum(1, active_names=["[000002] Existing"])}

    async def _resolve(forum_id: int) -> discord.ForumChannel | None:
        return forums.get(forum_id)

    generator = TaskIdGenerator((1,))

    with pytest.raises(RuntimeError, match="discord api failed"):
        async with generator.reserve_id(_resolve) as candidate:
            assert candidate == 3
            raise RuntimeError("discord api failed")

    assert generator.initialized is True
    assert generator.last_id == 2

    async with generator.reserve_id(_resolve) as retried:
        assert retried == 3
    assert generator.last_id == 3

    async with generator.reserve_id(_resolve) as following:
        assert following == 4
    assert generator.last_id == 4
