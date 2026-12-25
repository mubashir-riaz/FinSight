import pytest

from app.config import MissingApiKeyError


def test_config_loads_from_env(make_settings):
    settings = make_settings(
        FMP_API_KEY="fmp-test",
        FINNHUB_API_KEY="finnhub-test",
        GEMINI_API_KEY="gemini-test",
        DATABASE_URL="postgresql+psycopg://u:p@localhost:5432/finsight",
        LOG_LEVEL="DEBUG",
    )
    assert settings.fmp_api_key.get_secret_value() == "fmp-test"
    assert settings.finnhub_api_key.get_secret_value() == "finnhub-test"
    assert settings.gemini_api_key.get_secret_value() == "gemini-test"
    assert settings.database_url.endswith("/finsight")
    assert settings.log_level == "DEBUG"


def test_keys_optional_at_startup(make_settings):
    settings = make_settings()
    assert settings.fmp_api_key is None
    assert settings.finnhub_api_key is None
    assert settings.gemini_api_key is None
    assert settings.database_url is None


def test_require_key_missing_raises(make_settings):
    settings = make_settings()
    with pytest.raises(MissingApiKeyError, match="FMP_API_KEY"):
        settings.require_key("fmp_api_key")


def test_require_key_blank_raises(make_settings):
    settings = make_settings(GEMINI_API_KEY="   ")
    with pytest.raises(MissingApiKeyError, match="GEMINI_API_KEY"):
        settings.require_key("gemini_api_key")


def test_require_key_returns_value(make_settings):
    settings = make_settings(FINNHUB_API_KEY="finnhub-test")
    assert settings.require_key("finnhub_api_key") == "finnhub-test"


def test_secret_not_exposed_in_repr(make_settings):
    settings = make_settings(FMP_API_KEY="super-secret")
    assert "super-secret" not in repr(settings)
