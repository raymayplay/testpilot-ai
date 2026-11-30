"""Common types shared by all analysers.

An *analyser* turns source code into findings. In-process analysers (AST,
complexity) operate on a parsed tree; out-of-process analysers (Ruff, Pylint)
operate on raw text. Both return an :class:`AnalyzerResult` so the engine can
treat them uniformly and record per-tool status for the report.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.schemas.analysis import Finding, ToolRun, ToolStatus
from app.services.static_analysis.rules import native_rule


@dataclass(slots=True)
class AnalyzerResult:
    """Findings plus an execution record for one analyser run."""

    name: str
    status: ToolStatus = ToolStatus.OK
    findings: list[Finding] = field(default_factory=list)
    detail: str | None = None
    duration_ms: float = 0.0

    def to_tool_run(self) -> ToolRun:
        """Convert to the public ``ToolRun`` schema."""
        return ToolRun(
            name=self.name,
            status=self.status,
            duration_ms=round(self.duration_ms, 2),
            finding_count=len(self.findings),
            detail=self.detail,
        )


@contextmanager
def timed(result: AnalyzerResult) -> Iterator[AnalyzerResult]:
    """Context manager that records wall-clock duration on ``result``."""
    start = time.perf_counter()
    try:
        yield result
    finally:
        result.duration_ms = (time.perf_counter() - start) * 1000


def native_finding(
    rule_id: str,
    message: str,
    *,
    line: int,
    column: int = 0,
    end_line: int | None = None,
    end_column: int | None = None,
    source: str = "testpilot-ast",
) -> Finding:
    """Build a :class:`Finding` for a TestPilot native rule (``TPxxx``)."""
    spec = native_rule(rule_id)
    return Finding(
        rule_id=rule_id,
        canonical_rule=spec.canonical,
        message=message,
        severity=spec.severity,
        category=spec.category,
        line=max(line, 0),
        column=max(column, 0),
        end_line=end_line,
        end_column=end_column,
        source=source,
        detected_by=[source],
        suggestion=spec.suggestion,
    )
