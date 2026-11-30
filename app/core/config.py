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
    guild_id: int = Field(..., gt=0, description="Target Discord guild (server) ID.")
    forum_todos_id: int = Field(..., gt=0, description="Channel ID of the #todos forum.")
    forum_review_id: int = Field(..., gt=0, description="Channel ID of the #review forum.")
    forum_done_id: int = Field(..., gt=0, description="Channel ID of the #done forum.")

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
