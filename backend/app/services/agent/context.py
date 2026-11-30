"""Immutable per-review state shared by the agent's tools and the verifier."""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass

from app.schemas.analysis import StaticAnalysisReport


@dataclass(frozen=True, slots=True)
class ReviewContext:
    """The file under review, its AST (if it parses) and its static report."""

    filename: str
    source: str
    lines: tuple[str, ...]
    tree: ast.Module | None
    report: StaticAnalysisReport

    @classmethod
    def build(cls, filename: str, source: str, report: StaticAnalysisReport) -> ReviewContext:
        """Create a context, parsing ``source`` (never executing it)."""
        tree: ast.Module | None = None
        if report.syntax_valid:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, filename=filename)
        return cls(filename, source, tuple(source.splitlines()), tree, report)

    @property
    def line_count(self) -> int:
        """Number of lines in the file."""
        return len(self.lines)

    def numbered(self, start: int, end: int) -> str:
        """Lines ``start..end`` (1-based, inclusive, clamped) prefixed with line numbers."""
        start = max(1, start)
        end = min(self.line_count, end)
        width = len(str(max(end, 1)))
        return "\n".join(
            f"{number:>{width}} | {self.lines[number - 1]}" for number in range(start, end + 1)
        )
