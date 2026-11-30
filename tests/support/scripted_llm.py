"""Deterministic LLM test double.

Replays a script of replies (strings, callables or exceptions) and records
every request, so agent behaviour can be tested exactly without a model.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from app.services.llm.base import ChatMessage

Reply = str | Exception | Callable[[Sequence[ChatMessage]], str]


def tool_call(tool: str, thought: str = "investigating", **arguments: Any) -> str:
    """JSON for a call_tool action."""
    return json.dumps(
        {"thought": thought, "action": "call_tool", "tool": tool, "arguments": arguments}
    )


def finish(*findings: dict[str, Any], summary: str = "Review complete.") -> str:
    """JSON for a finish action."""
    return json.dumps(
        {
            "thought": "done",
            "action": "finish",
            "report": {"summary": summary, "findings": list(findings)},
        }
    )


def claim(line: int, evidence: str, **overrides: Any) -> dict[str, Any]:
    """A well-formed AI finding claim."""
    base: dict[str, Any] = {
        "title": "Possible defect",
        "line": line,
        "severity": "high",
        "category": "logic",
        "evidence": evidence,
        "explanation": "This code is wrong for the reason described.",
        "failure_scenario": "input X gives wrong output Y",
        "suggested_fix": "do Z",
        "confidence": 0.9,
    }
    base.update(overrides)
    return base


class ScriptedLLM:
    """Replays scripted replies; raises AssertionError if the script runs out."""

    name = "scripted"

    def __init__(
        self, replies: Sequence[Reply], *, model: str = "scripted-1", available: bool = True
    ) -> None:
        self.model = model
        self._replies = list(replies)
        self._available = available
        self.requests: list[list[ChatMessage]] = []
        self.schemas: list[dict[str, Any] | None] = []

    def availability(self) -> tuple[bool, str]:
        return self._available, "ready" if self._available else "scripted model offline"

    def complete(
        self, messages: Sequence[ChatMessage], *, json_schema: dict[str, Any] | None = None
    ) -> str:
        self.requests.append(list(messages))
        self.schemas.append(json_schema)
        if not self._replies:
            raise AssertionError("ScriptedLLM ran out of replies")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply(messages) if callable(reply) else reply
