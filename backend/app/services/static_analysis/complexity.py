"""Structural metrics and complexity rules.

Cyclomatic complexity follows McCabe's definition as popularised by the
``mccabe``/``radon`` tools: ``1 +`` the number of decision points in a
function. Decision points counted:

* ``if`` / ``elif``, conditional expressions, ``for``/``while`` loops
* each ``except`` handler and each ``match`` case
* each extra operand of ``and``/``or`` (short-circuit branches)
* each ``for`` and ``if`` clause inside comprehensions

Nested functions and classes are measured separately and do not inflate
their parent's score. ``elif`` chains do not increase *nesting depth*.
"""

from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass

from app.schemas.analysis import CodeMetrics, Finding, FunctionMetrics, Severity
from app.services.static_analysis.base import AnalyzerResult, native_finding, timed

ANALYZER_NAME = "testpilot-complexity"

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_BRANCH_NODES = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)
_BLOCK_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
    *((ast.TryStar,) if hasattr(ast, "TryStar") else ()),
)


@dataclass(frozen=True, slots=True)
class ComplexityThresholds:
    """Limits above which complexity findings are raised."""

    complexity_medium: int = 10
    complexity_high: int = 20
    max_arguments: int = 6
    max_nesting: int = 4
    max_statements: int = 50


def _iter_scope(node: ast.AST) -> Iterator[ast.AST]:
    """Yield all descendants of ``node`` without entering nested scopes."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _NESTED_SCOPES):
            yield from _iter_scope(child)


def cyclomatic_complexity(func: FunctionNode) -> int:
    """Compute McCabe cyclomatic complexity of a single function."""
    score = 1
    for node in _iter_scope(func):
        if isinstance(node, _BRANCH_NODES):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
        elif isinstance(node, ast.match_case):
            score += 1
    return score


def _is_elif(parent: ast.AST, child: ast.stmt) -> bool:
    return (
        isinstance(parent, ast.If)
        and isinstance(child, ast.If)
        and len(parent.orelse) == 1
        and parent.orelse[0] is child
    )


def _child_statements(node: ast.AST) -> Iterator[ast.stmt]:
    for field in ("body", "orelse", "finalbody"):
        yield from getattr(node, field, None) or []
    for handler in getattr(node, "handlers", None) or []:
        yield from handler.body
    for case in getattr(node, "cases", None) or []:
        yield from case.body


def max_nesting_depth(node: ast.AST, depth: int = 0) -> int:
    """Deepest level of nested control-flow blocks below ``node``."""
    deepest = depth
    for child in _child_statements(node):
        if isinstance(child, _NESTED_SCOPES):
            continue
        child_depth = depth
        if isinstance(child, _BLOCK_NODES) and not _is_elif(node, child):
            child_depth += 1
        deepest = max(deepest, max_nesting_depth(child, child_depth))
    return deepest


def _argument_count(func: FunctionNode, is_method: bool) -> int:
    args = func.args
    positional = [*args.posonlyargs, *args.args]
    is_static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in func.decorator_list)
    if is_method and not is_static and positional and positional[0].arg in {"self", "cls"}:
        positional = positional[1:]
    return (
        len(positional)
        + len(args.kwonlyargs)
        + (1 if args.vararg else 0)
        + (1 if args.kwarg else 0)
    )


def _statement_count(func: FunctionNode) -> int:
    return sum(1 for node in _iter_scope(func) if isinstance(node, ast.stmt))


def _iter_functions(
    node: ast.AST, prefix: str = "", in_class: bool = False
) -> Iterator[tuple[str, FunctionNode, bool]]:
    """Yield ``(qualified_name, node, is_method)`` for every function."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, FunctionNode):
            qualname = f"{prefix}{child.name}"
            yield qualname, child, in_class
            yield from _iter_functions(child, f"{qualname}.<locals>.", in_class=False)
        elif isinstance(child, ast.ClassDef):
            yield from _iter_functions(child, f"{prefix}{child.name}.", in_class=True)
        else:
            yield from _iter_functions(child, prefix, in_class)


def function_metrics(tree: ast.Module) -> list[FunctionMetrics]:
    """Compute :class:`FunctionMetrics` for every function and method."""
    return [
        FunctionMetrics(
            name=qualname,
            line=func.lineno,
            end_line=func.end_lineno or func.lineno,
            cyclomatic_complexity=cyclomatic_complexity(func),
            max_nesting_depth=max_nesting_depth(func),
            argument_count=_argument_count(func, is_method),
            statement_count=_statement_count(func),
        )
        for qualname, func, is_method in _iter_functions(tree)
    ]


def line_metrics(source: str) -> tuple[int, int, int, int]:
    """Return ``(total, code, comment, blank)`` line counts.

    Uses :mod:`tokenize` so that ``#`` inside strings is not mistaken for a
    comment and blank lines inside multi-line strings count as code. Falls
    back to a naive count if the source cannot be tokenised.
    """
    lines = source.splitlines()
    total = len(lines)
    code_lines: set[int] = set()
    comment_lines: set[int] = set()
    ignored = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                comment_lines.add(token.start[0])
            elif token.type not in ignored:
                code_lines.update(range(token.start[0], token.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        blank = sum(1 for line in lines if not line.strip())
        comments = sum(1 for line in lines if line.strip().startswith("#"))
        return total, total - blank - comments, comments, blank
    comment_only = comment_lines - code_lines
    blank = sum(
        1
        for number, line in enumerate(lines, start=1)
        if not line.strip() and number not in code_lines
    )
    return total, len(code_lines), len(comment_only), blank


class ComplexityAnalyzer:
    """Computes metrics and raises complexity findings (TP401-TP404)."""

    name = ANALYZER_NAME

    def __init__(self, thresholds: ComplexityThresholds | None = None) -> None:
        self.thresholds = thresholds or ComplexityThresholds()

    def compute_metrics(self, tree: ast.Module | None, source: str) -> CodeMetrics:
        """Build file-level metrics. ``tree`` may be ``None`` for unparsable code."""
        total, code, comments, blank = line_metrics(source)
        if tree is None:
            return CodeMetrics(
                total_lines=total, code_lines=code, comment_lines=comments, blank_lines=blank
            )
        functions = function_metrics(tree)
        complexities = [f.cyclomatic_complexity for f in functions]
        return CodeMetrics(
            total_lines=total,
            code_lines=code,
            comment_lines=comments,
            blank_lines=blank,
            function_count=len(functions),
            class_count=sum(1 for n in ast.walk(tree) if isinstance(n, ast.ClassDef)),
            average_complexity=round(sum(complexities) / len(complexities), 2)
            if complexities
            else 0.0,
            max_complexity=max(complexities, default=0),
            functions=functions,
        )

    def findings_for(self, metrics: CodeMetrics) -> list[Finding]:
        """Translate metrics that exceed thresholds into findings."""
        t = self.thresholds
        findings: list[Finding] = []
        for fn in metrics.functions:
            cc = fn.cyclomatic_complexity
            if cc > t.complexity_medium:
                finding = self._finding(
                    "TP401",
                    f"'{fn.name}' has cyclomatic complexity {cc} "
                    f"(threshold {t.complexity_medium}).",
                    fn,
                )
                if cc > t.complexity_high:
                    finding = finding.model_copy(update={"severity": Severity.HIGH})
                findings.append(finding)
            if fn.argument_count > t.max_arguments:
                findings.append(
                    self._finding(
                        "TP402",
                        f"'{fn.name}' takes {fn.argument_count} arguments (max {t.max_arguments}).",
                        fn,
                    )
                )
            if fn.max_nesting_depth > t.max_nesting:
                findings.append(
                    self._finding(
                        "TP403",
                        f"'{fn.name}' nests blocks {fn.max_nesting_depth} levels deep "
                        f"(max {t.max_nesting}).",
                        fn,
                    )
                )
            if fn.statement_count > t.max_statements:
                findings.append(
                    self._finding(
                        "TP404",
                        f"'{fn.name}' contains {fn.statement_count} statements "
                        f"(max {t.max_statements}).",
                        fn,
                    )
                )
        return findings

    def analyze(self, tree: ast.Module | None, source: str) -> tuple[CodeMetrics, AnalyzerResult]:
        """Compute metrics and complexity findings in one timed pass."""
        result = AnalyzerResult(name=self.name)
        with timed(result):
            metrics = self.compute_metrics(tree, source)
            result.findings = self.findings_for(metrics)
        return metrics, result

    @staticmethod
    def _finding(rule_id: str, message: str, fn: FunctionMetrics) -> Finding:
        return native_finding(
            rule_id, message, line=fn.line, end_line=fn.end_line, source=ANALYZER_NAME
        )
