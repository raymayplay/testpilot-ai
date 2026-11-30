"""Model-agnostic LLM interface.

The rest of TestPilot depends only on :class:`LLMProvider`, so a different
local runtime (llama.cpp server, vLLM, LM Studio) or model can be added by
writing one adapter, without touching the agent, prompts or API.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One message in a chat-style conversation."""

    role: Role
    content: str


class LLMError(Exception):
    """The model could not produce a response (timeout, server error, bad payload)."""


class LLMUnavailableError(LLMError):
    """The model server is unreachable or the configured model is not installed."""


@runtime_checkable
class LLMProvider(Protocol):
    """A chat-completion backend."""

    name: str
    model: str

    def complete(
        self, messages: Sequence[ChatMessage], *, json_schema: dict[str, Any] | None = None
    ) -> str:
        """Return the assistant reply text.

        ``json_schema``, when given, asks the backend to constrain output to
        that schema. Callers must still validate the reply: constrained
        decoding is best-effort across models.
        """
        ...

    def availability(self) -> tuple[bool, str]:
        """``(available, human-readable detail)`` — cheap, safe to call per request."""
        ...
