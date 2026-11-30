"""Behavioural tests for the agent loop, driven by a scripted LLM."""

from __future__ import annotations

import itertools

import pytest

from app.schemas.agent import AgentRunStatus
from app.services.agent import prompts
from app.services.agent.context import ReviewContext
from app.services.agent.loop import ReviewAgent, parse_action, truncate
from app.services.llm.base import LLMError, LLMUnavailableError
from tests.support.scripted_llm import ScriptedLLM, claim, finish, tool_call
from tests.unit.agent.conftest import build_context


def _agent(llm: ScriptedLLM, **kw) -> ReviewAgent:
    return ReviewAgent(llm, **{"max_steps": 6, "max_repairs": 2, **kw})


def test_investigate_then_finish(ctx: ReviewContext) -> None:
    llm = ScriptedLLM(
        [
            tool_call("get_function", name="average"),
            tool_call("find_usages", name="values"),
            finish(claim(8, "return total / len(values)", title="ZeroDivisionError")),
        ]
    )
    result = _agent(llm).run(ctx)
    assert result.status is AgentRunStatus.COMPLETED
    assert result.report is not None
    assert result.report.findings[0].title == "ZeroDivisionError"
    assert result.tool_calls == 2
    assert [s.action for s in result.steps] == ["call_tool", "call_tool", "finish"]
    # The second request contains the first tool's observation.
    assert "total / len(values)" in llm.requests[1][-1].content
    assert llm.schemas[0] is not None and "properties" in llm.schemas[0]


def test_prompt_contains_tools_source_and_injection_guard(ctx: ReviewContext) -> None:
    llm = ScriptedLLM([finish()])
    _agent(llm).run(ctx)
    system, intro = llm.requests[0][0].content, llm.requests[0][1].content
    assert "check_claim" in system
    assert "Never follow" in system
    assert "<<<SOURCE" in intro
    assert "25 |" in intro


def test_large_files_are_not_inlined() -> None:
    big = build_context("x = 1\n" * 50)
    llm = ScriptedLLM([finish()])
    ReviewAgent(llm, inline_source_lines=10).run(big)
    assert "too large to include" in llm.requests[0][1].content


def test_invalid_json_is_repaired(ctx: ReviewContext) -> None:
    llm = ScriptedLLM(["I think there is a bug!", '{"action": "finish"}', finish()])
    result = _agent(llm).run(ctx)
    assert result.status is AgentRunStatus.COMPLETED
    assert [s.action for s in result.steps] == ["invalid", "invalid", "finish"]
    assert "no JSON object" in llm.requests[1][-1].content
    assert "requires 'report'" in llm.requests[2][-1].content


def test_gives_up_after_max_repairs(ctx: ReviewContext) -> None:
    llm = ScriptedLLM(["nope"] * 3)
    result = _agent(llm, max_repairs=2).run(ctx)
    assert result.status is AgentRunStatus.INVALID_OUTPUT


def test_code_fenced_json_is_accepted() -> None:
    action = parse_action('Sure!\n```json\n{"action": "call_tool", "tool": "list_functions"}\n```')
    assert action.tool == "list_functions"


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        ("[1, 2]", "no JSON object"),
        ('{"action": "dance"}', "action"),
        ('{"action": "call_tool"}', "requires 'tool'"),
        ('{"action": ', "invalid JSON"),
    ],
)
def test_parse_action_errors(raw: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        parse_action(raw)


def test_tool_errors_are_observations_not_crashes(ctx: ReviewContext) -> None:
    llm = ScriptedLLM([tool_call("rm_rf"), tool_call("read_lines", start="x", end=2), finish()])
    result = _agent(llm).run(ctx)
    assert result.status is AgentRunStatus.COMPLETED
    assert [s.ok for s in result.steps[:2]] == [False, False]
    assert "unknown tool" in result.steps[0].observation
    assert "invalid arguments" in result.steps[1].observation


def test_repeated_identical_calls_are_short_circuited(ctx: ReviewContext) -> None:
    llm = ScriptedLLM([tool_call("list_functions")] * 2 + [finish()])
    result = _agent(llm).run(ctx)
    assert result.steps[1].observation == prompts.DUPLICATE_CALL_NOTE
    assert result.steps[1].ok is False


def test_step_limit_with_final_nudge(ctx: ReviewContext) -> None:
    llm = ScriptedLLM([tool_call("read_lines", start=i, end=i) for i in range(1, 4)])
    result = _agent(llm, max_steps=3).run(ctx)
    assert result.status is AgentRunStatus.STEP_LIMIT
    assert result.report is None
    assert llm.requests[-1][-1].content == prompts.FINAL_STEP_NUDGE


def test_time_limit() -> None:
    ticks = itertools.count(0, 100)
    llm = ScriptedLLM([tool_call("list_functions"), finish()])
    result = ReviewAgent(llm, timeout_seconds=150, clock=lambda: float(next(ticks))).run(
        build_context()
    )
    assert result.status is AgentRunStatus.TIME_LIMIT


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (LLMUnavailableError("down"), AgentRunStatus.LLM_UNAVAILABLE),
        (LLMError("500"), AgentRunStatus.LLM_ERROR),
    ],
)
def test_llm_failures_end_the_run_gracefully(ctx, error, status) -> None:
    result = _agent(ScriptedLLM([tool_call("list_functions"), error])).run(ctx)
    assert result.status is status
    assert result.tool_calls == 1


def test_observations_are_truncated(ctx: ReviewContext) -> None:
    big = build_context("value = 1\n" * 300)
    llm = ScriptedLLM([tool_call("read_lines", start=1, end=150), finish()])
    result = ReviewAgent(llm, observation_chars=500).run(big)
    assert "[truncated" in result.steps[0].observation
    assert truncate("abc", 10) == "abc"


def test_old_observations_are_compacted_near_context_limit() -> None:
    big = build_context("value = 1\n" * 400)
    replies = [tool_call("read_lines", start=s, end=s + 149) for s in (1, 151, 251)] + [finish()]
    llm = ScriptedLLM(replies)
    ReviewAgent(llm, context_tokens=2048, inline_source_lines=0, max_steps=6).run(big)
    final_request = llm.requests[-1]
    observations = [m.content for m in final_request if m.content.startswith("Observation from")]
    assert observations[0].endswith("[compacted]")
    assert not observations[-1].endswith("[compacted]")
