"""Runtime settings. The catalog is not required to load them."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_LLM_MODEL = "openai/gpt-oss-120b"
DECOMMISSIONED_LLM_MODELS = frozenset({"llama-3.3-70b-versatile"})
DEFAULT_CORS_ORIGINS = (
    "http://127.0.0.1:3000",
    "http://localhost:3000",
)

# INR for two people. Endpoints 400 and 800 belong to medium.
BUDGET_BANDS = {
    "low": {"minimum_exclusive": None, "maximum_exclusive": 400},
    "medium": {"minimum_inclusive": 400, "maximum_inclusive": 800},
    "high": {"minimum_exclusive": 800, "maximum_exclusive": None},
}


class ConfigError(ValueError):
    """Raised when process configuration cannot be used."""


@dataclass(frozen=True)
class Settings:
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: float
    llm_enabled: bool

    def __repr__(self) -> str:
        return (
            "Settings("
            f"llm_base_url={self.llm_base_url!r}, "
            "llm_api_key='***', "
            f"llm_model={self.llm_model!r}, "
            f"llm_timeout_seconds={self.llm_timeout_seconds!r}, "
            f"llm_enabled={self.llm_enabled!r})"
        )


def budget_for_cost(cost_for_two: int) -> str:
    """Return low, medium, or high for a parsed cost."""
    if cost_for_two < 400:
        return "low"
    if cost_for_two <= 800:
        return "medium"
    return "high"


def cors_origins(environ: dict[str, str] | None = None) -> list[str]:
    """Local Next.js origins, plus any extra origins from CORS_ORIGINS."""
    if environ is None:
        _load_dotenv(PROJECT_ROOT / ".env")
        source: dict[str, str] = os.environ
    else:
        source = environ

    origins = list(DEFAULT_CORS_ORIGINS)
    for item in source.get("CORS_ORIGINS", "").split(","):
        origin = item.strip().rstrip("/")
        if origin and origin not in origins:
            origins.append(origin)
    return origins


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    """Read LLM settings. A missing key disables the provider and still returns settings."""
    source = os.environ if environ is None else environ
    if environ is None:
        _load_dotenv(PROJECT_ROOT / ".env")

    api_key = source.get("LLM_API_KEY", "").strip()
    base_url = source.get("LLM_BASE_URL", "").strip()
    model = _model_name(source.get("LLM_MODEL"))
    timeout = _parse_timeout(source.get("LLM_TIMEOUT_SECONDS"))
    llm_enabled = bool(api_key and base_url and model)

    if api_key and not llm_enabled:
        logger.error(
            "LLM_BASE_URL or LLM_MODEL is blank. LLM calls are disabled."
        )

    return Settings(
        llm_base_url=base_url,
        llm_api_key=api_key,
        llm_model=model,
        llm_timeout_seconds=timeout,
        llm_enabled=llm_enabled,
    )


def _model_name(raw: str | None) -> str:
    """Use GPT-OSS when the model is unset. A blank value still disables the provider."""
    if raw is None:
        return DEFAULT_LLM_MODEL
    model = raw.strip()
    if model in DECOMMISSIONED_LLM_MODELS:
        logger.warning(
            "LLM_MODEL %s is decommissioned. Using %s.",
            model,
            DEFAULT_LLM_MODEL,
        )
        return DEFAULT_LLM_MODEL
    return model


def _parse_timeout(raw: str | None) -> float:
    if raw is None or raw.strip() == "":
        return DEFAULT_TIMEOUT_SECONDS
    try:
        timeout = float(raw.strip())
    except ValueError as exc:
        raise ConfigError(
            "LLM_TIMEOUT_SECONDS must be a positive number."
        ) from exc
    if timeout <= 0:
        raise ConfigError("LLM_TIMEOUT_SECONDS must be a positive number.")
    return timeout


def _load_dotenv(path: Path) -> None:
    """Load a local .env without overriding variables already set in the process."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
