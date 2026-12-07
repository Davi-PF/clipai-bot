"""Unit tests for the async ClipaiApiClient using httpx.MockTransport."""

import json
from collections.abc import Callable

import httpx
import pytest

from app.services.clipai_client import (
    ClipaiApiClient,
    ClipaiApiError,
    ClipaiApiTimeoutError,
    ClipaiApiUnavailableError,
)


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    bot_api_key: str = "",
) -> ClipaiApiClient:
    """Create a ClipaiApiClient backed by an offline httpx.MockTransport."""
    transport = httpx.MockTransport(handler)
    async_client = httpx.AsyncClient(
        base_url="https://api.clipaitv.com.br",
        transport=transport,
    )
    return ClipaiApiClient(
        "https://api.clipaitv.com.br/",
        bot_api_key=bot_api_key,
        http_client=async_client,
    )


async def test_get_random_clip_with_filters_returns_clip() -> None:
    """get_random_clip should send game and exclude_id query params and parse JSON."""
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={"id": "clip-2", "slug": "ace-valorant", "title": "Ace insano"},
        )

    client = _make_client(handler)
    clip = await client.get_random_clip(game="  valorant  ", exclude_id=" clip-1 ")

    assert captured["path"] == "/api/v1/clips/random"
    assert captured["params"] == {"game": "valorant", "exclude_id": "clip-1"}
    assert clip == {"id": "clip-2", "slug": "ace-valorant", "title": "Ace insano"}


async def test_get_random_clip_returns_none_on_404_and_rejects_non_dict() -> None:
    """get_random_clip should return None on 404 and raise ClipaiApiError on bad types."""
    client_404 = _make_client(lambda _req: httpx.Response(404, json={"detail": "not found"}))
    assert await client_404.get_random_clip() is None

    client_bad = _make_client(lambda _req: httpx.Response(200, json=["unexpected"]))
    with pytest.raises(ClipaiApiError, match="Unexpected clipai-api payload"):
        await client_bad.get_random_clip()


async def test_get_top_weekly_clips_sends_weekly_params_and_extracts_items() -> None:
    """get_top_weekly_clips should query sort=popular, period=7d, and slice items."""
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        items = [{"id": f"c-{idx}", "slug": f"clip-{idx}"} for idx in range(7)]
        return httpx.Response(200, json={"items": items, "total": 7})

    client = _make_client(handler)
    clips = await client.get_top_weekly_clips(game="cs2", limit=5)

    assert captured["path"] == "/api/v1/clips"
    assert captured["params"] == {
        "sort": "popular",
        "period": "7d",
        "page_size": "5",
        "limit": "5",
        "game": "cs2",
    }
    assert len(clips) == 5
    assert clips[0]["id"] == "c-0"


async def test_get_top_weekly_clips_supports_list_and_rejects_bad_shape() -> None:
    """get_top_weekly_clips should accept a raw list or raise on unexpected JSON shape."""
    client_list = _make_client(
        lambda _req: httpx.Response(200, json=[{"id": "1"}, "ignored", {"id": "2"}])
    )
    clips = await client_list.get_top_weekly_clips(limit=5)
    assert clips == [{"id": "1"}, {"id": "2"}]

    client_bad = _make_client(lambda _req: httpx.Response(200, json={"items": "not-a-list"}))
    with pytest.raises(ClipaiApiError, match="Unexpected clipai-api list payload"):
        await client_bad.get_top_weekly_clips()


async def test_get_user_recent_views_skips_http_without_api_key() -> None:
    """get_user_recent_views should return None immediately when bot_api_key is unset."""
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"items": []})

    client = _make_client(handler, bot_api_key="")
    assert client.has_bot_api_key is False
    assert await client.get_user_recent_views("123456789") is None
    assert called is False


async def test_get_user_recent_views_sends_bot_key_and_handles_404() -> None:
    """get_user_recent_views should send X-Bot-Api-Key and return None on 404."""
    captured: dict[str, object] = {}

    def handler_ok(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        captured["api_key"] = request.headers.get("X-Bot-Api-Key")
        return httpx.Response(
            200,
            json={"items": [{"id": "recent-1", "slug": "recent-slug"}], "total": 1},
        )

    client_ok = _make_client(handler_ok, bot_api_key="secret-bot-key")
    assert client_ok.has_bot_api_key is True
    items = await client_ok.get_user_recent_views(" 987654321 ", limit=5)

    assert captured["path"] == "/api/v1/bot/users/987654321/recent-views"
    assert captured["params"] == {"limit": "5"}
    assert captured["api_key"] == "secret-bot-key"
    assert items == [{"id": "recent-1", "slug": "recent-slug"}]

    client_unlinked = _make_client(
        lambda _req: httpx.Response(404, json={"error": {"code": "RESOURCE_NOT_FOUND"}}),
        bot_api_key="secret-bot-key",
    )
    assert await client_unlinked.get_user_recent_views("987654321") is None


async def test_client_translates_timeout_network_server_client_and_json_errors() -> None:
    """Network failures, timeouts, 4xx/5xx statuses, and bad JSON should raise ClipaiApiError."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    def network_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ClipaiApiTimeoutError):
        await _make_client(timeout_handler).get_random_clip()

    with pytest.raises(ClipaiApiUnavailableError):
        await _make_client(network_handler).get_random_clip()

    with pytest.raises(ClipaiApiUnavailableError):
        await _make_client(lambda _req: httpx.Response(503)).get_top_weekly_clips()

    with pytest.raises(ClipaiApiError, match="HTTP 401"):
        await _make_client(
            lambda _req: httpx.Response(401),
            bot_api_key="bad-key",
        ).get_user_recent_views("123")

    with pytest.raises(ClipaiApiError, match="Invalid JSON"):
        await _make_client(
            lambda _req: httpx.Response(200, content=b"{invalid-json")
        ).get_random_clip()


async def test_client_aclose_closes_owned_http_client() -> None:
    """aclose should close the internally created httpx.AsyncClient."""
    client = ClipaiApiClient("https://api.clipaitv.com.br")
    await client.aclose()
    assert client._client.is_closed is True

    raw = httpx.AsyncClient(
        base_url="https://api.clipaitv.com.br",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={})),
    )
    injected_client = ClipaiApiClient("https://api.clipaitv.com.br", http_client=raw)
    await injected_client.aclose()
    assert raw.is_closed is False
    await raw.aclose()


def test_extract_clip_items_rejects_unexpected_top_level_type() -> None:
    """_extract_clip_items should raise ClipaiApiError when JSON is neither dict nor list."""
    with pytest.raises(ClipaiApiError, match="Unexpected clipai-api list payload"):
        ClipaiApiClient._extract_clip_items(json.loads('"just-a-string"'), 5)
