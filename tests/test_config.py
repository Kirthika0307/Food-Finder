import logging

import pytest

from app.config import (
    DEFAULT_CORS_ORIGINS,
    DEFAULT_LLM_MODEL,
    ConfigError,
    budget_for_cost,
    cors_origins,
    load_settings,
)


def test_missing_key_disables_llm() -> None:
    settings = load_settings({})

    assert settings.llm_enabled is False
    assert settings.llm_api_key == ""
    assert settings.llm_timeout_seconds == 20.0
    assert "LLM_API_KEY" not in repr(settings)


def test_blank_model_with_key_disables_llm(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        settings = load_settings(
            {
                "LLM_API_KEY": "secret-key",
                "LLM_BASE_URL": "https://example.test/v1",
                "LLM_MODEL": "  ",
            }
        )

    assert settings.llm_enabled is False
    assert "secret-key" not in caplog.text
    assert "LLM_MODEL" in caplog.text


def test_missing_model_uses_gpt_oss() -> None:
    settings = load_settings(
        {
            "LLM_API_KEY": "secret-key",
            "LLM_BASE_URL": "https://api.groq.com/openai/v1",
        }
    )

    assert settings.llm_enabled is True
    assert settings.llm_model == DEFAULT_LLM_MODEL
    assert DEFAULT_LLM_MODEL == "openai/gpt-oss-120b"


def test_decommissioned_llama_model_is_replaced(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        settings = load_settings(
            {
                "LLM_API_KEY": "secret-key",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                "LLM_MODEL": "llama-3.3-70b-versatile",
            }
        )

    assert settings.llm_model == "openai/gpt-oss-120b"
    assert settings.llm_enabled is True
    assert "secret-key" not in caplog.text
    assert "llama-3.3-70b-versatile" in caplog.text


def test_complete_llm_settings_enable_provider() -> None:
    settings = load_settings(
        {
            "LLM_API_KEY": "secret-key",
            "LLM_BASE_URL": "https://example.test/v1",
            "LLM_MODEL": "demo",
            "LLM_TIMEOUT_SECONDS": "12",
        }
    )

    assert settings.llm_enabled is True
    assert settings.llm_timeout_seconds == 12.0


def test_blank_timeout_uses_default() -> None:
    settings = load_settings({"LLM_TIMEOUT_SECONDS": "  "})

    assert settings.llm_timeout_seconds == 20.0


@pytest.mark.parametrize("raw", ["0", "-1", "nope"])
def test_invalid_timeout_is_rejected(raw: str) -> None:
    with pytest.raises(ConfigError):
        load_settings({"LLM_TIMEOUT_SECONDS": raw})


@pytest.mark.parametrize(
    ("cost", "band"),
    [(0, "low"), (399, "low"), (400, "medium"), (800, "medium"), (801, "high")],
)
def test_budget_bands(cost: int, band: str) -> None:
    assert budget_for_cost(cost) == band


def test_cors_origins_keep_localhost_and_add_configured_hosts() -> None:
    origins = cors_origins(
        {"CORS_ORIGINS": " https://food-finder.vercel.app/ , https://preview.vercel.app "}
    )

    assert origins[:2] == list(DEFAULT_CORS_ORIGINS)
    assert "https://food-finder.vercel.app" in origins
    assert "https://preview.vercel.app" in origins
