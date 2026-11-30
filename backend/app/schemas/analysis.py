"""Schemas for static analysis requests and reports."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,127}\.py$")


class Severity(StrEnum):
    """Finding severity, ordered from most to least severe."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Numeric rank where 0 is the most severe (useful for sorting)."""
        return _SEVERITY_ORDER.index(self)


_SEVERITY_ORDER: tuple[Severity, ...] = (
    Severity.CRITICAL,
    Severity.HIGH,
    Severity.MEDIUM,
    Severity.LOW,
    Severity.INFO,
)


class Category(StrEnum):
    """High-level classification of a finding."""

    SYNTAX = "syntax"
    UNUSED_CODE = "unused-code"
    LOGIC = "logic"
    COMPLEXITY = "complexity"
    SECURITY = "security"
    SUSPICIOUS = "suspicious"
    STYLE = "style"


class ToolStatus(StrEnum):
    """Outcome of running one analyser."""

    OK = "ok"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    FAILED = "failed"


def validate_filename(value: str) -> str:
    """Validate an uploaded filename: plain ``*.py`` name, no path components."""
    if not _SAFE_FILENAME.fullmatch(value):
        msg = (
            "filename must be a plain Python file name (letters, digits, '_', '-', '.'), "
            "ending in '.py', with no directory components"
        )
        raise ValueError(msg)
    return value


class AnalysisOptions(BaseModel):
    """Per-request overrides. ``None`` means 'use the server default'."""

    model_config = ConfigDict(extra="forbid")

    enable_ruff: bool | None = None
    enable_pylint: bool | None = None
    respect_suppressions: bool = Field(
        default=True,
        description="Honour '# noqa', '# pylint: disable=' and '# testpilot: ignore' comments.",
    )


class StaticAnalysisRequest(BaseModel):
    """Request body for ``POST /analysis/static``."""

    model_config = ConfigDict(extra="forbid")

    filename: Annotated[str, Field(default="snippet.py", examples=["calculator.py"])]
    source_code: Annotated[
        str, Field(min_length=1, examples=["def add(a, b):\n    return a + b\n"])
    ]
    options: AnalysisOptions = Field(default_factory=AnalysisOptions)

    @field_validator("filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        return validate_filename(value)

    @field_validator("source_code")
    @classmethod
    def _check_source(cls, value: str) -> str:
        if "\x00" in value:
            msg = "source_code must not contain NUL bytes"
            raise ValueError(msg)
        if not value.strip():
            msg = "source_code must not be blank"
            raise ValueError(msg)
        return value


class Finding(BaseModel):
    """A single issue detected in the source code."""

    rule_id: str = Field(description="Tool-specific rule code, e.g. 'TP101', 'F401', 'W0611'.")
    canonical_rule: str = Field(description="Tool-independent rule key used for de-duplication.")
    message: str
    severity: Severity
    category: Category
    line: int = Field(ge=0)
    column: int = Field(default=0, ge=0)
    end_line: int | None = Field(default=None, ge=0)
    end_column: int | None = Field(default=None, ge=0)
    source: str = Field(description="Analyser that produced the primary finding.")
    detected_by: list[str] = Field(
        default_factory=list,
        description="All analysers that independently reported this issue.",
    )
    suggestion: str | None = None

    @property
    def dedup_key(self) -> tuple[str, int]:
        """Key under which equivalent findings from different tools are merged."""
        return (self.canonical_rule, self.line)


class FunctionMetrics(BaseModel):
    """Structural metrics for a single function or method."""

    name: str = Field(description="Qualified name, e.g. 'Calculator.divide'.")
    line: int
    end_line: int
    cyclomatic_complexity: int = Field(ge=1)
    max_nesting_depth: int = Field(ge=0)
    argument_count: int = Field(ge=0)
    statement_count: int = Field(ge=0)


class CodeMetrics(BaseModel):
    """File-level size and structure metrics."""

    total_lines: int = 0
    code_lines: int = 0
    comment_lines: int = 0
    blank_lines: int = 0
    function_count: int = 0
    class_count: int = 0
    average_complexity: float = 0.0
    max_complexity: int = 0
    functions: list[FunctionMetrics] = Field(default_factory=list)


class ToolRun(BaseModel):
    """Execution record for one analyser."""

    name: str
    status: ToolStatus
    duration_ms: float = Field(ge=0)
    finding_count: int = Field(default=0, ge=0)
    detail: str | None = None


class AnalysisSummary(BaseModel):
    """Aggregated counts and an overall quality score."""

    total_findings: int
    by_severity: dict[Severity, int]
    by_category: dict[Category, int]
    quality_score: float = Field(ge=0, le=100)
    grade: str = Field(pattern=r"^[A-F]$")
    suppressed_findings: int = Field(
        default=0, ge=0, description="Findings hidden by inline suppression comments."
    )
    overridden_external_findings: int = Field(
        default=0,
        ge=0,
        description="External findings discarded because a stricter native rule rejected them.",
    )


class StaticAnalysisReport(BaseModel):
    """Complete static analysis result for one source file."""

    analysis_id: str
    filename: str
    created_at: datetime
    syntax_valid: bool
    summary: AnalysisSummary
    findings: list[Finding]
    metrics: CodeMetrics
    tools: list[ToolRun]
