"""Tests for syntax validation."""

from __future__ import annotations

from app.schemas.analysis import Severity
from app.services.static_analysis.syntax import parse_source


def test_valid_source_parses() -> None:
    outcome = parse_source("x = 1\n", "a.py")
    assert outcome.ok
    assert outcome.result.findings == []


def test_syntax_error_becomes_critical_finding() -> None:
    outcome = parse_source("def f(:\n    pass\n", "a.py")
    assert not outcome.ok
    [finding] = outcome.result.findings
    assert finding.rule_id == "TP001"
    assert finding.severity is Severity.CRITICAL
    assert finding.line == 1
    assert finding.message.startswith("SyntaxError")


def test_indentation_error_is_reported_by_type() -> None:
    outcome = parse_source("def f():\nreturn 1\n", "a.py")
    assert outcome.result.findings[0].message.startswith("IndentationError")


def test_syntax_warnings_do_not_leak(recwarn) -> None:
    parse_source("x = '\\d'\ny = 1 is 1\n", "a.py")
    assert not [w for w in recwarn if issubclass(w.category, SyntaxWarning)]


def test_pathologically_nested_source_is_handled() -> None:
    outcome = parse_source("x = " + "(" * 100_000 + ")" * 100_000, "a.py")
    assert not outcome.ok
    assert outcome.result.findings[0].rule_id == "TP001"
