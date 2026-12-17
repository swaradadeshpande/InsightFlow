import json

import httpx
import pytest

from app.services import llm_client

from app.core.config import Settings
from app.services.llm_client import (
    AnthropicClient, GeminiClient, LLMError, LLMNotConfigured, build_llm_client, llm_is_configured,
)

@pytest.fixture(autouse=True)
def no_real_waiting(monkeypatch):
    """Record the waits instead of sleeping, so tests stay fast."""
    waits = []
    monkeypatch.setattr(llm_client, "_sleep", waits.append)
    return waits


KEY = "sk-super-secret-key-123"
MESSAGES = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "{}"}, {"role": "user", "content": "more"}]


def make_client(cls, handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return cls(KEY, "some-model", http_client=http)


def test_anthropic_request_shape_and_response_parsing():
    seen = {}

    def handler(request):
        seen["url"], seen["headers"], seen["body"] = str(request.url), request.headers, json.loads(request.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "hello "}, {"type": "text", "text": "world"}]})

    text = make_client(AnthropicClient, handler).complete("SYS", MESSAGES)
    assert text == "hello world"
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == KEY and seen["headers"]["anthropic-version"]
    assert seen["body"]["system"] == "SYS" and seen["body"]["model"] == "some-model"
    assert seen["body"]["messages"] == MESSAGES and seen["body"]["max_tokens"] > 0


def test_gemini_request_shape_and_response_parsing():
    seen = {}

    def handler(request):
        seen["url"], seen["headers"], seen["body"] = str(request.url), request.headers, json.loads(request.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hi there"}]}}]})

    client = GeminiClient(KEY, "models/gemini-x", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.complete("SYS", MESSAGES) == "hi there"
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent"
    assert KEY not in seen["url"] and seen["headers"]["x-goog-api-key"] == KEY  # key is in a header only
    assert seen["body"]["system_instruction"]["parts"][0]["text"] == "SYS"
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model", "user"]  # "assistant" -> "model"


@pytest.mark.parametrize("cls", [AnthropicClient, GeminiClient])
@pytest.mark.parametrize("status, expected", [(401, "API key"), (403, "API key"), (404, "LLM_MODEL"), (429, "rate-limited"), (500, "overloaded"), (503, "overloaded")])
def test_http_errors_become_friendly_messages_without_leaking_the_key(cls, status, expected):
    client = make_client(cls, lambda request: httpx.Response(status, json={"error": {"message": "boom"}}))
    with pytest.raises(LLMError, match=expected) as exc:
        client.complete("s", MESSAGES)
    assert KEY not in str(exc.value)


@pytest.mark.parametrize("cls", [AnthropicClient, GeminiClient])
def test_timeouts_and_network_failures_are_friendly(cls):
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def down(request):
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(LLMError, match="too long"):
        make_client(cls, timeout).complete("s", MESSAGES)
    with pytest.raises(LLMError, match="Could not reach"):
        make_client(cls, down).complete("s", MESSAGES)


@pytest.mark.parametrize("cls, body", [(AnthropicClient, {"content": []}), (GeminiClient, {"candidates": []}), (GeminiClient, {})])
def test_empty_or_blocked_replies_are_errors(cls, body):
    with pytest.raises(LLMError):
        make_client(cls, lambda request: httpx.Response(200, json=body)).complete("s", MESSAGES)


def settings_with(**kw):
    return Settings(database_url="sqlite://", secret_key="k" * 40, _env_file=None, **kw)


def test_configuration_detection_and_factory():
    assert llm_is_configured(settings_with()) is False
    with pytest.raises(LLMNotConfigured):
        build_llm_client(settings_with())
    with pytest.raises(LLMNotConfigured):  # provider set but no key
        build_llm_client(settings_with(llm_provider="anthropic", llm_model="m"))
    with pytest.raises(LLMNotConfigured):  # unknown provider
        build_llm_client(settings_with(llm_provider="skynet", llm_api_key="k", llm_model="m"))

    ok = settings_with(llm_provider="Gemini", llm_api_key="k", llm_model="m")
    assert llm_is_configured(ok) and isinstance(build_llm_client(ok), GeminiClient)
    ok = settings_with(llm_provider="anthropic", llm_api_key="k", llm_model="m")
    assert isinstance(build_llm_client(ok), AnthropicClient)


OK_ANTHROPIC = {"content": [{"type": "text", "text": "fine"}]}
OK_GEMINI = {"candidates": [{"content": {"parts": [{"text": "fine"}]}}]}


@pytest.mark.parametrize("cls, ok", [(AnthropicClient, OK_ANTHROPIC), (GeminiClient, OK_GEMINI)])
def test_a_temporary_503_is_retried_and_then_succeeds(cls, ok, no_real_waiting):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={"error": {"message": "high demand"}}) if len(calls) < 3 else httpx.Response(200, json=ok)

    assert make_client(cls, handler).complete("s", MESSAGES) == "fine"
    assert len(calls) == 3
    assert no_real_waiting == [2, 5]  # it waited between tries


def test_a_persistent_503_gives_up_after_three_tries_with_a_clear_message(no_real_waiting):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})

    with pytest.raises(LLMError, match="overloaded.*503.*3 times") as exc:
        make_client(GeminiClient, handler).complete("s", MESSAGES)
    assert len(calls) == 3 and KEY not in str(exc.value)


@pytest.mark.parametrize("status", [401, 403, 404, 400])
def test_errors_that_retrying_cannot_fix_are_not_retried(status, no_real_waiting):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status, json={"error": {"message": "nope"}})

    with pytest.raises(LLMError):
        make_client(AnthropicClient, handler).complete("s", MESSAGES)
    assert len(calls) == 1 and no_real_waiting == []


def test_retry_after_header_is_respected_but_capped(no_real_waiting):
    replies = iter([
        httpx.Response(429, headers={"retry-after": "3"}),
        httpx.Response(429, headers={"retry-after": "999"}),
        httpx.Response(200, json=OK_ANTHROPIC),
    ])
    assert make_client(AnthropicClient, lambda request: next(replies)).complete("s", MESSAGES) == "fine"
    assert no_real_waiting == [3, 10]
