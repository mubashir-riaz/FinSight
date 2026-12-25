import pytest

from app.config import Settings

API_KEY_ENV_VARS = ("FMP_API_KEY", "FINNHUB_API_KEY", "GEMINI_API_KEY")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove API key env vars so tests never depend on a developer's real keys."""
    for var in (*API_KEY_ENV_VARS, "DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


@pytest.fixture
def make_settings(clean_env: pytest.MonkeyPatch):
    """Build Settings from env vars only, ignoring any local `.env` file."""

    def _make(**env: str) -> Settings:
        for key, value in env.items():
            clean_env.setenv(key, value)
        return Settings(_env_file=None)

    return _make
