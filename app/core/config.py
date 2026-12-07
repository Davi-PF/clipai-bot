"""Application configuration loaded and validated via Pydantic Settings."""

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for clipai-bot."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    discord_token: SecretStr = Field(..., description="Discord bot authentication token.")
    guild_id: int | None = Field(
        default=None,
        gt=0,
        description="Optional target Discord guild (server) ID for instant command sync.",
    )
    forum_todos_id: int = Field(..., gt=0, description="Channel ID of the #todos forum.")
    forum_review_id: int = Field(..., gt=0, description="Channel ID of the #review forum.")
    forum_done_id: int = Field(..., gt=0, description="Channel ID of the #done forum.")
    clipai_api_url: str = Field(
        default="https://api.clipaitv.com.br",
        description="Base URL of the clipai-api backend.",
    )
    clipai_web_url: str = Field(
        default="https://clipaitv.com.br",
        description="Public web URL of CLIPAÍ.",
    )
    clipai_desktop_download_url: str = Field(
        default="https://github.com/Davi-PF/clipai-desktop/releases/latest",
        description="Download URL for CLIPAÍ Desktop.",
    )
    clipai_bot_api_key: SecretStr = Field(
        default=SecretStr(""),
        description="Optional shared API key sent via X-Bot-Api-Key header.",
    )

    @field_validator("guild_id", mode="before")
    @classmethod
    def normalize_empty_guild_id(cls, value: object) -> object:
        """Convert blank GUILD_ID values into None for global sync fallback."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("clipai_bot_api_key", mode="before")
    @classmethod
    def normalize_empty_bot_api_key(cls, value: object) -> object:
        """Convert None CLIPAI_BOT_API_KEY values into an empty string."""
        if value is None:
            return ""
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("clipai_api_url", "clipai_web_url", "clipai_desktop_download_url")
    @classmethod
    def validate_http_url(cls, value: str) -> str:
        """Strip whitespace/trailing slashes and ensure an http(s) URL scheme."""
        cleaned = value.strip().rstrip("/")
        if not cleaned or not cleaned.startswith(("http://", "https://")):
            raise ValueError("URL settings must start with http:// or https://.")
        return cleaned

    @field_validator("discord_token")
    @classmethod
    def validate_discord_token(cls, value: SecretStr) -> SecretStr:
        """Reject empty or whitespace-only Discord tokens."""
        if not value.get_secret_value().strip():
            raise ValueError("DISCORD_TOKEN must not be empty.")
        return value

    @model_validator(mode="after")
    def validate_distinct_forum_ids(self) -> "Settings":
        """Ensure the three Kanban forum channels have distinct IDs."""
        forum_ids = {self.forum_todos_id, self.forum_review_id, self.forum_done_id}
        if len(forum_ids) != 3:
            raise ValueError("Forum channel IDs must be distinct.")
        return self


def get_settings() -> Settings:
    """Build and return a validated Settings instance."""
    return Settings()
