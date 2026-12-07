"""Unit tests for application configuration loading and validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core import Settings, get_settings

REQUIRED_ENV_KEYS = (
    "DISCORD_TOKEN",
    "FORUM_TODOS_ID",
    "FORUM_REVIEW_ID",
    "FORUM_DONE_ID",
)

ALL_ENV_KEYS = (
    *REQUIRED_ENV_KEYS,
    "GUILD_ID",
    "CLIPAI_API_URL",
    "CLIPAI_WEB_URL",
    "CLIPAI_DESKTOP_DOWNLOAD_URL",
    "CLIPAI_BOT_API_KEY",
)

VALID_ENV = {
    "DISCORD_TOKEN": "test-bot-token-value",
    "GUILD_ID": "100000000000000001",
    "FORUM_TODOS_ID": "100000000000000002",
    "FORUM_REVIEW_ID": "100000000000000003",
    "FORUM_DONE_ID": "100000000000000004",
}


@pytest.fixture(autouse=True)
def clear_bot_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear all bot configuration environment variables before each test."""
    for key in ALL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _apply_env(monkeypatch: pytest.MonkeyPatch, overrides: dict[str, str] | None = None) -> None:
    """Populate environment variables with valid defaults and optional overrides."""
    values = {**VALID_ENV, **(overrides or {})}
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_settings_loads_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings should load valid values and mask the Discord token."""
    _apply_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.discord_token.get_secret_value() == VALID_ENV["DISCORD_TOKEN"]
    assert VALID_ENV["DISCORD_TOKEN"] not in repr(settings)
    assert settings.guild_id == 100000000000000001
    assert settings.forum_todos_id == 100000000000000002
    assert settings.forum_review_id == 100000000000000003
    assert settings.forum_done_id == 100000000000000004


def test_settings_loads_from_env_file(tmp_path: Path) -> None:
    """Settings should load values from a specified .env file."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in VALID_ENV.items()),
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.discord_token.get_secret_value() == VALID_ENV["DISCORD_TOKEN"]
    assert settings.guild_id == 100000000000000001
    assert settings.forum_done_id == 100000000000000004


@pytest.mark.parametrize("missing_key", REQUIRED_ENV_KEYS)
def test_settings_missing_required_var_raises(
    monkeypatch: pytest.MonkeyPatch,
    missing_key: str,
) -> None:
    """Missing any required environment variable should fail validation."""
    _apply_env(monkeypatch)
    monkeypatch.delenv(missing_key)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("guild_value", [None, "", "   "])
def test_settings_allows_optional_guild_id(
    monkeypatch: pytest.MonkeyPatch,
    guild_value: str | None,
) -> None:
    """Omitting or leaving GUILD_ID blank should set guild_id to None."""
    _apply_env(monkeypatch)
    if guild_value is None:
        monkeypatch.delenv("GUILD_ID")
    else:
        monkeypatch.setenv("GUILD_ID", guild_value)

    settings = Settings(_env_file=None)

    assert settings.guild_id is None


@pytest.mark.parametrize("blank_token", ["", "   ", "\t\n"])
def test_settings_rejects_blank_token(
    monkeypatch: pytest.MonkeyPatch,
    blank_token: str,
) -> None:
    """Empty or whitespace-only DISCORD_TOKEN should fail validation."""
    _apply_env(monkeypatch, {"DISCORD_TOKEN": blank_token})

    with pytest.raises(ValidationError, match="DISCORD_TOKEN must not be empty"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "field_name",
    ["GUILD_ID", "FORUM_TODOS_ID", "FORUM_REVIEW_ID", "FORUM_DONE_ID"],
)
@pytest.mark.parametrize("invalid_id", ["0", "-42", "not-a-number"])
def test_settings_rejects_invalid_snowflake_ids(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    invalid_id: str,
) -> None:
    """Non-positive or non-numeric Discord snowflake IDs should fail validation."""
    _apply_env(monkeypatch, {field_name: invalid_id})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "overrides",
    [
        {"FORUM_REVIEW_ID": VALID_ENV["FORUM_TODOS_ID"]},
        {"FORUM_DONE_ID": VALID_ENV["FORUM_REVIEW_ID"]},
        {"FORUM_DONE_ID": VALID_ENV["FORUM_TODOS_ID"]},
    ],
)
def test_settings_rejects_duplicate_forum_ids(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, str],
) -> None:
    """Forum channel IDs must all be distinct."""
    _apply_env(monkeypatch, overrides)

    with pytest.raises(ValidationError, match="Forum channel IDs must be distinct"):
        Settings(_env_file=None)


def test_get_settings_returns_settings_instance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_settings should return a validated Settings object."""
    monkeypatch.chdir(tmp_path)
    _apply_env(monkeypatch)

    settings = get_settings()

    assert isinstance(settings, Settings)
    assert settings.guild_id == 100000000000000001


def test_settings_clipai_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings should provide safe defaults for CLIPAÍ integration fields."""
    _apply_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.clipai_api_url == "https://api.clipaitv.com.br"
    assert settings.clipai_web_url == "https://clipaitv.com.br"
    assert (
        settings.clipai_desktop_download_url
        == "https://github.com/Davi-PF/clipai-desktop/releases/latest"
    )
    assert settings.clipai_bot_api_key.get_secret_value() == ""


def test_settings_normalizes_clipai_urls_and_masks_bot_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Custom CLIPAÍ URLs should strip trailing slashes and mask the bot API key."""
    _apply_env(
        monkeypatch,
        {
            "CLIPAI_API_URL": "  http://localhost:8000/  ",
            "CLIPAI_WEB_URL": "https://clipaitv.com.br/",
            "CLIPAI_DESKTOP_DOWNLOAD_URL": "https://clipaitv.com.br/download/",
            "CLIPAI_BOT_API_KEY": "  bot-secret-key-123  ",
        },
    )

    settings = Settings(_env_file=None)

    assert settings.clipai_api_url == "http://localhost:8000"
    assert settings.clipai_web_url == "https://clipaitv.com.br"
    assert settings.clipai_desktop_download_url == "https://clipaitv.com.br/download"
    assert settings.clipai_bot_api_key.get_secret_value() == "bot-secret-key-123"
    assert "bot-secret-key-123" not in repr(settings)


def test_settings_accepts_none_bot_api_key() -> None:
    """Passing None for clipai_bot_api_key should normalize to an empty SecretStr."""
    settings = Settings(
        _env_file=None,
        discord_token="test-bot-token-value",
        forum_todos_id=100000000000000002,
        forum_review_id=100000000000000003,
        forum_done_id=100000000000000004,
        clipai_bot_api_key=None,  # type: ignore[arg-type]
    )

    assert settings.clipai_bot_api_key.get_secret_value() == ""


@pytest.mark.parametrize(
    "field_name",
    ["CLIPAI_API_URL", "CLIPAI_WEB_URL", "CLIPAI_DESKTOP_DOWNLOAD_URL"],
)
@pytest.mark.parametrize("invalid_url", ["", "   ", "ftp://clipaitv.com.br", "clipaitv.com.br"])
def test_settings_rejects_invalid_clipai_urls(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    invalid_url: str,
) -> None:
    """CLIPAÍ URL settings must be non-empty http:// or https:// URLs."""
    _apply_env(monkeypatch, {field_name: invalid_url})

    with pytest.raises(ValidationError, match="http:// or https://"):
        Settings(_env_file=None)
