"""Syntax validation.

Parsing is the gate for every in-process analyser: if the file does not parse,
AST-based rules and metrics cannot run. Parsing never executes the code.
"""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass

from app.services.static_analysis.base import AnalyzerResult, native_finding, timed

ANALYZER_NAME = "testpilot-syntax"


@dataclass(slots=True)
class ParseOutcome:
    """Result of attempting to parse a module."""

    tree: ast.Module | None
    result: AnalyzerResult

    @property
    def ok(self) -> bool:
        """True when the source parsed successfully."""
        return self.tree is not None


def parse_source(source: str, filename: str) -> ParseOutcome:
    """Parse ``source`` into an AST, converting failures into findings.

    ``SyntaxWarning`` (e.g. invalid escape sequences) is suppressed here because
    those conditions are reported by dedicated rules/linters instead.
    """
    result = AnalyzerResult(name=ANALYZER_NAME)
    tree: ast.Module | None = None
    with timed(result):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, filename=filename)
        except SyntaxError as exc:  # includes IndentationError and TabError
            kind = type(exc).__name__
            result.findings.append(
                native_finding(
                    "TP001",
                    f"{kind}: {exc.msg}",
                    line=exc.lineno or 1,
                    column=max((exc.offset or 1) - 1, 0),
                    end_line=exc.end_lineno,
                    end_column=max(exc.end_offset - 1, 0) if exc.end_offset else None,
                    source=ANALYZER_NAME,
                )
            )
        except (RecursionError, MemoryError):
            result.findings.append(
                native_finding(
                    "TP001",
                    "Source is too deeply nested to be parsed safely.",
                    line=1,
                    source=ANALYZER_NAME,
                )
            )
    return ParseOutcome(tree=tree, result=result)
