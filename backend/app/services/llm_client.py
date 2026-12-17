"""A thin wrapper around the AI provider, so the rest of the app never talks to one directly.

The agent only needs one operation: send a system prompt plus a conversation, get text
back. Each provider is a small class that does exactly that over plain HTTPS, so adding
another provider means adding another ~30-line class and one line in build_llm_client().

Honest note: these two providers were written from the providers' public API docs and
are covered by tests that use a fake HTTP server. They have NOT been run against the real
services in development (no API keys were available), so your first real question is
the first real test.
"""
import time
from abc import ABC, abstractmethod

import httpx

from app.core.config import Settings

_MAX_TOKENS = 1500

# Providers sometimes answer "I'm busy, try again" (HTTP 429/5xx). That is usually gone within
# seconds, so we wait briefly and retry before giving up. Wrong keys (401/403) and unknown
# models (404) are NOT retried because trying again can't fix them.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = (2, 5)  # wait before attempt 2, then before attempt 3
_MAX_WAIT_SECONDS = 10
_sleep = time.sleep  # tests replace this so they don't really wait


class LLMError(Exception):
    """Something went wrong talking to the AI provider. Safe to show to the user."""


class LLMNotConfigured(LLMError):
    pass


class LLMClient(ABC):
    @abstractmethod
    def complete(self, system: str, messages: list[dict[str, str]]) -> str:
        """messages: [{"role": "user" | "assistant", "content": "..."}], oldest first."""


def _wait_time(response: httpx.Response, attempt: int) -> float:
    """How long to wait before the next try: the provider's Retry-After hint if it gave one."""
    hint = response.headers.get("retry-after", "")
    if hint.isdigit():
        return min(int(hint), _MAX_WAIT_SECONDS)
    return _BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)]


def _post_json(http: httpx.Client, url: str, headers: dict, payload: dict) -> dict:
    """POST and return parsed JSON, turning every failure into a friendly LLMError.

    Temporary provider trouble (429/5xx) is retried a couple of times first.
    Error messages never include the URL or headers, so an API key can't leak.
    """
    response = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            response = http.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMError("The AI provider took too long to respond. Try again.") from exc
        except httpx.HTTPError as exc:
            raise LLMError("Could not reach the AI provider. Check your internet connection.") from exc

        if response.status_code not in _RETRYABLE_STATUS or attempt == _MAX_ATTEMPTS - 1:
            break
        _sleep(_wait_time(response, attempt))

    status = response.status_code
    if status in (401, 403):
        raise LLMError("The AI provider rejected the API key. Check LLM_API_KEY in backend/.env.")
    if status == 404:
        raise LLMError("The AI provider doesn't know that model. Check LLM_MODEL in backend/.env.")
    if status == 429:
        raise LLMError(
            f"The AI provider says you're rate-limited or out of quota (tried {_MAX_ATTEMPTS} times). "
            "Wait a minute and ask again."
        )
    if status in _RETRYABLE_STATUS:
        raise LLMError(
            f"The AI provider is overloaded or having trouble right now (error {status}, "
            f"tried {_MAX_ATTEMPTS} times). This is usually temporary: wait a minute and ask again."
        )
    if status >= 400:
        detail = ""
        try:
            error = response.json().get("error", {})
            detail = error.get("message", "") if isinstance(error, dict) else str(error)
        except ValueError:
            pass
        raise LLMError(f"The AI provider returned an error ({status}). {detail[:200]}".strip())

    try:
        return response.json()
    except ValueError as exc:
        raise LLMError("The AI provider sent back something unreadable.") from exc


class AnthropicClient(LLMClient):
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str, model: str, timeout: int = 60, http_client: httpx.Client | None = None):
        self._key, self._model = api_key, model
        self._http = http_client or httpx.Client(timeout=timeout)

    def complete(self, system: str, messages: list[dict[str, str]]) -> str:
        data = _post_json(
            self._http,
            self.URL,
            {"x-api-key": self._key, "anthropic-version": "2023-06-01"},
            {"model": self._model, "max_tokens": _MAX_TOKENS, "system": system, "messages": messages},
        )
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if not text.strip():
            raise LLMError("The AI provider returned an empty reply.")
        return text


class GeminiClient(LLMClient):
    BASE = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, api_key: str, model: str, timeout: int = 60, http_client: httpx.Client | None = None):
        self._key = api_key
        self._model = model.removeprefix("models/")
        self._http = http_client or httpx.Client(timeout=timeout)

    def complete(self, system: str, messages: list[dict[str, str]]) -> str:
        payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            # Larger token limit because some Gemini models count their "thinking" in it.
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        data = _post_json(
            self._http,
            f"{self.BASE}/{self._model}:generateContent",
            {"x-goog-api-key": self._key},  # header, not ?key=, so it can't end up in a URL
            payload,
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("The AI provider returned no answer (it may have blocked the request).") from exc
        if not text.strip():
            raise LLMError("The AI provider returned an empty reply.")
        return text


PROVIDERS = {"anthropic": AnthropicClient, "gemini": GeminiClient}


def llm_is_configured(settings: Settings) -> bool:
    return (
        settings.llm_provider.lower() in PROVIDERS
        and bool(settings.llm_api_key.strip())
        and bool(settings.llm_model.strip())
    )


def build_llm_client(settings: Settings) -> LLMClient:
    if not llm_is_configured(settings):
        raise LLMNotConfigured(
            "The AI assistant isn't set up. Add LLM_PROVIDER (anthropic or gemini), LLM_API_KEY "
            "and LLM_MODEL to backend/.env and restart the backend."
        )
    provider = PROVIDERS[settings.llm_provider.lower()]
    return provider(settings.llm_api_key.strip(), settings.llm_model.strip(), settings.llm_timeout_seconds)
