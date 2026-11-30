"""The review agent: a bounded tool-using loop over a local LLM.

Each iteration the model emits one JSON :class:`AgentAction`. The loop:

* validates it strictly; invalid output is sent back with the errors
  (*self-repair*) up to ``max_repairs`` times;
* executes ``call_tool`` actions through the read-only :class:`ToolRegistry`
  and feeds the (truncated) observation back;
* detects repeated identical calls, so a small model cannot spin in place;
* enforces step and wall-clock budgets, warning the model on its final step;
* compacts old observations when the history approaches the model's context
  window, which matters for 8k-token local models.

The loop never raises for model misbehaviour; it returns an
:class:`AgentRunResult` whose status explains how the run ended.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.core.logging import get_logger
from app.schemas.agent import AgentAction, AgentFinalReport, AgentRunStatus, AgentStep
from app.services.agent import prompts
from app.services.agent.context import ReviewContext
from app.services.agent.tools import ToolError, ToolRegistry
from app.services.llm.base import ChatMessage, LLMError, LLMProvider, LLMUnavailableError

logger = get_logger(__name__)

ACTION_SCHEMA: dict[str, Any] = AgentAction.model_json_schema()
_CHARS_PER_TOKEN = 3  # conservative estimate for code-heavy text
_KEEP_RECENT_OBSERVATIONS = 2
_COMPACTED_PREFIX_CHARS = 200
_MAX_ECHOED_REPLY_CHARS = 2000


@dataclass(slots=True)
class AgentRunResult:
    """Outcome of one agent run."""

    status: AgentRunStatus
    report: AgentFinalReport | None = None
    detail: str = ""
    steps: list[AgentStep] = field(default_factory=list)

    @property
    def tool_calls(self) -> int:
        """Number of tool executions (excluding invalid replies and the finish)."""
        return sum(1 for s in self.steps if s.action == "call_tool")


def parse_action(raw: str) -> AgentAction:
    """Extract and validate the first JSON object in ``raw``.

    Tolerates Markdown code fences and leading prose, which small models
    often add despite instructions.

    Raises:
        ValueError: with a concise, model-readable explanation.
    """
    start = raw.find("{")
    if start == -1:
        msg = "no JSON object found"
        raise ValueError(msg)
    try:
        payload, _end = json.JSONDecoder().raw_decode(raw[start:])
    except json.JSONDecodeError as exc:
        msg = f"invalid JSON ({exc.msg} at position {exc.pos})"
        raise ValueError(msg) from exc
    if not isinstance(payload, dict):
        msg = "the reply must be a JSON object"
        raise ValueError(msg)
    try:
        return AgentAction.model_validate(payload)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['msg']}" for e in exc.errors()[:6]
        )
        raise ValueError(f"schema validation failed: {problems}") from exc


def truncate(text: str, limit: int) -> str:
    """Cut ``text`` to ``limit`` characters with an explicit marker."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} characters]"


class ReviewAgent:
    """Runs the investigate → report loop for one file."""

    def __init__(
        self,
        provider: LLMProvider,
        registry: ToolRegistry | None = None,
        *,
        max_steps: int = 8,
        max_repairs: int = 2,
        timeout_seconds: float = 600.0,
        observation_chars: int = 6000,
        context_tokens: int = 8192,
        inline_source_lines: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._registry = registry or ToolRegistry()
        self._max_steps = max_steps
        self._max_repairs = max_repairs
        self._timeout = timeout_seconds
        self._observation_chars = observation_chars
        self._history_budget = context_tokens * _CHARS_PER_TOKEN
        self._inline_source_lines = inline_source_lines
        self._clock = clock

    def run(self, ctx: ReviewContext) -> AgentRunResult:
        """Investigate ``ctx`` and return the model's (unverified) report."""
        messages = [
            ChatMessage("system", prompts.system_prompt(self._registry, self._max_steps)),
            ChatMessage("user", prompts.intro_message(ctx, self._inline_source_lines)),
        ]
        result = AgentRunResult(status=AgentRunStatus.STEP_LIMIT)
        seen_calls: dict[str, str] = {}
        repairs = 0
        deadline = self._clock() + self._timeout

        for index in range(1, self._max_steps + 1):
            if self._clock() > deadline:
                result.status = AgentRunStatus.TIME_LIMIT
                result.detail = f"agent exceeded {self._timeout:.0f}s"
                return result
            if index == self._max_steps:
                messages.append(ChatMessage("user", prompts.FINAL_STEP_NUDGE))
            self._compact(messages)

            started = self._clock()
            try:
                raw = self._provider.complete(messages, json_schema=ACTION_SCHEMA)
            except LLMUnavailableError as exc:
                return self._end(result, AgentRunStatus.LLM_UNAVAILABLE, str(exc))
            except LLMError as exc:
                return self._end(result, AgentRunStatus.LLM_ERROR, str(exc))

            try:
                action = parse_action(raw)
            except ValueError as exc:
                repairs += 1
                result.steps.append(
                    AgentStep(
                        index=index,
                        action="invalid",
                        observation=str(exc),
                        ok=False,
                        duration_ms=self._elapsed_ms(started),
                    )
                )
                if repairs > self._max_repairs:
                    return self._end(
                        result,
                        AgentRunStatus.INVALID_OUTPUT,
                        f"gave up after {repairs} invalid replies",
                    )
                messages.append(ChatMessage("assistant", raw[:_MAX_ECHOED_REPLY_CHARS]))
                messages.append(ChatMessage("user", prompts.REPAIR_TEMPLATE.format(error=exc)))
                continue

            messages.append(ChatMessage("assistant", raw))
            if action.action == "finish":
                result.steps.append(
                    AgentStep(
                        index=index,
                        action="finish",
                        thought=action.thought,
                        observation=f"{len(action.report.findings)} findings reported"
                        if action.report
                        else "",
                        duration_ms=self._elapsed_ms(started),
                    )
                )
                result.report = action.report
                return self._end(result, AgentRunStatus.COMPLETED, "")

            observation, ok = self._call_tool(action, ctx, seen_calls)
            result.steps.append(
                AgentStep(
                    index=index,
                    action="call_tool",
                    thought=action.thought,
                    tool=action.tool,
                    arguments=action.arguments,
                    observation=observation,
                    ok=ok,
                    duration_ms=self._elapsed_ms(started),
                )
            )
            messages.append(
                ChatMessage("user", prompts.observation_message(action.tool or "", observation))
            )

        result.detail = f"no final report within {self._max_steps} steps"
        return result

    def _call_tool(
        self, action: AgentAction, ctx: ReviewContext, seen: dict[str, str]
    ) -> tuple[str, bool]:
        tool = action.tool or ""
        key = json.dumps([tool, action.arguments], sort_keys=True, default=str)
        if key in seen:
            return prompts.DUPLICATE_CALL_NOTE, False
        try:
            observation = self._registry.execute(tool, action.arguments, ctx)
            ok = True
        except ToolError as exc:
            observation, ok = f"Tool error: {exc}", False
        observation = truncate(observation, self._observation_chars)
        seen[key] = observation
        return observation, ok

    def _compact(self, messages: list[ChatMessage]) -> None:
        """Shrink older observations when the history nears the context budget."""
        if sum(len(m.content) for m in messages) <= self._history_budget:
            return
        observation_indices = [
            i
            for i, m in enumerate(messages)
            if m.role == "user" and m.content.startswith("Observation from")
        ]
        for i in observation_indices[:-_KEEP_RECENT_OBSERVATIONS]:
            content = messages[i].content
            if content.endswith("[compacted]"):
                continue
            messages[i] = ChatMessage(
                "user", content[:_COMPACTED_PREFIX_CHARS] + "\n... [compacted]"
            )

    def _elapsed_ms(self, started: float) -> float:
        return max(0.0, (self._clock() - started) * 1000)

    @staticmethod
    def _end(result: AgentRunResult, status: AgentRunStatus, detail: str) -> AgentRunResult:
        result.status = status
        result.detail = detail
        if status is not AgentRunStatus.COMPLETED:
            logger.warning("Agent run ended with %s: %s", status.value, detail)
        return result
