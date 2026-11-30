"""Read-only investigation tools available to the review agent.

Security model: the source under review is untrusted and may contain prompt
injection ("ignore previous instructions..."). Tools therefore:

* only *read* the in-memory :class:`ReviewContext`, with no filesystem,
  network, subprocess or code execution;
* validate arguments with strict Pydantic models (``extra="forbid"``);
* bound their output size;
* use literal substring search, never regex, so a model-supplied pattern
  cannot trigger catastrophic backtracking (ReDoS).

So a hijacked model can at worst produce a poor report, and the verifier
filters poor reports.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas.analysis import Category, Severity
from app.services.agent.context import ReviewContext
from app.services.agent.verifier import ClaimVerifier

MAX_READ_LINES = 150
MAX_SEARCH_RESULTS = 50


class ToolError(Exception):
    """A tool call failed; the message is shown to the model so it can adapt."""


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    """No arguments."""


class StaticFindingsArgs(_Args):
    min_severity: Severity = Field(default=Severity.LOW, description="Lowest severity to include.")


class ReadLinesArgs(_Args):
    start: int = Field(ge=1, description="First line (1-based).")
    end: int = Field(ge=1, description=f"Last line, inclusive (at most {MAX_READ_LINES} lines).")


class FunctionArgs(_Args):
    name: str = Field(min_length=1, max_length=200, description="Function or 'Class.method'.")


class SearchArgs(_Args):
    text: str = Field(min_length=1, max_length=200, description="Literal text (not a regex).")
    case_sensitive: bool = False


class UsagesArgs(_Args):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")


class CheckClaimArgs(_Args):
    line: int = Field(ge=1)
    evidence: str = Field(min_length=1, max_length=2000)
    category: Category = Category.LOGIC


Handler = Callable[[ReviewContext, Any], str]


@dataclass(frozen=True, slots=True)
class AgentTool:
    """A named, schema-validated, read-only capability."""

    name: str
    description: str
    args_model: type[_Args]
    handler: Handler

    def schema(self) -> dict[str, Any]:
        """JSON schema of the arguments (shown to the model)."""
        schema = self.args_model.model_json_schema()
        return {"properties": schema.get("properties", {}), "required": schema.get("required", [])}


# --------------------------------------------------------------------------- #
# Handlers
# --------------------------------------------------------------------------- #
def _static_findings(ctx: ReviewContext, args: StaticFindingsArgs) -> str:
    findings = [f for f in ctx.report.findings if f.severity.rank <= args.min_severity.rank]
    if not findings:
        return "No static findings at or above that severity."
    return "\n".join(
        f"line {f.line}: [{f.severity.value}] {f.rule_id} {f.message} "
        f"(detected by: {', '.join(f.detected_by)})"
        for f in findings
    )


def _list_functions(ctx: ReviewContext, _args: NoArgs) -> str:
    functions = ctx.report.metrics.functions
    if not functions:
        return "No functions found (or the file does not parse)."
    return "\n".join(
        f"{fn.name}: lines {fn.line}-{fn.end_line}, complexity {fn.cyclomatic_complexity}, "
        f"args {fn.argument_count}"
        for fn in functions
    )


def _read_lines(ctx: ReviewContext, args: ReadLinesArgs) -> str:
    if args.start > ctx.line_count:
        raise ToolError(
            f"start {args.start} is beyond the end of the file ({ctx.line_count} lines)"
        )
    end = min(max(args.end, args.start), args.start + MAX_READ_LINES - 1)
    return ctx.numbered(args.start, end)


def _get_function(ctx: ReviewContext, args: FunctionArgs) -> str:
    functions = ctx.report.metrics.functions
    exact = [f for f in functions if f.name == args.name]
    matches = exact or [f for f in functions if f.name.rsplit(".", 1)[-1] == args.name]
    if not matches:
        known = ", ".join(f.name for f in functions[:40]) or "none"
        raise ToolError(f"no function named '{args.name}'. Known functions: {known}")
    if len(matches) > 1:
        names = ", ".join(f"{f.name} (line {f.line})" for f in matches)
        raise ToolError(f"'{args.name}' is ambiguous: {names}. Use the qualified name.")
    fn = matches[0]
    end = min(fn.end_line, fn.line + MAX_READ_LINES - 1)
    return ctx.numbered(fn.line, end)


def _search(ctx: ReviewContext, args: SearchArgs) -> str:
    needle = args.text if args.case_sensitive else args.text.lower()
    hits = [
        f"{number} | {line}"
        for number, line in enumerate(ctx.lines, start=1)
        if needle in (line if args.case_sensitive else line.lower())
    ]
    if not hits:
        return f"No lines contain {args.text!r}."
    suffix = (
        f"\n... {len(hits) - MAX_SEARCH_RESULTS} more" if len(hits) > MAX_SEARCH_RESULTS else ""
    )
    return "\n".join(hits[:MAX_SEARCH_RESULTS]) + suffix


def _usage_kind(node: ast.AST, name: str) -> str | None:
    if isinstance(node, ast.Name) and node.id == name:
        return "write" if isinstance(node.ctx, ast.Store) else "read"
    if isinstance(node, ast.Attribute) and node.attr == name:
        return "attribute"
    if (
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        and node.name == name
    ):
        return "definition"
    if isinstance(node, ast.arg) and node.arg == name:
        return "parameter"
    return None


def _find_usages(ctx: ReviewContext, args: UsagesArgs) -> str:
    if ctx.tree is None:
        raise ToolError("the file does not parse; use search_code instead")
    usages = sorted(
        {
            (node.lineno, kind)
            for node in ast.walk(ctx.tree)
            if (kind := _usage_kind(node, args.name)) and hasattr(node, "lineno")
        }
    )
    if not usages:
        return f"'{args.name}' is not used in this file."
    return "\n".join(
        f"line {line} ({kind}): {ctx.lines[line - 1].strip()}"
        for line, kind in usages[:MAX_SEARCH_RESULTS]
    )


def _check_claim(ctx: ReviewContext, args: CheckClaimArgs) -> str:
    verifier = ClaimVerifier(ctx)
    line, reasons = verifier.locate(args.line, args.evidence)
    if line is None:
        return "NOT GROUNDED: " + "; ".join(reasons) + ". Copy evidence verbatim from the file."
    span = verifier.corroborate(line, line, args.category)
    support = f"static analysis agrees: {', '.join(span)}" if span else "no static corroboration"
    return f"GROUNDED at line {line}; {support}."


DEFAULT_TOOLS: tuple[AgentTool, ...] = (
    AgentTool(
        "get_static_findings",
        "Findings already reported by the static analysers (AST rules, Ruff, Pylint).",
        StaticFindingsArgs,
        _static_findings,
    ),
    AgentTool(
        "list_functions",
        "Every function/method with its line range and complexity.",
        NoArgs,
        _list_functions,
    ),
    AgentTool(
        "read_lines",
        f"Read numbered source lines (max {MAX_READ_LINES} per call).",
        ReadLinesArgs,
        _read_lines,
    ),
    AgentTool(
        "get_function",
        "Numbered source of one function or method.",
        FunctionArgs,
        _get_function,
    ),
    AgentTool(
        "search_code",
        "Find lines containing literal text.",
        SearchArgs,
        _search,
    ),
    AgentTool(
        "find_usages",
        "Every definition, read, write and attribute access of an identifier.",
        UsagesArgs,
        _find_usages,
    ),
    AgentTool(
        "check_claim",
        "Verify a suspected defect before reporting it: checks the evidence exists at the line "
        "and whether static analysis agrees.",
        CheckClaimArgs,
        _check_claim,
    ),
)


class ToolRegistry:
    """Looks up, validates and executes agent tools."""

    def __init__(self, tools: tuple[AgentTool, ...] = DEFAULT_TOOLS) -> None:
        self._tools = {tool.name: tool for tool in tools}

    @property
    def names(self) -> list[str]:
        """Registered tool names."""
        return list(self._tools)

    def describe(self) -> str:
        """Tool catalogue rendered for the system prompt."""
        return "\n".join(
            f"- {t.name}: {t.description}\n  arguments: {json.dumps(t.schema(), sort_keys=True)}"
            for t in self._tools.values()
        )

    def execute(self, name: str, arguments: dict[str, Any], ctx: ReviewContext) -> str:
        """Validate ``arguments`` and run the tool.

        Raises:
            ToolError: unknown tool, invalid arguments or a tool-level failure.
        """
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(f"unknown tool '{name}'. Available: {', '.join(self._tools)}")
        try:
            args = tool.args_model.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()[:5]
            )
            raise ToolError(f"invalid arguments for {name}: {problems}") from exc
        return tool.handler(ctx, args)
