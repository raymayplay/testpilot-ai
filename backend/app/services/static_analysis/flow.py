"""Intra-procedural control-flow reasoning.

The central question is *"can execution fall through to the statement after
this one?"*. :func:`interrupts` answers it conservatively. It returns
``True`` only when the statement provably never completes normally, i.e. it
always returns, raises, breaks, continues, or calls a function that never
returns (``sys.exit``). Unknown constructs are treated as *may fall through*,
so rules built on this module err towards silence rather than false alarms.

Used by:

* TP207 unreachable code: a statement following one that interrupts.
* TP214 inconsistent return: a value-returning function whose body can
  fall off the end and implicitly return ``None``.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)

NORETURN_CALLS = frozenset(
    {
        "sys.exit",
        "exit",
        "quit",
        "os._exit",
        "os.abort",
        "pytest.fail",
        "pytest.skip",
        "pytest.exit",
        "typing.assert_never",
        "assert_never",
    }
)


def call_name(node: ast.expr) -> str:
    """Dotted name of a call target (``'sys.exit'``), or ``''`` if not simple."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


def _is_noreturn_call(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and call_name(stmt.value.func) in NORETURN_CALLS
    )


def _is_always_false_assert(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Assert) and isinstance(stmt.test, ast.Constant) and not stmt.test.value
    )


def _is_constant_true(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value)


def has_break(loop: ast.For | ast.AsyncFor | ast.While) -> bool:
    """Whether a ``break`` targets ``loop`` (ignoring nested loops and scopes)."""

    def visit(stmts: list[ast.stmt]) -> bool:
        for stmt in stmts:
            if isinstance(stmt, ast.Break):
                return True
            if isinstance(stmt, (*_LOOPS, *_SCOPES)):
                # A nested loop's ``break`` targets that loop. Its ``else`` still
                # belongs to the outer context.
                if isinstance(stmt, _LOOPS) and visit(stmt.orelse):
                    return True
                continue
            if any(visit(block) for block in child_blocks(stmt)):
                return True
        return False

    return visit(loop.body)


def child_blocks(stmt: ast.stmt) -> Iterator[list[ast.stmt]]:
    """Statement lists directly nested in a compound statement."""
    for field in ("body", "orelse", "finalbody"):
        block = getattr(stmt, field, None)
        if block:
            yield block
    for handler in getattr(stmt, "handlers", None) or []:
        yield handler.body
    for case in getattr(stmt, "cases", None) or []:
        yield case.body


def block_interrupts(stmts: list[ast.stmt]) -> bool:
    """True when control can never fall off the end of ``stmts``."""
    return any(interrupts(stmt) for stmt in stmts)


def _is_irrefutable(case: ast.match_case) -> bool:
    pattern = case.pattern
    return case.guard is None and isinstance(pattern, ast.MatchAs) and pattern.pattern is None


def _try_interrupts(stmt: ast.Try) -> bool:
    if block_interrupts(stmt.finalbody):
        return True
    normal_path = block_interrupts(stmt.body) or block_interrupts(stmt.orelse)
    return normal_path and all(block_interrupts(h.body) for h in stmt.handlers)


def interrupts(stmt: ast.stmt) -> bool:  # noqa: PLR0911 - one return per construct reads best
    """True when ``stmt`` never completes normally (see module docstring)."""
    if isinstance(stmt, ast.Return | ast.Raise | ast.Break | ast.Continue):
        return True
    if _is_noreturn_call(stmt) or _is_always_false_assert(stmt):
        return True
    if isinstance(stmt, ast.If):
        return bool(stmt.orelse) and block_interrupts(stmt.body) and block_interrupts(stmt.orelse)
    if isinstance(stmt, ast.With | ast.AsyncWith):
        return block_interrupts(stmt.body)
    if isinstance(stmt, ast.Try) or (hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)):
        return _try_interrupts(stmt)  # type: ignore[arg-type]
    if isinstance(stmt, ast.While):
        return _is_constant_true(stmt.test) and not has_break(stmt)
    if isinstance(stmt, ast.For | ast.AsyncFor):
        # The body may run zero times; only an unbroken ``else`` that interrupts counts.
        return bool(stmt.orelse) and not has_break(stmt) and block_interrupts(stmt.orelse)
    if isinstance(stmt, ast.Match):
        return (
            bool(stmt.cases)
            and _is_irrefutable(stmt.cases[-1])
            and all(block_interrupts(case.body) for case in stmt.cases)
        )
    return False


def can_fall_off_end(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether execution can reach the end of ``func``'s body (implicit ``None``)."""
    return not block_interrupts(func.body)
