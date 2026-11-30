"""Tests for inline suppression comments."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.schemas.analysis import AnalysisOptions, Category, Finding, Severity, StaticAnalysisRequest
from app.services.static_analysis.engine import StaticAnalysisService
from app.services.static_analysis.suppressions import (
    apply_suppressions,
    collect_suppressions,
    parse_comment,
)


def _finding(rule_id: str, canonical: str, line: int = 1) -> Finding:
    return Finding(
        rule_id=rule_id,
        canonical_rule=canonical,
        message="m",
        severity=Severity.LOW,
        category=Category.UNUSED_CODE,
        line=line,
        source="t",
        detected_by=["t"],
    )


UNUSED_IMPORT = [
    _finding("TP101", "unused-import"),
    _finding("F401", "unused-import"),
    _finding("W0611", "unused-import"),
]


@pytest.mark.parametrize(
    "comment",
    [
        "# noqa",
        "# NOQA",
        "# noqa: F401",
        "# noqa:F401,E501",
        "# testpilot: ignore",
        "# testpilot: ignore[TP101]",
        "# testpilot: ignore[tp102, TP101]",
        "# pylint: disable=unused-import",
        "# pylint: disable=all",
        "# type: ignore  # noqa: F401",
    ],
)
def test_comment_suppresses_equivalent_findings_from_every_tool(comment: str) -> None:
    suppression = parse_comment(comment)
    assert suppression is not None
    assert all(suppression.matches(f) for f in UNUSED_IMPORT)


@pytest.mark.parametrize(
    "comment",
    [
        "# noqa: E501",
        "# testpilot: ignore[TP302]",
        "# pylint: disable=eval-used",
    ],
)
def test_comment_for_other_rules_does_not_suppress(comment: str) -> None:
    suppression = parse_comment(comment)
    assert suppression is not None
    assert not any(suppression.matches(f) for f in UNUSED_IMPORT)


def test_plain_comment_is_not_a_suppression() -> None:
    assert parse_comment("# just a note about noqa-like things") is None


def test_directive_inside_string_is_ignored() -> None:
    assert collect_suppressions('x = "# noqa"\n') == {}


def test_suppressions_before_a_syntax_error_still_apply() -> None:
    table = collect_suppressions('import os  # noqa\nx = """unterminated\n')
    assert 1 in table


def test_syntax_errors_cannot_be_suppressed() -> None:
    finding = _finding("TP001", "syntax-error")
    kept, suppressed = apply_suppressions([finding], "def f(:  # noqa\n")
    assert kept == [finding]
    assert suppressed == []


def test_engine_counts_suppressed_and_option_disables_it() -> None:
    service = StaticAnalysisService(Settings(_env_file=None))
    source = "import os  # noqa\n"
    options = AnalysisOptions(enable_ruff=False, enable_pylint=False)
    report = service.analyze(StaticAnalysisRequest(source_code=source, options=options))
    assert report.findings == []
    assert report.summary.suppressed_findings == 1

    options = AnalysisOptions(enable_ruff=False, enable_pylint=False, respect_suppressions=False)
    report = service.analyze(StaticAnalysisRequest(source_code=source, options=options))
    assert [f.rule_id for f in report.findings] == ["TP101"]
