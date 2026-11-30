"""Tests for the Ollama adapter (via httpx.MockTransport) and LLM settings."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import Settings, is_local_host
from app.services.llm import ChatMessage, LLMError, LLMUnavailableError, OllamaProvider
from app.services.llm import build_provider as build

MESSAGES = [ChatMessage("system", "s"), ChatMessage("user", "u")]


def _provider(handler, model: str = "qwen2.5-coder:7b") -> OllamaProvider:
    return OllamaProvider(
        "http://localhost:11434",
        model,
        temperature=0.0,
        context_tokens=4096,
        transport=httpx.MockTransport(handler),
    )


def test_chat_request_shape_and_reply() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "hi"}})

    reply = _provider(handler).complete(MESSAGES, json_schema={"type": "object"})
    body = seen["body"]
    assert reply == "hi"
    assert seen["path"] == "/api/chat"
    assert isinstance(body, dict)
    assert body["model"] == "qwen2.5-coder:7b"
    assert body["stream"] is False
    assert body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0.0, "num_ctx": 4096}
    assert body["messages"] == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
    ]


def test_no_schema_means_no_format_field() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "format" not in json.loads(request.content)
        return httpx.Response(200, json={"message": {"content": "x"}})

    assert _provider(handler).complete(MESSAGES) == "x"


def test_missing_model_is_unavailable_with_pull_hint() -> None:
    provider = _provider(lambda _r: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(LLMUnavailableError, match=r"ollama pull qwen2\.5-coder:7b"):
        provider.complete(MESSAGES)


def test_connection_refused_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMUnavailableError):
        _provider(handler).complete(MESSAGES)


def test_timeout_is_llm_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMError, match="timed out"):
        _provider(handler).complete(MESSAGES)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="boom"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json={"message": {"content": 42}}),
    ],
)
def test_bad_responses_raise_llm_error(response: httpx.Response) -> None:
    with pytest.raises(LLMError):
        _provider(lambda _r: response).complete(MESSAGES)


@pytest.mark.parametrize(
    ("models", "model", "available"),
    [
        (["qwen2.5-coder:7b"], "qwen2.5-coder:7b", True),
        (["qwen2.5-coder:latest"], "qwen2.5-coder", True),
        (["llama3:8b"], "qwen2.5-coder:7b", False),
        ([], "qwen2.5-coder:7b", False),
    ],
)
def test_availability_checks_model_is_pulled(models, model, available) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": m} for m in models]})

    ok, detail = _provider(handler, model=model).availability()
    assert ok is available
    if not available:
        assert "ollama pull" in detail


def test_availability_when_server_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    ok, detail = _provider(handler).availability()
    assert not ok
    assert "not reachable" in detail


def test_client_ignores_proxy_environment(monkeypatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:9999")
    provider = OllamaProvider("http://localhost:11434", "m")
    assert provider._client._trust_env is False


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("localhost", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("10.0.0.5", True),
        ("192.168.1.20", True),
        ("host.docker.internal", True),
        ("ollama", True),
        ("api.example.com", False),
        ("8.8.8.8", False),
    ],
)
def test_is_local_host(host: str, local: bool) -> None:
    assert is_local_host(host) is local


def test_remote_llm_rejected_unless_allowed() -> None:
    with pytest.raises(ValueError, match="not local"):
        Settings(_env_file=None, ollama_base_url="https://llm.example.com")
    settings = Settings(
        _env_file=None, ollama_base_url="https://llm.example.com", allow_remote_llm=True
    )
    assert settings.ollama_base_url == "https://llm.example.com"


def test_remote_url_allowed_when_llm_disabled() -> None:
    Settings(_env_file=None, llm_provider="disabled", ollama_base_url="https://llm.example.com")


@pytest.mark.parametrize("url", ["ftp://localhost", "localhost:11434", "http://"])
def test_invalid_ollama_urls(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        Settings(_env_file=None, ollama_base_url=url)


def test_build_provider_respects_disabled() -> None:
    assert build(Settings(_env_file=None, llm_provider="disabled")) is None
    provider = build(Settings(_env_file=None, llm_model="codellama:7b"))
    assert provider is not None
    assert provider.model == "codellama:7b"
