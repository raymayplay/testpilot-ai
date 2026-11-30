"""Ollama adapter (``/api/chat`` and ``/api/tags``).

Uses Ollama's structured-output support (``format`` = JSON schema) and
``temperature`` 0 by default for reproducible reviews. ``trust_env=False``
stops httpx honouring ``HTTP(S)_PROXY`` variables, so source code sent to a
local model can never be routed through a proxy.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from app.core.logging import get_logger
from app.services.llm.base import ChatMessage, LLMError, LLMUnavailableError

logger = get_logger(__name__)

_AVAILABILITY_TIMEOUT = 3.0
_HTTP_NOT_FOUND = 404


class OllamaProvider:
    """Chat completions against a local Ollama server."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout: float = 120.0,
        temperature: float = 0.0,
        context_tokens: int = 8192,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._options = {"temperature": temperature, "num_ctx": context_tokens}
        self._client = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(timeout, connect=5.0),
            transport=transport,
            trust_env=False,
        )

    def _model_matches(self, name: str) -> bool:
        return name == self.model or (":" not in self.model and name == f"{self.model}:latest")

    def availability(self) -> tuple[bool, str]:
        """Check the server is up and the model has been pulled."""
        try:
            response = self._client.get("/api/tags", timeout=_AVAILABILITY_TIMEOUT)
            response.raise_for_status()
            models = [m.get("name", "") for m in response.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            return False, f"Ollama not reachable at {self._client.base_url}: {type(exc).__name__}"
        if any(self._model_matches(name) for name in models):
            return True, f"model {self.model} ready"
        return False, f"model {self.model} is not installed; run: ollama pull {self.model}"

    def complete(
        self, messages: Sequence[ChatMessage], *, json_schema: dict[str, Any] | None = None
    ) -> str:
        """Send a non-streaming chat request and return the reply content."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": self._options,
        }
        if json_schema is not None:
            payload["format"] = json_schema
        try:
            response = self._client.post("/api/chat", json=payload)
        except httpx.ConnectError as exc:
            raise LLMUnavailableError(f"cannot connect to Ollama: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise LLMError("Ollama request timed out") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama request failed: {type(exc).__name__}") from exc

        if response.status_code == _HTTP_NOT_FOUND:
            raise LLMUnavailableError(
                f"model {self.model} not found on the Ollama server; run: ollama pull {self.model}"
            )
        if response.is_error:
            raise LLMError(f"Ollama returned HTTP {response.status_code}: {response.text[:200]}")
        try:
            content = response.json()["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMError("Ollama returned an unexpected response body") from exc
        if not isinstance(content, str):
            raise LLMError("Ollama returned non-text message content")
        return content
