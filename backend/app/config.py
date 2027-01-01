"""Application settings loaded from environment variables and an optional `.env` file.

API keys are optional at startup so the service (and `/health`) runs without them.
Each external integration calls `Settings.require_key` when it is actually used.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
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

    # Financial Modeling Prep (verified 2026-12-26: `/stable` API; legacy `/api/v3` is not
    # available to accounts created after Aug 2025). The free plan is documented as up to
    # 5 years of history and a daily call cap. TODO verify against your own plan.
    fmp_base_url: str = "https://financialmodelingprep.com/stable"
    fmp_timeout_seconds: float = Field(default=10.0, gt=0)
    fmp_max_retries: int = Field(default=2, ge=0, le=5)
    fmp_statement_years: int = Field(default=5, ge=2, le=30)

    # On-disk cache for raw API responses (saves rate-limited calls). TTL <= 0 disables it.
    cache_dir: Path = REPO_ROOT / "backend" / ".cache"
    cache_ttl_seconds: int = 86_400

    # Google Gemini LLM provider (used when agents run; GEMINI_API_KEY validated on use).
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = Field(default=30.0, gt=0)
    gemini_max_retries: int = Field(default=3, ge=0, le=5)
    gemini_temperature: float = Field(default=0.2, ge=0.0, le=2.0)

    # Finnhub company news (verified live 2026-12-28: `/api/v1/company-news`, X-Finnhub-Token).
    finnhub_base_url: str = "https://finnhub.io/api/v1"
    finnhub_timeout_seconds: float = Field(default=10.0, gt=0)
    finnhub_max_retries: int = Field(default=2, ge=0, le=5)
    finnhub_news_days: int = Field(default=30, ge=1, le=365)
    finnhub_news_limit: int = Field(default=20, ge=1, le=100)

    def require_key(self, name: ApiKeyName) -> str:
        """Return the API key value, or raise `MissingApiKeyError` if it is unset or blank."""
        value: SecretStr | None = getattr(self, name)
        if value is None or not value.get_secret_value().strip():
            raise MissingApiKeyError(name)
        return value.get_secret_value().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
