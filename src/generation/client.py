"""Groq chat client. OpenAI-compatible, and silent about the API key."""

from __future__ import annotations

import json
import logging
from typing import Protocol

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

TEMPERATURE = 0.2
MAX_COMPLETION_TOKENS = 1024

GPT_OSS_PREFIX = "openai/gpt-oss"
QWEN_PREFIX = "qwen/"


class ChatError(Exception):
    """Timeout, HTTP failure, or network error. Callers must not retry these."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ModelOutputError(Exception):
    """A 200 body that is not usable model text. Callers may retry once."""


class ChatClient(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return the assistant message text."""


class HttpChatClient:
    """POST {base}/chat/completions. The key is sent and never logged."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    def complete(self, messages: list[dict[str, str]]) -> str:
        url = self._settings.llm_base_url.rstrip("/") + "/chat/completions"
        body = {
            "model": self._settings.llm_model,
            "messages": messages,
            "temperature": TEMPERATURE,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
            "response_format": {"type": "json_object"},
        }
        effort = _reasoning_effort(self._settings.llm_model)
        if effort is not None:
            body["reasoning_effort"] = effort
            body["reasoning_format"] = "hidden"
        client_options: dict[str, object] = {
            "timeout": self._settings.llm_timeout_seconds
        }
        if self._transport is not None:
            client_options["transport"] = self._transport
        try:
            with httpx.Client(**client_options) as http:
                response = http.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self._settings.llm_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ChatError("timeout") from exc
        except httpx.HTTPError as exc:
            raise ChatError("network") from exc
        if response.status_code != 200:
            raise ChatError("http")
        return _message_text(response)


def _reasoning_effort(model: str) -> str | None:
    if model.startswith(GPT_OSS_PREFIX):
        return "low"
    if model.startswith(QWEN_PREFIX):
        return "none"
    return None


def _message_text(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise ModelOutputError("response was not JSON") from exc
    if not isinstance(payload, dict):
        raise ModelOutputError("response was not a JSON object")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelOutputError("response had no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise ModelOutputError("response had no message")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ModelOutputError("response content was empty")
    return content
