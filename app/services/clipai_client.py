"""Async HTTP client for integrating clipai-bot with clipai-api."""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 10.0


class ClipaiApiError(Exception):
    """Base exception raised when clipai-api requests fail."""


class ClipaiApiTimeoutError(ClipaiApiError):
    """Raised when a request to clipai-api exceeds the configured timeout."""


class ClipaiApiUnavailableError(ClipaiApiError):
    """Raised when clipai-api is unreachable or returns a 5xx response."""


class ClipaiApiClient:
    """Async HTTP client wrapping community clip endpoints on clipai-api."""

    def __init__(
        self,
        base_url: str,
        *,
        bot_api_key: str = "",
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the client with a base URL, optional bot key, and short timeout."""
        self._base_url = base_url.strip().rstrip("/")
        self._bot_api_key = bot_api_key.strip()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(timeout),
            headers={"Accept": "application/json"},
        )

    @property
    def has_bot_api_key(self) -> bool:
        """Return whether a service-to-service bot API key is configured."""
        return bool(self._bot_api_key)

    async def aclose(self) -> None:
        """Close the underlying HTTP client when owned by this instance."""
        if self._owns_client:
            await self._client.aclose()

    async def get_random_clip(
        self,
        game: str | None = None,
        exclude_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Fetch one random ready public clip, optionally filtered by game or excluded ID."""
        params: dict[str, str | int] = {}
        if game and game.strip():
            params["game"] = game.strip()
        if exclude_id and exclude_id.strip():
            params["exclude_id"] = exclude_id.strip()

        payload = await self._get_json(
            "/api/v1/clips/random",
            params=params or None,
            allow_not_found=True,
        )
        if payload is None:
            return None
        if not isinstance(payload, dict):
            raise ClipaiApiError("Unexpected clipai-api payload for random clip.")
        return payload

    async def get_top_weekly_clips(
        self,
        game: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Fetch the top popular public clips from the last 7 days."""
        # clipai-api uses page_size for pagination; limit is also sent for compatibility.
        params: dict[str, str | int] = {
            "sort": "popular",
            "period": "7d",
            "page_size": limit,
            "limit": limit,
        }
        if game and game.strip():
            params["game"] = game.strip()

        payload = await self._get_json("/api/v1/clips", params=params)
        return self._extract_clip_items(payload, limit)

    async def get_user_recent_views(
        self,
        discord_id: str,
        limit: int = 5,
    ) -> list[dict[str, Any]] | None:
        """Fetch recently viewed clips for a linked Discord account when bot key is set."""
        cleaned_id = discord_id.strip()
        if not self._bot_api_key or not cleaned_id:
            return None

        payload = await self._get_json(
            f"/api/v1/bot/users/{cleaned_id}/recent-views",
            params={"limit": limit},
            headers={"X-Bot-Api-Key": self._bot_api_key},
            allow_not_found=True,
        )
        if payload is None:
            return None
        return self._extract_clip_items(payload, limit)

    async def _get_json(
        self,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        allow_not_found: bool = False,
    ) -> Any:
        """Perform a GET request and translate network/HTTP failures to ClipaiApiError."""
        try:
            response = await self._client.get(path, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            logger.warning("Timeout calling clipai-api endpoint %s.", path)
            raise ClipaiApiTimeoutError("clipai-api request timed out.") from exc
        except httpx.RequestError as exc:
            logger.warning("Network error calling clipai-api endpoint %s.", path)
            raise ClipaiApiUnavailableError("clipai-api is currently unreachable.") from exc

        return self._parse_response(response, path, allow_not_found=allow_not_found)

    @staticmethod
    def _parse_response(
        response: httpx.Response,
        path: str,
        *,
        allow_not_found: bool,
    ) -> Any:
        """Validate status code and decode JSON body cleanly."""
        if allow_not_found and response.status_code == 404:
            return None
        if response.status_code >= 500:
            logger.warning("clipai-api returned %s for %s.", response.status_code, path)
            raise ClipaiApiUnavailableError("clipai-api returned a server error.")
        if response.status_code >= 400:
            logger.warning("clipai-api returned HTTP %s for %s.", response.status_code, path)
            raise ClipaiApiError(f"clipai-api returned HTTP {response.status_code}.")

        try:
            return response.json()
        except ValueError as exc:
            logger.warning("Invalid JSON payload from clipai-api endpoint %s.", path)
            raise ClipaiApiError("Invalid JSON response from clipai-api.") from exc

    @staticmethod
    def _extract_clip_items(payload: Any, limit: int) -> list[dict[str, Any]]:
        """Extract a bounded list of clip dicts from a paginated or list payload."""
        if isinstance(payload, dict):
            raw_items = payload.get("items")
        elif isinstance(payload, list):
            raw_items = payload
        else:
            raw_items = None

        if not isinstance(raw_items, list):
            raise ClipaiApiError("Unexpected clipai-api list payload.")

        return [item for item in raw_items if isinstance(item, dict)][:limit]
