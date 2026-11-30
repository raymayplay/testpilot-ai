"""Local LLM integration behind a provider-agnostic interface."""

from __future__ import annotations

from app.core.config import Settings
from app.services.llm.base import ChatMessage, LLMError, LLMProvider, LLMUnavailableError
from app.services.llm.ollama import OllamaProvider

__all__ = [
    "ChatMessage",
    "LLMError",
    "LLMProvider",
    "LLMUnavailableError",
    "OllamaProvider",
    "build_provider",
]


def build_provider(settings: Settings) -> LLMProvider | None:
    """Create the configured provider, or ``None`` when AI features are disabled."""
    if settings.llm_provider == "disabled":
        return None
    return OllamaProvider(
        settings.ollama_base_url,
        settings.llm_model,
        timeout=settings.llm_timeout_seconds,
        temperature=settings.llm_temperature,
        context_tokens=settings.llm_context_tokens,
    )
