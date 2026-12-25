"""Application settings loaded from environment variables and an optional `.env` file.

API keys are optional at startup so the service (and `/health`) runs without them.
Each external integration calls `Settings.require_key` when it is actually used.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# `.env` lives at the repository root (one level above `backend/`).
REPO_ROOT = Path(__file__).resolve().parents[2]

ApiKeyName = Literal["fmp_api_key", "finnhub_api_key", "gemini_api_key"]


class MissingApiKeyError(RuntimeError):
    """Raised when an integration is used but its API key is not configured."""

    def __init__(self, key_name: str) -> None:
        self.env_var = key_name.upper()
        super().__init__(
            f"{self.env_var} is not set. Add it to your .env file to use this integration."
        )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"

    fmp_api_key: SecretStr | None = None
    finnhub_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    database_url: str | None = None

    def require_key(self, name: ApiKeyName) -> str:
        """Return the API key value, or raise `MissingApiKeyError` if it is unset or blank."""
        value: SecretStr | None = getattr(self, name)
        if value is None or not value.get_secret_value().strip():
            raise MissingApiKeyError(name)
        return value.get_secret_value().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
